"""Pesquisa de tributação por NCM em lotes (RO, AC e MT) — suporte do agendamento local ``tributacao-ncm-lote``.

Roda DENTRO do contêiner do Mooduo, lendo este arquivo pela entrada padrão, assim a versão do repositório é sempre a usada:

    docker exec -i mooduo-app-1 python - proximos 10 < scripts/tributacao_lote.py
    docker cp lote.json mooduo-app-1:/tmp/lote.json
    docker exec -i mooduo-app-1 python - gravar /tmp/lote.json < scripts/tributacao_lote.py   (JSON do lote: ver abaixo)

Os dois comandos escrevem JSON na saída. Quem pesquisa (o agente do agendamento) NÃO escreve no banco: entrega o JSON e este script
valida contra as listas do próprio Mooduo e grava pelo ORM (empresa, RLS e fila de sincronização valem como em qualquer tela).

Regras de gravação (o sistema já tem dado da empresa; pesquisa nunca atropela):
* só preenche campo VAZIO; valor diferente do que já existe vira ``divergencias`` no retorno e na observação, nada é trocado;
* NCM: PIS, COFINS e IPI (federais) ficam no próprio NCM; ICMS, CFOP e MVA ficam em ``fiscal.tributacao`` por UF;
* CEST: o ICMS ST do CEST vai em ``fiscal.tributacao`` do CEST por UF, e o PIS/COFINS/IPI do CEST (se diferentes) no CEST;
* valor sem fonte, ou que o agente marcou ``sem_dado``, NÃO é gravado: fica registrado como pesquisado sem dado.

Formato do JSON de ``gravar`` (lista, um item por NCM do lote):
[{"ncm": "84713012", "observacao": "...",
  "federal": {"status": "ok|sem_dado", "fonte": "URL", "base_legal": "texto curto", "campos": {"pis_cst_saida": "01", ...}},
  "icms": {"RO": {"status": "ok|sem_dado", "fonte": "URL", "base_legal": "...", "campos": {"icms_cst_csosn": "00", "icms_aliquota": "17,5",
                  "cfop_saida": "5102", "mva_original": 35, ...}}, "AC": {...}, "MT": {...}},
  "cests": [{"cest": "0100100", "federal": {...igual acima...}, "icms": {"RO": {...}, "AC": {...}, "MT": {...}}}]}]
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid

sys.path.insert(0, "/app")

UFS = ("RO", "AC", "MT")
STATUS_OK = {"ok", "sem_dado"}
CAMPOS_ICMS = ("apuracao_icms", "mva_original", "mva_4", "mva_7", "mva_12", "cfop_entrada", "cfop_saida", "icms_aliquota",
               "icms_aliquota_credito", "icms_cst_csosn", "icms_fecoep_percentual", "icms_modalidade_bc", "icms_st_aliquota",
               "icms_st_modalidade_bc", "icms_st_mva_percentual", "origem_mercadoria")
DDL = """
CREATE TABLE IF NOT EXISTS fiscal_ncm_pesquisa (
  ncm_id        uuid PRIMARY KEY REFERENCES fiscal_ncm(id) ON DELETE CASCADE,
  situacao      text NOT NULL DEFAULT 'pendente' CHECK (situacao IN ('pendente','parcial','concluida','sem_dado')),
  federal       text, icms_ro text, icms_ac text, icms_mt text, cests text,
  fontes        jsonb NOT NULL DEFAULT '[]',
  observacao    text,
  tentativas    integer NOT NULL DEFAULT 0,
  pesquisado_em timestamptz NOT NULL DEFAULT now()
);
"""


def _admin():
    import psycopg

    url = os.environ["MOODUO_ADMIN_DATABASE_URL"]
    base = url.rsplit("/", 1)[0]                     # troca só o nome do banco (o último trecho), não o usuário
    return psycopg.connect(f"{base}/{os.environ.get('MOODUO_DB_NAME', 'mooduo')}", autocommit=True)


def _empresa(conn):
    row = conn.execute("SELECT id FROM core_company ORDER BY (fiscal_emite_nfe OR fiscal_emite_mdfe) DESC NULLS LAST, local_created_at "
                       "LIMIT 1").fetchone() if _tem(conn, "core_company", "local_created_at") else conn.execute(
        "SELECT id FROM core_company LIMIT 1").fetchone()
    return row[0]


def _tem(conn, tabela, coluna):
    return bool(conn.execute("SELECT 1 FROM information_schema.columns WHERE table_name=%s AND column_name=%s",
                             (tabela, coluna)).fetchone())


def _ambiente():
    from mooduo import db
    from mooduo.modules.installer import import_models

    import_models(["mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_catalogo"])
    db.init_pool()
    with _admin() as conn:
        conn.execute(DDL)
        empresa = _empresa(conn)
    return db, empresa


def _num(v):
    return None if v in (None, "") else v


# --------------------------------------------------------------------------- proximos
def proximos(n: int) -> dict:
    with _admin() as conn:
        conn.execute(DDL)
        ncms = conn.execute(
            """SELECT n.id, n.codigo, n.descricao FROM fiscal_ncm n LEFT JOIN fiscal_ncm_pesquisa p ON p.ncm_id = n.id
                WHERE n.deleted_at IS NULL AND (p.ncm_id IS NULL OR (p.situacao = 'parcial' AND p.tentativas < 3))
                ORDER BY (p.ncm_id IS NOT NULL) DESC,
                         EXISTS (SELECT 1 FROM core_produto pr WHERE pr.ncm_id = n.id) DESC,
                         EXISTS (SELECT 1 FROM fiscal_cest_ncm v WHERE v.ncm_id = n.id) DESC, n.codigo LIMIT %s""", (n,)).fetchall()
        colunas_f = [c for (c,) in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name='fiscal_ncm' "
                                                  "AND (column_name LIKE 'pis_%%' OR column_name LIKE 'cofins_%%' OR column_name LIKE 'ipi_%%') "
                                                  "ORDER BY column_name").fetchall()]
        colunas_t = [c for (c,) in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name='fiscal_tributacao' "
                                                  "AND column_name NOT IN ('id','ncm_id','cest_id') ORDER BY ordinal_position").fetchall()]
        saida = []
        for ncm_id, codigo, descricao in ncms:
            fed = conn.execute(f"SELECT {', '.join(colunas_f)} FROM fiscal_ncm WHERE id=%s", (ncm_id,)).fetchone()
            trib = conn.execute(f"SELECT {', '.join(colunas_t)} FROM fiscal_tributacao WHERE ncm_id=%s AND uf = ANY(%s) ORDER BY uf",
                                (ncm_id, list(UFS))).fetchall()
            cests = conn.execute("SELECT c.id, c.codigo, c.descricao FROM fiscal_cest c JOIN fiscal_cest_ncm v ON v.cest_id=c.id "
                                 "WHERE v.ncm_id=%s AND c.deleted_at IS NULL UNION SELECT c.id, c.codigo, c.descricao FROM fiscal_cest c "
                                 "WHERE c.ncm_id=%s AND c.deleted_at IS NULL ORDER BY 2", (ncm_id, ncm_id)).fetchall()
            item = {"ncm": codigo, "descricao": descricao,
                    "federal_atual": {k: _json(v) for k, v in zip(colunas_f, fed) if v is not None},
                    "icms_atual": {r[colunas_t.index("uf")]: {k: _json(v) for k, v in zip(colunas_t, r) if v is not None and k != "uf"}
                                   for r in trib},
                    "cests": []}
            for cid, ccod, cdesc in cests:
                ct = conn.execute(f"SELECT {', '.join(colunas_t)} FROM fiscal_tributacao WHERE cest_id=%s AND uf = ANY(%s) ORDER BY uf",
                                  (cid, list(UFS))).fetchall()
                item["cests"].append({"cest": ccod, "descricao": cdesc, "icms_atual": {
                    r[colunas_t.index("uf")]: {k: _json(v) for k, v in zip(colunas_t, r) if v is not None and k != "uf"} for r in ct}})
            saida.append(item)
        total, feitos = conn.execute("SELECT (SELECT count(*) FROM fiscal_ncm WHERE deleted_at IS NULL), "
                                     "(SELECT count(*) FROM fiscal_ncm_pesquisa WHERE situacao <> 'parcial')").fetchone()
    return {"lote": saida, "ufs": list(UFS), "progresso": {"ncm_total": total, "ncm_pesquisados": feitos}}


def _json(v):
    from decimal import Decimal

    return float(v) if isinstance(v, Decimal) else (str(v) if isinstance(v, uuid.UUID) else v)


# --------------------------------------------------------------------------- validação
def _limpa(modelo_cls, campos: dict, permitidos, avisos: list, rotulo: str) -> dict:
    """Valida cada campo no próprio campo do ORM (lista de CST, tipo numérico...) e devolve só o que vale."""
    out = {}
    for k, v in (campos or {}).items():
        if k not in permitidos or k not in modelo_cls._fields:
            avisos.append(f"{rotulo}: campo {k!r} ignorado (não é desta etapa)")
            continue
        if v in (None, ""):
            continue
        fld = modelo_cls._fields[k]
        try:
            if k == "icms_aliquota":
                t = str(v).strip().upper().replace(".", ",")
                if not re.fullmatch(r"\d{1,2}(,\d{1,2})?|FF|II|NN", t):
                    raise ValueError("alíquota de ICMS: percentual (17,5) ou FF, II ou NN")
                v = t
            else:
                v = fld.convert(v)
            if getattr(fld, "ttype", "") == "numeric" and v is not None and not (0 <= float(v) <= 1000):
                raise ValueError("percentual fora de 0 a 1000")
        except (ValueError, TypeError) as exc:
            avisos.append(f"{rotulo}: {k}={v!r} recusado ({exc})")
            continue
        out[k] = v
    return out


def _igual(a, b) -> bool:
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return str(a).strip().upper() == str(b).strip().upper()


def _aplica(rec, novos: dict, divergencias: list, rotulo: str) -> list:
    """Preenche só o que está vazio. Diferente do existente: não troca, anota."""
    atual = dict(rec._records[0])
    grava = {}
    for k, v in novos.items():
        if atual.get(k) in (None, ""):
            grava[k] = v
        elif not _igual(atual[k], v):
            divergencias.append(f"{rotulo}: {k} já é {atual[k]!r}; a pesquisa achou {v!r} (mantido o atual)")
    if grava:
        rec.write(grava)
    return sorted(grava)


# --------------------------------------------------------------------------- gravar
class _Simulado(Exception):
    pass


def gravar(itens: list, simular: bool = False) -> dict:
    db, empresa = _ambiente()
    resultado = []
    try:
        _gravar(db, empresa, itens, resultado, simular)
    except _Simulado:
        pass
    return {"resultado": resultado, "simulado": simular}


def _gravar(db, empresa, itens, resultado, simular):
    from mooduo.addons.mooduo_catalogo.models import FEDERAIS
    from mooduo.orm import Filter

    with db.pooled_env(user_id=None, company_id=empresa, company_ids=[empresa]) as env:
        Ncm, Cest, Trib = env["fiscal.ncm"], env["fiscal.cest"], env["fiscal.tributacao"]
        for item in itens:
            avisos, diverg, fontes, gravados = [], [], [], []
            codigo = re.sub(r"\D", "", str(item.get("ncm") or ""))
            ncm = Ncm.search(Filter.eq("codigo", codigo), limit=1)
            if not ncm:
                resultado.append({"ncm": codigo, "erro": "NCM não existe no cadastro"})
                continue
            status = {"federal": "nada", "RO": "nada", "AC": "nada", "MT": "nada", "cests": "nada"}

            def federal(alvo, bloco, rotulo):
                if not bloco:
                    return "nada"
                if bloco.get("status") == "sem_dado" or not bloco.get("campos"):
                    return "sem_dado"
                if not bloco.get("fonte"):
                    avisos.append(f"{rotulo}: federal sem fonte, não gravado")
                    return "sem_dado"
                novos = _limpa(type(alvo), bloco["campos"], set(FEDERAIS), avisos, rotulo + " federal")
                if not novos:
                    return "sem_dado"
                gravados.extend(f"{rotulo}.{c}" for c in _aplica(alvo, novos, diverg, rotulo + " federal"))
                fontes.append({"etapa": rotulo + " federal", "fonte": bloco["fonte"], "base_legal": bloco.get("base_legal")})
                return "ok"

            def icms(dono_campo, dono, blocos, rotulo):
                res = {}
                for uf in UFS:
                    b = (blocos or {}).get(uf)
                    if not b:
                        res[uf] = "nada"
                        continue
                    if b.get("status") == "sem_dado" or not b.get("campos"):
                        res[uf] = "sem_dado"
                        continue
                    if not b.get("fonte"):
                        avisos.append(f"{rotulo} {uf}: sem fonte, não gravado")
                        res[uf] = "sem_dado"
                        continue
                    novos = _limpa(Trib, b["campos"], set(CAMPOS_ICMS), avisos, f"{rotulo} {uf}")
                    if not novos:
                        res[uf] = "sem_dado"
                        continue
                    existente = Trib.search(Filter.and_(Filter.eq(dono_campo, dono.id), Filter.eq("uf", uf)), limit=1)
                    if existente:
                        mudou = _aplica(existente, novos, diverg, f"{rotulo} {uf}")
                    else:
                        Trib.create({dono_campo: dono.id, "uf": uf, **novos})
                        mudou = sorted(novos)
                    gravados.extend(f"{rotulo}.{uf}.{c}" for c in mudou)
                    fontes.append({"etapa": f"{rotulo} ICMS {uf}", "fonte": b["fonte"], "base_legal": b.get("base_legal")})
                    res[uf] = "ok"
                return res

            status["federal"] = federal(ncm, item.get("federal"), "NCM")
            for uf, s in icms("ncm_id", ncm, item.get("icms"), "NCM").items():
                status[uf] = s
            cest_status = []
            for c in item.get("cests") or []:
                cc = Cest.search(Filter.eq("codigo", re.sub(r"\D", "", str(c.get("cest") or ""))), limit=1)
                if not cc:
                    avisos.append(f"CEST {c.get('cest')} não existe no cadastro: ignorado")
                    continue
                sf = federal(cc, c.get("federal"), f"CEST {cc.codigo}")
                si = icms("cest_id", cc, c.get("icms"), f"CEST {cc.codigo}")
                cest_status.append("ok" if "ok" in (sf, *si.values()) else "sem_dado")
            if cest_status:
                status["cests"] = "ok" if "ok" in cest_status else "sem_dado"
            ok = [v for v in status.values() if v == "ok"]
            tinha_cests = bool(item.get("cests"))
            situacao = "concluida" if (status["federal"] == "ok" and all(status[u] != "nada" for u in UFS)) else (
                "parcial" if ok else "sem_dado")
            if situacao == "parcial" and not any(status[k] == "nada" for k in ("federal", *UFS)):
                situacao = "concluida"
            obs = " | ".join(x for x in [item.get("observacao")] + diverg + avisos if x)[:2000]
            with _admin() as conn:
              if not simular:
                conn.execute(
                    """INSERT INTO fiscal_ncm_pesquisa (ncm_id, situacao, federal, icms_ro, icms_ac, icms_mt, cests, fontes, observacao, tentativas)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,1)
                       ON CONFLICT (ncm_id) DO UPDATE SET situacao=EXCLUDED.situacao, federal=EXCLUDED.federal, icms_ro=EXCLUDED.icms_ro,
                         icms_ac=EXCLUDED.icms_ac, icms_mt=EXCLUDED.icms_mt, cests=EXCLUDED.cests, fontes=EXCLUDED.fontes,
                         observacao=EXCLUDED.observacao, tentativas=fiscal_ncm_pesquisa.tentativas+1, pesquisado_em=now()""",
                    (ncm.id, situacao, status["federal"], status["RO"], status["AC"], status["MT"], status["cests"],
                     json.dumps(fontes, ensure_ascii=False), obs))
            resultado.append({"ncm": codigo, "situacao": situacao, "status": status, "gravados": gravados,
                              "divergencias": diverg, "avisos": avisos, "tinha_cests": tinha_cests})
        if simular:
            raise _Simulado()


def situacao() -> dict:
    with _admin() as conn:
        conn.execute(DDL)
        linhas = conn.execute("SELECT situacao, count(*) FROM fiscal_ncm_pesquisa GROUP BY 1 ORDER BY 1").fetchall()
        total = conn.execute("SELECT count(*) FROM fiscal_ncm WHERE deleted_at IS NULL").fetchone()[0]
    return {"ncm_total": total, "por_situacao": dict(linhas)}


if __name__ == "__main__":
    comando = sys.argv[1] if len(sys.argv) > 1 else "situacao"
    if comando == "proximos":
        print(json.dumps(proximos(int(sys.argv[2]) if len(sys.argv) > 2 else 10), ensure_ascii=False, indent=1))
    elif comando == "gravar":
        print(json.dumps(gravar(json.load(open(sys.argv[2], encoding="utf-8")), simular="--simular" in sys.argv), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(situacao(), ensure_ascii=False, indent=1))
