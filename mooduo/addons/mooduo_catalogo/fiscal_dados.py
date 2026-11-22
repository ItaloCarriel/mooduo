"""Dados fiscais de partida do catálogo: todos os NCMs (Siscomex) e a tributação por estado que a empresa já usava.

Roda na subida e não repete: o NCM só entra se ainda não existe, e a tributação (do NCM e do CEST, por estado) entra uma
vez só, para quem edita ou apaga depois não ter o dado de volta. Só entra o estado das empresas cadastradas.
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


def _aliq(v) -> str | None:
    t = str(v or "").strip().upper()
    if not t:
        return None
    if t in ("FF", "II", "NN"):
        return t
    n = _num(t)
    return None if n is None else format(n.normalize(), "f").replace(".", ",")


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


def _cod_ncm(v) -> str:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d if len(d) == 8 and d != "00000000" else ""


def _cod_cest(v) -> str:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d if len(d) == 7 and d != "0000000" else ""


def _valores(r: dict, cst: str) -> dict:
    """(ICMS por estado, federais) de uma linha do Odoo. Com ST (CST 10, 30, 60, 70) o CFOP é 1403/5405; senão 1102/5102."""
    st = cst in _ST
    dec = lambda k: _num(r.get(k)) or None  # noqa: E731 — percentual zero fica em branco
    icms = {
        "icms_cst_csosn": cst or None, "icms_aliquota": _aliq(r.get("aliquotaicms")),
        "origem_mercadoria": "0", "cfop_entrada": "1403" if st else "1102", "cfop_saida": "5405" if st else "5102",
        "apuracao_icms": "st" if st else None,
        "mva_original": dec("mvaOriginal"), "mva_4": dec("mvaAliquota4"),
        "mva_7": dec("mvaAliquota7"), "mva_12": dec("mvaAliquota12"),
    }
    federais = {
        "pis_cst_entrada": (r.get("cstpiscofinsEntrada") or "").strip() or None,
        "cofins_cst_entrada": (r.get("cstpiscofinsEntrada") or "").strip() or None,
        "pis_percentual_entrada": dec("aliquotapisEntrada"), "cofins_percentual_entrada": dec("aliquotacofinsEntrada"),
        "pis_cst_saida": (r.get("cstpiscofinsSaida") or "").strip() or None,
        "cofins_cst_saida": (r.get("cstpiscofinsSaida") or "").strip() or None,
        "pis_percentual_saida": dec("aliquotapisSaida"), "cofins_percentual_saida": dec("aliquotacofinsSaida"),
        "ipi_cst_entrada": "49", "ipi_cst_saida": (r.get("cstIPI") or "").strip() or None,
        "ipi_percentual_entrada": dec("aliquotaIPI"),
    }
    return icms, federais


def aplicar_tributacao(conn) -> dict:
    """Tributação do Odoo: linha sem CEST é do NCM (tributado); linha com CEST é do CEST (ST, PIS/COFINS próprios).

    Só dos estados das empresas. Cria os CESTs que faltam. Os grupos de tributação importados antes saem."""
    ufs = {(r[0] or "").strip().upper() for r in conn.execute("SELECT uf FROM core_company").fetchall()} - {""}
    linhas = [r for r in _linhas("regras_odoo.csv") if (r.get("uf") or "").strip().upper() in ufs]
    if not linhas or conn.execute("SELECT 1 FROM fiscal_tributacao LIMIT 1").fetchone():
        return {}
    conn.execute(
        "DELETE FROM fiscal_grupo_tributacao g WHERE g.hlc = 'migracao' AND g.uf IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM core_produto p WHERE p.grupo_tributacao_id = g.id)")
    ncm_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_ncm WHERE company_id IS NULL").fetchall()}
    cest_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_cest WHERE company_id IS NULL").fetchall()}
    cests, trib, vistos, federais = {}, [], set(), []
    repetidas = sem_ncm = 0
    for r in linhas:
        ncm, cest, uf = _cod_ncm(r.get("ncm")), _cod_cest(r.get("cest")), (r.get("uf") or "").strip().upper()
        if not ncm or ncm not in ncm_id:
            sem_ncm += 1
            continue
        chave = ("cest", cest, uf) if cest else ("ncm", ncm, uf)
        if chave in vistos:
            repetidas += 1
            continue
        vistos.add(chave)
        if cest and cest not in cest_id and cest not in cests:
            cests[cest] = (_id("cest", cest), cest, (r.get("descricao") or cest).strip()[:200], ncm_id[ncm])
        dono = (None, cest_id.get(cest) or cests[cest][0]) if cest else (ncm_id[ncm], None)
        icms, fed = _valores(r, (r.get("cst") or "").strip())
        trib.append((_id("trib", *chave), dono[0], dono[1], uf, icms))
        federais.append((dono, fed))

    if not trib:
        return {}
    colunas = list(trib[0][4])
    sql = (f"INSERT INTO fiscal_tributacao (id, ncm_id, cest_id, uf, {', '.join(colunas)}) "
           f"VALUES (%s, %s, %s, %s, {', '.join(['%s'] * len(colunas))}) ON CONFLICT DO NOTHING")
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fiscal_cest (id, company_id, codigo, descricao, ncm_id, hlc, sync_status) "
            "VALUES (%s, NULL, %s, %s, %s, 'migracao', 'synced') ON CONFLICT DO NOTHING", list(cests.values()))
        for lote in _lotes(trib):
            cur.executemany(sql, [(i, n, c, u, *[v[k] for k in colunas]) for i, n, c, u, v in lote])
        for (ncm_, cest_), fed in federais:                 # PIS, COFINS e IPI são federais: vão para o NCM/CEST
            tabela, quem = ("fiscal_ncm", ncm_) if ncm_ else ("fiscal_cest", cest_)
            cols = list(fed)
            cur.execute(f"UPDATE {tabela} SET " + ", ".join(f"{c} = %s" for c in cols) + " WHERE id = %s",
                        (*[fed[c] for c in cols], quem))
    por_cest = sum(1 for t in trib if t[2])
    return {"cests_novos": len(cests), "tributacao_cest": por_cest, "tributacao_ncm": len(trib) - por_cest,
            "repetidas": repetidas, "sem_ncm": sem_ncm}


def _ncms_de(valor, todos: list[str]) -> list[str]:
    """NCM de 8 dígitos vale por si; com menos (posição, capítulo) é prefixo e vale para os NCMs que começam por ele."""
    d = "".join(ch for ch in str(valor or "") if ch.isdigit())
    if len(d) == 8:
        return [d] if d in set(todos) else []
    return [n for n in todos if n.startswith(d)] if 2 <= len(d) < 8 else []


def aplicar_sefin(conn) -> dict:
    """Anexos da SEFIN-RO (Decreto 22.721/2018): isentos (Anexo I, por NCM) e ST com MVA (Anexo VI, por CEST).

    Só para empresas de Rondônia. O que já está cadastrado fica: do Anexo I entram os NCMs sem tributação em RO (CST 40,
    isento) e do Anexo VI os CESTs que faltavam, além do MVA em branco ou zero dos que já existem. Uma vez só."""
    if not conn.execute("SELECT 1 FROM core_company WHERE upper(btrim(uf)) = 'RO' LIMIT 1").fetchone():
        return {}
    if conn.execute("SELECT 1 FROM fiscal_tributacao WHERE uf = 'RO' AND ncm_id IS NOT NULL AND icms_cst_csosn = '40' "
                    "AND icms_aliquota = 'II' LIMIT 1").fetchone():
        return {}
    ncm_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_ncm WHERE company_id IS NULL").fetchall()}
    todos = sorted(ncm_id)
    cest_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_cest WHERE company_id IS NULL").fetchall()}
    com_ncm = {r[0] for r in conn.execute("SELECT ncm_id FROM fiscal_tributacao WHERE uf = 'RO' AND ncm_id IS NOT NULL").fetchall()}
    com_cest = {r[0] for r in conn.execute("SELECT cest_id FROM fiscal_tributacao WHERE uf = 'RO' AND cest_id IS NOT NULL").fetchall()}

    cests, linhas, completar, isentos, st_novos = {}, [], [], set(), set()
    base_iso = {"icms_cst_csosn": "40", "icms_aliquota": "II", "origem_mercadoria": "0", "cfop_entrada": "1102",
                "cfop_saida": "5102"}
    for r in _linhas("sefin_isentos.csv"):
        if "vencid" in (r.get("observacao") or "").lower():
            continue
        for ncm in _ncms_de(r.get("ncm"), todos):
            if ncm_id[ncm] in com_ncm or ncm in isentos:
                continue
            isentos.add(ncm)
            linhas.append((_id("trib-iso", ncm), ncm_id[ncm], None, "RO", base_iso))
    for r in _linhas("sefin_st.csv"):
        cest = _cod_cest(r.get("cest"))
        ncms = _ncms_de(r.get("ncm"), todos)
        if not cest or not ncms or cest in st_novos:
            continue
        mva = {k: _num(r.get(k)) for k in ("mva_original", "mva_4", "mva_7", "mva_12")}
        if cest in cest_id and cest_id[cest] in com_cest:
            completar.append((mva["mva_original"], mva["mva_4"], mva["mva_7"], mva["mva_12"], cest_id[cest]))
            st_novos.add(cest)
            continue
        if cest not in cest_id and cest not in cests:
            cests[cest] = (_id("cest", cest), cest, (r.get("descricao") or cest).strip()[:200], ncm_id[ncms[0]])
        st_novos.add(cest)
        cid = cest_id.get(cest) or cests[cest][0]
        linhas.append((_id("trib-st", cest), None, cid, "RO",
                       {"icms_cst_csosn": "60", "icms_aliquota": "FF", "origem_mercadoria": "0", "cfop_entrada": "1403",
                        "cfop_saida": "5405", "apuracao_icms": "st", **mva}))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fiscal_cest (id, company_id, codigo, descricao, ncm_id, hlc, sync_status) "
            "VALUES (%s, NULL, %s, %s, %s, 'migracao', 'synced') ON CONFLICT DO NOTHING", list(cests.values()))
        for i, ncm, cest, uf, v in linhas:
            cols = list(v)
            cur.execute(f"INSERT INTO fiscal_tributacao (id, ncm_id, cest_id, uf, {', '.join(cols)}) "
                        f"VALUES (%s, %s, %s, %s, {', '.join(['%s'] * len(cols))}) ON CONFLICT DO NOTHING",
                        (i, ncm, cest, uf, *[v[k] for k in cols]))
        cur.executemany(
            "UPDATE fiscal_tributacao SET "
            "mva_original = CASE WHEN COALESCE(mva_original, 0) = 0 THEN COALESCE(%s, mva_original) ELSE mva_original END, "
            "mva_4 = CASE WHEN COALESCE(mva_4, 0) = 0 THEN COALESCE(%s, mva_4) ELSE mva_4 END, "
            "mva_7 = CASE WHEN COALESCE(mva_7, 0) = 0 THEN COALESCE(%s, mva_7) ELSE mva_7 END, "
            "mva_12 = CASE WHEN COALESCE(mva_12, 0) = 0 THEN COALESCE(%s, mva_12) ELSE mva_12 END "
            "WHERE cest_id = %s AND uf = 'RO'", completar)
    return {"ncms_isentos": len(isentos), "cests_novos": len(cests), "mva_completado": len(completar)}


_PERCENTUAIS = {
    "fiscal_ncm": ("ibpt_aliquota_nacional", "ibpt_aliquota_importada", "pis_percentual_entrada", "cofins_percentual_entrada",
                   "ipi_percentual_entrada", "pis_percentual_saida", "cofins_percentual_saida"),
    "fiscal_cest": ("pis_percentual_entrada", "cofins_percentual_entrada", "ipi_percentual_entrada",
                    "pis_percentual_saida", "cofins_percentual_saida"),
    "fiscal_tributacao": ("icms_aliquota_credito", "icms_fecoep_percentual", "icms_st_mva_percentual", "icms_st_aliquota",
                          "mva_original", "mva_4", "mva_7", "mva_12"),
}


def limpar_zeros(conn) -> int:
    """Percentual 0 ou 0,00 não se guarda: vira vazio (nas contas, vazio vale zero)."""
    n = 0
    for tabela, cols in _PERCENTUAIS.items():
        for c in cols:
            n += conn.execute(f"UPDATE {tabela} SET {c} = NULL WHERE {c} = 0").rowcount
    return n


def vincular_cest_ncm(conn) -> int:
    """Liga cada CEST a todos os NCMs em que aparece (regras do Odoo e Anexo VI da SEFIN-RO). Só roda se ainda não há
    CEST com mais de um NCM."""
    if conn.execute("SELECT 1 FROM fiscal_cest_ncm GROUP BY cest_id HAVING count(*) > 1 LIMIT 1").fetchone():
        return 0
    ncm_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_ncm WHERE company_id IS NULL").fetchall()}
    cest_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_cest WHERE company_id IS NULL").fetchall()}
    todos = sorted(ncm_id)
    pares = set()
    for r in _linhas("regras_odoo.csv"):
        cest, ncm = _cod_cest(r.get("cest")), _cod_ncm(r.get("ncm"))
        if cest in cest_id and ncm in ncm_id:
            pares.add((cest_id[cest], ncm_id[ncm]))
    for r in _linhas("sefin_st.csv"):
        cest = _cod_cest(r.get("cest"))
        if cest in cest_id:
            pares.update((cest_id[cest], ncm_id[n]) for n in _ncms_de(r.get("ncm"), todos))
    with conn.cursor() as cur:
        for lote in _lotes(sorted(pares, key=str)):
            cur.executemany("INSERT INTO fiscal_cest_ncm (cest_id, ncm_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", lote)
    return len(pares)


def completar_segmentos(conn) -> int:
    """Segmento do CEST pelos 2 primeiros dígitos do código (segmentos do Anexo VI da SEFIN-RO), onde está em branco."""
    n = 0
    for r in _linhas("cest_segmentos.csv"):
        n += conn.execute("UPDATE fiscal_cest SET segmento = %s WHERE codigo LIKE %s AND COALESCE(btrim(segmento), '') = ''",
                          (r["segmento"], r["prefixo"] + "%")).rowcount
    return n


def migrar_federais(conn) -> int:
    """PIS, COFINS e IPI saem das linhas por estado e vão para o NCM e o CEST (são federais). Roda até não haver mais coluna."""
    existe = {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'fiscal_tributacao'").fetchall()}
    cols = [c for c in _FEDERAIS if c in existe]
    if not cols:
        return 0
    n = 0
    for c in cols:
        for dono, tabela in (("ncm_id", "fiscal_ncm"), ("cest_id", "fiscal_cest")):
            n += conn.execute(
                f"UPDATE {tabela} d SET {c} = t.{c} FROM (SELECT DISTINCT ON ({dono}) {dono} AS dono, {c} FROM fiscal_tributacao "
                f"WHERE {dono} IS NOT NULL AND {c} IS NOT NULL ORDER BY {dono}, uf) t "
                f"WHERE t.dono = d.id AND d.{c} IS NULL").rowcount
        conn.execute(f"ALTER TABLE fiscal_tributacao DROP COLUMN {c}")
    return n


_FEDERAIS = ("pis_cst_entrada", "cofins_cst_entrada", "pis_percentual_entrada", "cofins_percentual_entrada",
             "ipi_cst_entrada", "ipi_tipo_aliquota_entrada", "ipi_percentual_entrada", "pis_cst_saida", "cofins_cst_saida",
             "pis_percentual_saida", "cofins_percentual_saida", "ipi_cst_saida", "ipi_tipo_aliquota_saida")


# --------------------------------------------------------------------------- pesquisa de tributação (padrão de instalação)
_PESQUISA = _DADOS / "tributacao_pesquisada.jsonl"


def aplicar_pesquisa(conn) -> dict:
    """Carrega ``data/tributacao_pesquisada.jsonl``: tributação por NCM e CEST (RO, AC, MT) com o FUNDAMENTO LEGAL e a fonte de cada
    definição, gerada pelo agendamento ``tributacao-ncm-lote`` (``scripts/tributacao_lote.py exportar``).

    É dado padrão de instalação: toda base nova nasce com ele. Nunca atropela o que já existe (só preenche campo vazio), cria o
    CEST que falta e o vínculo CEST x NCM com a UF. Só entram os estados das empresas cadastradas (como o resto dos dados de
    partida); a conferência é por impressão digital do arquivo + estados, então não relê o arquivo a cada subida."""
    import hashlib
    import json

    if not _PESQUISA.exists():
        return {}
    ufs = sorted({(r[0] or "").strip().upper() for r in conn.execute("SELECT uf FROM core_company").fetchall()} - {""})
    if not ufs:
        return {}
    conn.execute("CREATE TABLE IF NOT EXISTS fiscal_pesquisa_carga (id integer PRIMARY KEY, impressao text NOT NULL, "
                 "aplicada_em timestamptz NOT NULL DEFAULT now())")
    bruto = _PESQUISA.read_bytes()
    marca = hashlib.sha256(bruto + ",".join(ufs).encode()).hexdigest()
    atual = conn.execute("SELECT impressao FROM fiscal_pesquisa_carga WHERE id = 1").fetchone()
    if atual and atual[0] == marca:
        return {}
    ncm_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_ncm WHERE company_id IS NULL").fetchall()}
    cest_id = {r[0]: r[1] for r in conn.execute("SELECT codigo, id FROM fiscal_cest WHERE company_id IS NULL").fetchall()}
    colunas = {t: {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s", (t,))}
               for t in ("fiscal_ncm", "fiscal_cest", "fiscal_tributacao")}
    cont = {"ncms": 0, "tributacoes": 0, "cests_novos": 0, "vinculos": 0}

    def federal(tabela, rid, bloco):
        campos = {k: v for k, v in (bloco or {}).get("campos", {}).items() if k in colunas[tabela]}
        if not campos or not bloco.get("base_legal"):
            return
        sets = ", ".join(f"{k} = COALESCE({k}, %s)" for k in campos)
        conn.execute(f"UPDATE {tabela} SET {sets}, fundamento_federal = COALESCE(fundamento_federal, %s), "
                     f"fonte_federal = COALESCE(fonte_federal, %s) WHERE id = %s",
                     (*campos.values(), bloco["base_legal"], bloco.get("fonte"), rid))

    def icms(dono, rid, chave, blocos):
        for uf, b in (blocos or {}).items():
            campos = {k: v for k, v in (b.get("campos") or {}).items() if k in colunas["fiscal_tributacao"]}
            if uf not in ufs or not campos or not b.get("base_legal"):
                continue
            nomes = list(campos)
            conn.execute(
                f"INSERT INTO fiscal_tributacao (id, {dono}, uf, {', '.join(nomes)}, fundamento_legal, fonte_url) "
                f"VALUES (%s, %s, %s, {', '.join(['%s'] * len(nomes))}, %s, %s) "
                f"ON CONFLICT ({dono}, uf) WHERE {dono} IS NOT NULL DO UPDATE SET "
                + ", ".join(f"{k} = COALESCE(fiscal_tributacao.{k}, EXCLUDED.{k})" for k in nomes)
                + ", fundamento_legal = COALESCE(fiscal_tributacao.fundamento_legal, EXCLUDED.fundamento_legal)"
                  ", fonte_url = COALESCE(fiscal_tributacao.fonte_url, EXCLUDED.fonte_url)",
                (_id("pesq", dono, chave, uf), rid, uf, *campos.values(), b["base_legal"], b.get("fonte")))
            cont["tributacoes"] += 1

    with open(_PESQUISA, encoding="utf-8") as f:
        for linha in f:
            if not linha.strip():
                continue
            d = json.loads(linha)
            nid = ncm_id.get(d["ncm"])
            if not nid:
                continue
            cont["ncms"] += 1
            federal("fiscal_ncm", nid, d.get("federal"))
            icms("ncm_id", nid, d["ncm"], d.get("icms"))
            for c in d.get("cests") or []:
                cid = cest_id.get(c["cest"])
                if not cid and c.get("descricao") and c.get("base_legal"):
                    cid = _id("cest", c["cest"])
                    conn.execute("INSERT INTO fiscal_cest (id, company_id, codigo, descricao, segmento, fundamento_legal, fonte_url, "
                                 "hlc, sync_status) VALUES (%s, NULL, %s, %s, %s, %s, %s, 'migracao', 'synced') ON CONFLICT DO NOTHING",
                                 (cid, c["cest"], c["descricao"][:200], c.get("segmento"), c["base_legal"], c.get("fonte")))
                    cest_id[c["cest"]] = cid
                    cont["cests_novos"] += 1
                if not cid:
                    continue
                federal("fiscal_cest", cid, c.get("federal"))
                icms("cest_id", cid, c["cest"], c.get("icms"))
                for uf, v in (c.get("vinculo") or {}).items():
                    if uf in ufs and v.get("base_legal") and v.get("fonte"):
                        conn.execute("INSERT INTO fiscal_cest_ncm (cest_id, ncm_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (cid, nid))
                        conn.execute("INSERT INTO fiscal_cest_ncm_uf (cest_id, ncm_id, uf, fundamento_legal, fonte_url) "
                                     "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING", (cid, nid, uf, v["base_legal"], v["fonte"]))
                        cont["vinculos"] += 1
    conn.execute("INSERT INTO fiscal_pesquisa_carga (id, impressao) VALUES (1, %s) ON CONFLICT (id) DO UPDATE SET "
                 "impressao = EXCLUDED.impressao, aplicada_em = now()", (marca,))
    return cont


def garantir(conn) -> None:
    from mooduo.db import env_transaction

    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    if not ids:
        return
    with env_transaction(conn, user_id=None, company_id=ids[0], company_ids=ids) as env:
        if "fiscal.ncm" not in env or "fiscal.tributacao" not in env:
            return
        c = env.conn
        movidos = migrar_federais(c)
        novos = aplicar_ncms(c)
        r = aplicar_tributacao(c)
        sefin = aplicar_sefin(c)
        pares = vincular_cest_ncm(c)
        segmentos = completar_segmentos(c)
        zeros = limpar_zeros(c)
        pesquisa = aplicar_pesquisa(c)
    if pesquisa:
        log.info("tributação pesquisada (padrão de instalação): %s", pesquisa)
    if zeros:
        log.info("%s percentuais zerados ficaram em branco", zeros)
    if segmentos:
        log.info("%s CESTs receberam o segmento", segmentos)
    if movidos:
        log.info("PIS, COFINS e IPI levados das linhas por estado para o NCM e o CEST (%s valores)", movidos)
    if novos:
        log.info("%s NCMs cadastrados", novos)
    if r:
        log.info("tributação do NCM e do CEST (Odoo): %s", r)
    if sefin:
        log.info("anexos da SEFIN-RO: %s", sefin)
    if pares:
        log.info("%s ligações CEST × NCM", pares)
