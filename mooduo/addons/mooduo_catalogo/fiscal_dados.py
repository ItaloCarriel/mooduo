"""Dados fiscais de partida do catálogo: todos os NCMs (Siscomex) e as regras de tributação que a empresa já usava.

Roda na subida e não repete: o NCM só entra se ainda não existe, e as regras (CEST, grupos de tributação e os
vínculos NCM/CEST com MVA) entram uma vez só, para quem edita ou apaga um grupo depois não ter o dado de volta.
Os ids são determinísticos: todo balcão gera os mesmos registros, então não há o que sincronizar."""

from __future__ import annotations

import csv
import logging
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

log = logging.getLogger("mooduo.catalogo.fiscal")

_DADOS = Path(__file__).parent / "data"
_NS = uuid.UUID("6c0f6a4e-7a52-4e8e-9d57-2f3b0c1d9a10")
_LOTE = 1000
_ST = {"10", "30", "60", "70"}                  # CST de ICMS com substituição tributária


def _id(*partes) -> str:
    return str(uuid.uuid5(_NS, "|".join(str(p) for p in partes)))


def _num(v) -> Decimal | None:
    t = str(v or "").strip().replace("%", "").replace(",", ".")
    if not t:
        return None
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def _fmt(d: Decimal | None) -> str:
    if d is None:
        return "0"
    s = format(d.normalize(), "f")
    return s.replace(".", ",")


def _lotes(seq, n=_LOTE):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _linhas(arquivo: str) -> list[dict]:
    with open(_DADOS / arquivo, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def aplicar_ncms(conn) -> int:
    """Cadastra os NCMs que faltam (compartilhados entre as empresas). Devolve quantos entraram."""
    existentes = {r[0] for r in conn.execute("SELECT codigo FROM fiscal_ncm WHERE company_id IS NULL").fetchall()}
    novos = [(_id("ncm", r["codigo"]), r["codigo"], r["descricao"]) for r in _linhas("ncm.csv")
             if r["codigo"] not in existentes]
    for lote in _lotes(novos):
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO fiscal_ncm (id, company_id, codigo, descricao, hlc, sync_status) "
                "VALUES (%s, NULL, %s, %s, 'migracao', 'synced') ON CONFLICT DO NOTHING", lote)
    return len(novos)


def _perfil(r: dict) -> tuple:
    aliq = (r.get("aliquotaicms") or "").strip().upper()
    if aliq != "FF":
        n = _num(aliq)
        aliq = _fmt(n) if n is not None else ""
    return (
        (r.get("uf") or "").strip().upper(), (r.get("cst") or "").strip(), aliq,
        (r.get("cstpiscofinsEntrada") or "").strip(), (r.get("cstpiscofinsSaida") or "").strip(),
        _fmt(_num(r.get("aliquotapisEntrada"))), _fmt(_num(r.get("aliquotacofinsEntrada"))),
        _fmt(_num(r.get("aliquotapisSaida"))), _fmt(_num(r.get("aliquotacofinsSaida"))),
        (r.get("cstIPI") or "").strip(), _fmt(_num(r.get("aliquotaIPI"))),
    )


def _por_regime(p: tuple, regime: str) -> tuple:
    """Ajusta o PIS/COFINS ao regime. Lucro presumido/real: alíquotas do Odoo, e alíquota zero vira CST 05.
    Simples e MEI: o que era 01 vira 99 sem alíquota; monofásico (04) e alíquota zero (05) ficam; a entrada não gera crédito."""
    uf, cst, aliq, ce, cs, pe, cfe, ps, cfs, cipi, aipi = p
    zero = lambda s: s in ("0", "")  # noqa: E731
    if cs == "06" or (cs == "01" and zero(ps) and zero(cfs)):
        cs = "05"
    if regime == "simples":
        if cs == "01":
            cs, ps, cfs = "99", "0", "0"
        if ce in ("50", "51", "52", "53", "54", "55", "56", "60", "61", "62", "63", "64", "65", "66"):
            ce = "70"
        pe = cfe = "0"
    return (uf, cst, aliq, ce, cs, pe, cfe, ps, cfs, cipi, aipi, regime)


def _nome(p: tuple) -> str:
    uf, cst, aliq, ce, cs, pe, cfe, ps, cfs, cipi, aipi, regime = p
    if cst in _ST:
        icms = "ICMS ST" if cst == "60" else f"ICMS CST {cst}"
    elif cst == "00":
        icms = f"Tributado {aliq}%" if aliq else "Tributado"
    else:
        icms = f"ICMS CST {cst}" + (f" {aliq}" if aliq else "")
    nome = f"{uf} · {icms} · PIS/COFINS entrada {ce or '—'} ({pe}%/{cfe}%) saída {cs or '—'} ({ps}%/{cfs}%)"
    if cipi not in ("", "99") or aipi != "0":
        nome += f" · IPI {cipi or '—'}" + (f" {aipi}%" if aipi != "0" else "")
    return nome + (" · Simples/MEI" if regime == "simples" else " · Lucro presumido/real")


def _cfops(cst: str) -> tuple[str, str]:
    """CFOP padrão do grupo: compra/venda de mercadoria para revenda; com ST (CST 60) é 1403/5405."""
    return ("1403", "5405") if cst in _ST else ("1102", "5102")


def completar_grupos(conn) -> int:
    """Grupos importados antes de ter CFOP, CST do IPI e origem: preenche o que está em branco (origem 0, IPI 49)."""
    n = 0
    for cst_st, ce, cs in ((True, "1403", "5405"), (False, "1102", "5102")):
        cond = "icms_cst_csosn IN ('10','30','60','70')" if cst_st else "icms_cst_csosn NOT IN ('10','30','60','70')"
        n += conn.execute(
            "UPDATE fiscal_grupo_tributacao SET cfop_entrada = COALESCE(cfop_entrada, %s), "
            "cfop_saida = COALESCE(cfop_saida, %s), ipi_cst_entrada = COALESCE(ipi_cst_entrada, '49'), "
            "origem_mercadoria = COALESCE(origem_mercadoria, '0') "
            f"WHERE hlc = 'migracao' AND uf IS NOT NULL AND {cond} "
            "AND (cfop_entrada IS NULL OR cfop_saida IS NULL OR ipi_cst_entrada IS NULL OR origem_mercadoria IS NULL)",
            (ce, cs)).rowcount
    return n


def remover_outros_estados(conn) -> int:
    """Os grupos importados valem só para o estado das empresas: tira os dos outros e os CESTs que ficaram soltos."""
    ufs = [(r[0] or "").strip().upper() for r in conn.execute("SELECT uf FROM core_company").fetchall()]
    ufs = sorted({u for u in ufs if u})
    if not ufs:
        return 0
    n = conn.execute("DELETE FROM fiscal_grupo_tributacao WHERE hlc = 'migracao' AND uf IS NOT NULL "
                     "AND NOT (uf = ANY(%s))", (ufs,)).rowcount
    if n:
        conn.execute(
            "DELETE FROM fiscal_cest c WHERE c.hlc = 'migracao' "
            "AND NOT EXISTS (SELECT 1 FROM catalogo_grupo_vinculo v WHERE v.cest_id = c.id) "
            "AND NOT EXISTS (SELECT 1 FROM core_produto p WHERE p.cest_id = c.id)")
    return n


def _cod_ncm(v) -> str:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d if len(d) == 8 and d != "00000000" else ""


def _cod_cest(v) -> str:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d if len(d) == 7 and d != "0000000" else ""


def aplicar_regras(conn) -> dict:
    """Cria os CESTs, os grupos de tributação e os vínculos das regras do Odoo. Uma vez só."""
    regimes: dict[str, set] = {}                       # UF → regimes das empresas daquele estado
    for uf_, reg_ in conn.execute("SELECT uf, regime_tributario FROM core_company").fetchall():
        if (uf_ or "").strip():
            regimes.setdefault(uf_.strip().upper(), set()).add(
                "simples" if reg_ in ("simples", "simples_excesso", "mei") else "normal")
    linhas = [r for r in _linhas("regras_odoo.csv") if (r.get("uf") or "").strip().upper() in regimes]
    if not linhas or conn.execute(
            "SELECT 1 FROM fiscal_grupo_tributacao WHERE hlc = 'migracao' AND regime IS NOT NULL LIMIT 1").fetchone():
        return {}
    conn.execute(                                      # importação antiga, sem regime: refeita por regime
        "DELETE FROM fiscal_grupo_tributacao g WHERE g.hlc = 'migracao' AND g.regime IS NULL AND g.uf IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM core_produto p WHERE p.grupo_tributacao_id = g.id)")
    ncm_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_ncm WHERE company_id IS NULL").fetchall()}
    cest_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_cest WHERE company_id IS NULL").fetchall()}
    # CEST e NCM que já estão em grupos feitos à mão: ficam como estão
    do_usuario_cest = {r[0] for r in conn.execute(
        "SELECT cest_id FROM catalogo_grupo_vinculo WHERE cest_id IS NOT NULL").fetchall()}
    do_usuario_ncm = {r[0] for r in conn.execute(
        "SELECT ncm_id FROM catalogo_grupo_vinculo WHERE cest_id IS NULL AND ncm_id IS NOT NULL").fetchall()}

    cests, grupos, vinculos, vistos = {}, {}, [], set()
    puladas = repetidas = sem_ncm = 0
    for r in linhas:
        ncm, cest, uf = _cod_ncm(r.get("ncm")), _cod_cest(r.get("cest")), (r.get("uf") or "").strip().upper()
        if not ncm or ncm not in ncm_id or not uf:
            sem_ncm += 1
            continue
        chave = (uf, ncm, cest)
        if chave in vistos:
            repetidas += 1
            continue
        vistos.add(chave)
        if cest and cest not in cest_id and cest not in cests:
            cests[cest] = (_id("cest", cest), cest, (r.get("descricao") or cest).strip()[:200], ncm_id[ncm])
        cid = cest_id.get(cest) or (cests[cest][0] if cest else None)
        if (cest and cid in do_usuario_cest) or (not cest and ncm_id[ncm] in do_usuario_ncm):
            puladas += 1
            continue
        for reg in sorted(regimes[uf]):
            p = _por_regime(_perfil(r), reg)
            gid = _id("grupo", _nome(p))
            grupos.setdefault(gid, (p, _nome(p)))
            vinculos.append((_id("vinculo", gid, ncm, cest), gid, cid, ncm_id[ncm],
                             _num(r.get("mvaOriginal")), _num(r.get("mvaAliquota4")),
                             _num(r.get("mvaAliquota7")), _num(r.get("mvaAliquota12"))))

    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fiscal_cest (id, company_id, codigo, descricao, ncm_id, hlc, sync_status) "
            "VALUES (%s, NULL, %s, %s, %s, 'migracao', 'synced') ON CONFLICT DO NOTHING", list(cests.values()))
        rows = []
        for gid, (p, nome) in grupos.items():
            uf, cst, aliq, ce, cs, pe, cfe, ps, cfs, cipi, aipi, reg = p
            n = lambda s: Decimal(s.replace(",", "."))  # noqa: E731
            rows.append((gid, nome, uf, cst or None, aliq or None, ce or None, ce or None, n(pe), n(cfe),
                         cs or None, cs or None, n(ps), n(cfs), cipi or None, n(aipi),
                         "st" if cst in _ST else None, reg, *_cfops(cst)))
        cur.executemany(
            "INSERT INTO fiscal_grupo_tributacao (id, company_id, nome, uf, icms_cst_csosn, icms_aliquota, "
            "pis_cst_entrada, cofins_cst_entrada, pis_percentual_entrada, cofins_percentual_entrada, "
            "pis_cst_saida, cofins_cst_saida, pis_percentual_saida, cofins_percentual_saida, "
            "ipi_cst_saida, ipi_percentual_entrada, apuracao_icms, regime, hlc, sync_status, "
            "cfop_entrada, cfop_saida, ipi_cst_entrada, origem_mercadoria) "
            "VALUES (%s, NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'migracao', 'synced', "
            "%s, %s, '49', '0') "
            "ON CONFLICT DO NOTHING", rows)
        for lote in _lotes(vinculos):
            cur.executemany(
                "INSERT INTO catalogo_grupo_vinculo (id, grupo_id, cest_id, ncm_id, mva_original, mva_4, mva_7, mva_12) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING", lote)
    return {"cests": len(cests), "grupos": len(grupos), "vinculos": len(vinculos), "puladas": puladas,
            "repetidas": repetidas, "sem_ncm": sem_ncm}


def garantir(conn) -> None:
    from mooduo.db import env_transaction

    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    if not ids:
        return
    with env_transaction(conn, user_id=None, company_id=ids[0], company_ids=ids) as env:
        if "fiscal.ncm" not in env or "fiscal.grupo_tributacao" not in env:
            return
        c = env.conn
        novos = aplicar_ncms(c)
        r = aplicar_regras(c)
        completos = completar_grupos(c)
        fora = remover_outros_estados(c)
    if novos:
        log.info("%s NCMs cadastrados", novos)
    if r:
        log.info("regras fiscais do Odoo: %s", r)
    if fora:
        log.info("%s grupos de tributação de outros estados removidos", fora)
    if completos:
        log.info("%s grupos de tributação completados (CFOP, IPI, origem)", completos)
