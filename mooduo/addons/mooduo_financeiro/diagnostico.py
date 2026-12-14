"""Diagnóstico contábil, só leitura (plano contábil, Etapa 1).

``python -m mooduo contabil diagnostico --empresa <id>`` monta um JSON com o que as próximas etapas
vão corrigir ou precisam saber antes: contas fora do tipo ou da máscara, lançamentos que misturam
compensação com outra conta, saldos que pedem decisão do contador, datas divergentes, candidatos a
lançamento extemporâneo, regras e papéis, nomes repetidos entre nós e o balancete "antes".

Nada aqui grava no banco. A consulta abre só a empresa pedida (``company_ids=[cid]``) e filtra a
empresa de forma explícita, além do RLS.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal
from pathlib import Path

from .tabelas import grupo_interno

# Máscara do plano de hoje (inclui as contas de parceiro com 4 dígitos) e a do C31, que só vale depois
# da migração para o Plano Referencial. Até o corte a do C31 é só aviso (plano, seção 5.3 e risco 15).
MASCARA_ATUAL = re.compile(r"^\d\.\d\.\d{2}\.\d{3}\.\d{3,}$")
MASCARA_C31 = (re.compile(r"^[1-3](\.\d{2}){4,5}\.(\d{3}|\d{5})$"), re.compile(r"^9(\.\d{2}){3}\.\d{3}$"))

# Contas cujo tipo as Etapas 2 a 4 corrigem (tipo esperado depois de cada etapa).
TIPO_ALVO = {
    "1.5.01.001.001": ("off_balance", "Etapa 2 (E1)"),
    "2.6.01.001.001": ("off_balance", "Etapa 2 (E1)"),
    **{f"1.1.02.004.00{n}": ("asset_current", "Etapa 3 (E2)") for n in range(2, 8)},
    "2.1.01.002.001": ("liability_current", "Etapa 3 (E2)"),
    **{f"1.2.1.004.00{n}": ("asset_fixed", "Etapa 4 (E3)") for n in range(1, 8)},
}

PREFIXOS_SALDO = ("1.5.", "2.6.", "2.7.", "1.2.01.002.")
ADIANTAMENTO_CLIENTE = "2.1.01.002.001"
IMPOSTOS_AUTO = ("auto:impostos_venda:", "auto:st_ipi_venda:", "auto:das_venda:")
LIMITE = 200          # itens por lista; o total vem sempre inteiro


def casa_mascara_c31(codigo: str) -> bool:
    return any(m.match(codigo or "") for m in MASCARA_C31)


def _f(v) -> str:
    return str(Decimal(v or 0).quantize(Decimal("0.01")))


def _natureza_padrao(tipo: str | None) -> str:
    return "D" if grupo_interno(tipo) in {"ativo", "despesa"} else "C"


def _eh_compensacao(codigo: str, tipo: str | None) -> bool:
    return grupo_interno(tipo) == "fora" or (codigo or "").startswith(("1.5.", "2.6."))


def _lista(rows: list) -> dict:
    return {"total": len(rows), "itens": rows[:LIMITE]}


def _contas(env, cid) -> list[dict]:
    rows = env.conn.execute(
        """SELECT id, company_id, codigo, nome, tipo, grupo_interno, conciliavel
             FROM fin_conta
            WHERE deleted_at IS NULL AND (company_id IS NULL OR company_id = %s)
            ORDER BY codigo""", (cid,)).fetchall()
    return [{"id": r[0], "company_id": r[1], "codigo": r[2] or "", "nome": r[3] or "", "tipo": r[4],
             "grupo_interno": r[5], "conciliavel": r[6]} for r in rows]


def _padrao_por_codigo() -> dict:
    from . import plano_padrao, regras_contabeis

    out = {c: t for c, _n, t, _k in plano_padrao.CONTAS}
    for c in regras_contabeis.CONTAS_NOVAS:
        out.setdefault(c.codigo, c.tipo)
    return out


def item1_contas(contas: list[dict]) -> dict:
    padrao = _padrao_por_codigo()
    divergentes, a_corrigir, fora_mascara, aviso_c31 = [], [], [], 0
    for c in contas:
        cod = c["codigo"]
        esperado = padrao.get(cod)
        base = {"codigo": cod, "nome": c["nome"], "tipo": c["tipo"],
                "compartilhada": c["company_id"] is None}
        if esperado and esperado != c["tipo"]:
            divergentes.append({**base, "tipo_padrao": esperado})
        if cod in TIPO_ALVO and TIPO_ALVO[cod][0] != c["tipo"]:
            a_corrigir.append({**base, "tipo_alvo": TIPO_ALVO[cod][0], "etapa": TIPO_ALVO[cod][1]})
        if not MASCARA_ATUAL.match(cod):
            fora_mascara.append(base)
        if not casa_mascara_c31(cod):
            aviso_c31 += 1
    return {
        "tipo_diferente_do_padrao": _lista(divergentes),
        "tipo_a_corrigir_nas_etapas_2_a_4": _lista(a_corrigir),
        "fora_da_mascara_atual": _lista(fora_mascara),
        "fora_da_mascara_c31_aviso": {"total": aviso_c31, "nota": "Só aviso até a migração do referencial (C31)."},
    }


def item2_mistos(env, cid, contas: list[dict]) -> dict:
    comp = [c["id"] for c in contas if _eh_compensacao(c["codigo"], c["tipo"])]
    if not comp:
        return _lista([])
    rows = env.conn.execute(
        """SELECT m.id, m.nome, m.data,
                  array_agg(DISTINCT c.codigo ORDER BY c.codigo)
             FROM fin_movimento m
             JOIN fin_movimento_linha l ON l.movimento_id = m.id
             JOIN fin_conta c ON c.id = l.conta_id
            WHERE m.company_id = %s AND m.estado = 'lancado'
              AND EXISTS (SELECT 1 FROM fin_movimento_linha x WHERE x.movimento_id = m.id AND x.conta_id = ANY(%s))
              AND EXISTS (SELECT 1 FROM fin_movimento_linha x WHERE x.movimento_id = m.id
                            AND x.conta_id IS NOT NULL AND NOT (x.conta_id = ANY(%s))
                            AND (x.debito <> 0 OR x.credito <> 0))
            GROUP BY m.id, m.nome, m.data ORDER BY m.data, m.nome""", (cid, comp, comp)).fetchall()
    return _lista([{"movimento_id": str(r[0]), "nome": r[1], "data": str(r[2]), "contas": list(r[3])} for r in rows])


def _saldos_conta(env, cid) -> dict:
    rows = env.conn.execute(
        """SELECT l.conta_id, COALESCE(SUM(l.debito), 0), COALESCE(SUM(l.credito), 0),
                  MAX(COALESCE(l.data, m.data))
             FROM fin_movimento_linha l JOIN fin_movimento m ON m.id = l.movimento_id
            WHERE m.company_id = %s AND m.estado = 'lancado' AND l.conta_id IS NOT NULL
            GROUP BY l.conta_id""", (cid,)).fetchall()
    return {r[0]: (Decimal(r[1]), Decimal(r[2]), r[3]) for r in rows}


def item3_saldos(contas: list[dict], saldos: dict) -> dict:
    por_prefixo, contrarios, adiantamento = [], [], None
    for c in contas:
        if c["id"] not in saldos:
            continue
        d, k, ultima = saldos[c["id"]]
        saldo = d - k
        lado = "D" if saldo > 0 else ("C" if saldo < 0 else "-")
        linha = {"codigo": c["codigo"], "nome": c["nome"], "debito": _f(d), "credito": _f(k),
                 "saldo": _f(abs(saldo)), "lado": lado, "ultimo_lancamento": str(ultima) if ultima else None}
        if c["codigo"].startswith(PREFIXOS_SALDO) and saldo != 0:
            por_prefixo.append(linha)
        if c["codigo"] == ADIANTAMENTO_CLIENTE:
            adiantamento = {**linha, "alerta": saldo > 0,
                            "nota": "Saldo devedor é indício de uso errado; a Etapa 3 não move a conta sem o Contador."}
        if saldo != 0 and lado != _natureza_padrao(c["tipo"]):
            contrarios.append({**linha, "natureza_padrao": _natureza_padrao(c["tipo"])})
    return {"compensacao_pl_estoque_provisorio": _lista(por_prefixo),
            "adiantamento_de_clientes": adiantamento,
            "contrario_a_natureza": _lista(contrarios)}


def item4_datas(env, cid) -> dict:
    rows = env.conn.execute(
        """SELECT m.id, m.nome, m.data, l.data, l.debito, l.credito
             FROM fin_movimento_linha l JOIN fin_movimento m ON m.id = l.movimento_id
            WHERE m.company_id = %s AND m.estado = 'lancado' AND l.data IS NOT NULL AND m.data IS NOT NULL
              AND l.data <> m.data
            ORDER BY m.data, m.nome""", (cid,)).fetchall()
    mesmo, cruza = {}, {}
    for mid, nome, md, ld, deb, cred in rows:
        alvo = mesmo if (md.year, md.month) == (ld.year, ld.month) else cruza
        mv = alvo.setdefault(mid, {"movimento_id": str(mid), "nome": nome, "data": str(md), "linhas": 0,
                                   "datas_linha": set()})
        mv["linhas"] += 1
        mv["datas_linha"].add(str(ld))
    for alvo in (mesmo, cruza):
        for mv in alvo.values():
            mv["datas_linha"] = sorted(mv["datas_linha"])
    return {"mesmo_mes": _lista(list(mesmo.values())), "cruza_o_mes": _lista(list(cruza.values()))}


def item5_impostos(env, cid) -> dict:
    rows = env.conn.execute(
        """SELECT m.id, m.nome, m.ref, m.data, e.data_documento
             FROM fin_movimento m
             JOIN fiscal_emitido e ON e.company_id = m.company_id AND e.chave = split_part(m.ref, ':', 3)
            WHERE m.company_id = %s AND m.estado = 'lancado'
              AND (m.ref LIKE %s OR m.ref LIKE %s OR m.ref LIKE %s)
              AND e.data_documento IS NOT NULL AND m.data <> e.data_documento
            ORDER BY m.data""", (cid, *(p + "%" for p in IMPOSTOS_AUTO))).fetchall()
    return _lista([{"movimento_id": str(r[0]), "nome": r[1], "ref": r[2], "data": str(r[3]),
                    "data_documento": str(r[4])} for r in rows])


def item6_extemporaneos(env, cid, exercicio_inicio: str | None = None) -> dict:
    """Lançado depois do fim do exercício a que a data pertence. O exercício é o mesmo do balancete
    (``relatorios.exercicio_inicio``, herdado da matriz mais próxima; padrão 01-01)."""
    if exercicio_inicio is None:
        from .relatorios import exercicio_inicio as _exercicio

        exercicio_inicio = _exercicio(env if env.company_id == cid else env.with_company(cid))
    mes, dia = (int(x) for x in exercicio_inicio.split("-"))
    rows = env.conn.execute(
        """SELECT m.id, m.nome, m.data, m.local_created_at
             FROM fin_movimento m
            WHERE m.company_id = %s AND m.estado = 'lancado' AND m.data IS NOT NULL""", (cid,)).fetchall()
    out = []
    for mid, nome, data, criado in rows:
        inicio = dt.date(data.year, mes, dia)
        if inicio > data:
            inicio = dt.date(data.year - 1, mes, dia)
        fim = dt.date(inicio.year + 1, mes, dia) - dt.timedelta(days=1)
        if criado and criado.date() > fim:
            out.append({"movimento_id": str(mid), "nome": nome, "data": str(data),
                        "criado_em": criado.isoformat(timespec="seconds"), "fim_do_exercicio": str(fim)})
    return _lista(sorted(out, key=lambda x: x["data"]))


def item7_regras(env, cid, contas: list[dict]) -> dict:
    from . import regras_contabeis as R

    por_id = {c["id"]: c["codigo"] for c in contas}
    padrao = {(r.codigo, r.regime): (r.debito, r.credito) for r in R.REGRAS}
    rows = env.conn.execute(
        """SELECT codigo, regime, conta_debito_id, conta_credito_id FROM fin_regra_contabil
            WHERE company_id = %s AND deleted_at IS NULL AND ativo ORDER BY ordem, codigo""", (cid,)).fetchall()
    no_padrao, ajustadas, resolvido = [], [], {}
    for codigo, regime, deb, cred in rows:
        d, c = por_id.get(deb), por_id.get(cred)
        resolvido[(codigo, regime)] = (d, c)
        item = {"regra": codigo, "regime": regime, "debito": d, "credito": c}
        (no_padrao if padrao.get((codigo, regime)) == (d, c) else ajustadas).append(item)
    papeis: dict = {}
    for papel, (regra, lado) in R.PAPEL_REGRA.items():
        par = resolvido.get((regra, "todos")) or next((v for k, v in resolvido.items() if k[0] == regra), None)
        if not par:
            continue
        conta = par[0] if lado == "debito" else par[1]
        if conta:
            papeis.setdefault(conta, []).append(papel)
    return {"regras_na_conta_padrao": _lista(no_padrao), "regras_ajustadas": _lista(ajustadas),
            "papeis_na_mesma_conta": [{"conta": k, "papeis": sorted(v)} for k, v in sorted(papeis.items())
                                      if len(v) > 1]}


def item8_disponibilidades(contas: list[dict]) -> dict:
    return _lista([{"codigo": c["codigo"], "nome": c["nome"], "tipo": c["tipo"]} for c in contas
                   if c["codigo"].startswith("1.1.01.") and c["tipo"] != "asset_cash"])


def item10_balancete(env, cid, hoje: dt.date) -> dict:
    rows = env.conn.execute(
        """SELECT c.codigo, to_char(COALESCE(l.data, m.data), 'YYYY-MM'),
                  COALESCE(SUM(l.debito), 0), COALESCE(SUM(l.credito), 0)
             FROM fin_movimento_linha l
             JOIN fin_movimento m ON m.id = l.movimento_id
             JOIN fin_conta c ON c.id = l.conta_id
            WHERE m.company_id = %s AND m.estado = 'lancado'
              AND COALESCE(l.data, m.data) BETWEEN %s AND %s
            GROUP BY 1, 2 ORDER BY 2, 1""",
        (cid, dt.date(hoje.year - 1, 1, 1), dt.date(hoje.year, 12, 31))).fetchall()
    meses: dict = {}
    for codigo, mes, d, k in rows:
        meses.setdefault(mes, []).append({"codigo": codigo, "debito": _f(d), "credito": _f(k)})
    totais = {m: {"debito": _f(sum(Decimal(x["debito"]) for x in v)),
                  "credito": _f(sum(Decimal(x["credito"]) for x in v))} for m, v in meses.items()}
    return {"exercicios": [hoje.year - 1, hoje.year], "por_mes": meses, "totais_por_mes": totais}


def item_nomes_repetidos(env, cid) -> dict:
    """Mesmo número de documento em lançamentos de nós diferentes da mesma empresa (risco 20)."""
    rows = env.conn.execute(
        """SELECT nome, count(*), count(DISTINCT origin_node_id)
             FROM fin_movimento
            WHERE company_id = %s AND nome IS NOT NULL
            GROUP BY nome HAVING count(DISTINCT origin_node_id) > 1 ORDER BY nome""", (cid,)).fetchall()
    return _lista([{"nome": r[0], "lancamentos": r[1], "nos": r[2]} for r in rows])


def item_raiz(env, cid) -> dict:
    row = env.conn.execute("SELECT cnpj_raiz, parent_id FROM core_company WHERE id = %s", (cid,)).fetchone()
    if not row or not row[0]:
        return {"cnpj_raiz": None, "nota": "Empresa sem CNPJ: fechamento, número e Diário por raiz vão recusar."}
    return {"cnpj_raiz": row[0], "matriz": row[1] is None}


def _tem_data_cancelamento(env) -> bool:
    return bool(env.conn.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'fiscal_emitido' "
        "AND column_name = 'data_cancelamento_origem'").fetchone())


def item_cancelamento_estimado(env, cid) -> dict:
    """Etapa 6a: notas canceladas cuja data veio do momento local do evento (origem ``estimada``), e não do instante
    oficial do autorizador. A data contábil do estorno fica a conferir pelo Contador (ITG 2000: o lançamento se apoia
    em documento; parecer 6.5, observação 1)."""
    if not _tem_data_cancelamento(env):
        return {"nota": "Sem a migração 0008 do Fiscal."}
    from mooduo import clock

    rows = env.conn.execute(
        """SELECT id, documento, chave, ambiente, data_documento, data_cancelamento
             FROM fiscal_emitido
            WHERE company_id = %s AND situacao = 'cancelada'
              AND (data_cancelamento_origem = 'estimada' OR data_cancelamento_origem IS NULL)
            ORDER BY data_cancelamento NULLS FIRST, chave""", (cid,)).fetchall()
    return {**_lista([{"emitido_id": str(r[0]), "documento": r[1], "chave": r[2], "ambiente": r[3],
                       "data_documento": str(r[4]) if r[4] else None,
                       "data_cancelamento": r[5].isoformat() if r[5] else None,
                       "data_local": clock.local(r[5], env).date().isoformat() if r[5] else None,
                       "origem": "estimada" if r[5] else "nula",
                       "situacao_da_data": "a conferir pelo Contador" if r[5]
                       else "origem nula (sem data): a conferir pelo Contador"} for r in rows]),
            "nota": "Data estimada pelo momento local do evento, ou origem nula (legado sem data): a conferir pelo "
                    "Contador antes do estorno. O imposto dessas notas não é estornado sozinho."}


def _venda_pdv_tem_fatura(env) -> bool:
    return bool(env.conn.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'pos_venda' AND column_name = 'movimento_id'"
    ).fetchone())


def item_lancamento_de_cancelada_local(env, cid) -> dict:
    """Etapa 6a: nota baixada localmente (origem ``local``) nunca teve efeito fiscal e não pode ter lançamento de
    imposto (``auto:impostos_venda|st_ipi_venda|das_venda:<chave>``). Lista os que existirem, e à parte o lançamento
    da origem da nota (fatura) ainda confirmado, para o Contador ver se a venda subsiste sem a nota."""
    if not _tem_data_cancelamento(env):
        return {"nota": "Sem a migração 0008 do Fiscal."}
    impostos = env.conn.execute(
        """SELECT m.id, m.nome, m.ref, m.data, e.documento, e.chave
             FROM fiscal_emitido e
             JOIN fin_movimento m ON m.company_id = e.company_id AND split_part(m.ref, ':', 3) = e.chave
            WHERE e.company_id = %s AND e.data_cancelamento_origem = 'local' AND m.estado = 'lancado'
              AND NOT COALESCE(m.estornado, false)
              AND (m.ref LIKE %s OR m.ref LIKE %s OR m.ref LIKE %s)
            ORDER BY m.data, m.nome""", (cid, *(p + "%" for p in IMPOSTOS_AUTO))).fetchall()
    origem = env.conn.execute(
        """SELECT m.id, m.nome, m.data, e.documento, e.chave
             FROM fiscal_emitido e
             JOIN fin_movimento m ON m.company_id = e.company_id AND m.id::text = e.origem_id::text
            WHERE e.company_id = %s AND e.data_cancelamento_origem = 'local' AND e.origem_modelo = 'fin.movimento'
              AND m.estado = 'lancado' AND NOT COALESCE(m.estornado, false) AND m.estorno_de IS NULL
            ORDER BY m.data, m.nome""", (cid,)).fetchall()
    if _venda_pdv_tem_fatura(env):
        # NFC-e do PDV (a contingência baixada é o caso típico): a origem é a venda, e a fatura é pos_venda.movimento_id.
        # Traz também o estado da venda e o recebimento próprio do PDV (auto:pdv_recebimento:<venda>), que é um
        # movimento separado da fatura (parecer do Contador 7.2, ajuste 1). O CMV está dentro da fatura.
        origem += env.conn.execute(
            """SELECT m.id, m.nome, m.data, e.documento, e.chave, v.estado, r.id, r.nome
                 FROM fiscal_emitido e
                 JOIN pos_venda v ON v.company_id = e.company_id AND v.id::text = e.origem_id::text
                 JOIN fin_movimento m ON m.company_id = e.company_id AND m.id = v.movimento_id
                 LEFT JOIN fin_movimento r ON r.company_id = e.company_id AND r.estado = 'lancado'
                                          AND NOT COALESCE(r.estornado, false) AND r.estorno_de IS NULL
                                          AND r.ref = 'auto:pdv_recebimento:' || v.id::text
                WHERE e.company_id = %s AND e.data_cancelamento_origem = 'local' AND e.origem_modelo = 'pos.venda'
                  AND m.estado = 'lancado' AND NOT COALESCE(m.estornado, false) AND m.estorno_de IS NULL
                ORDER BY m.data, m.nome""", (cid,)).fetchall()
    return {**_lista([{"movimento_id": str(r[0]), "nome": r[1], "ref": r[2], "data": str(r[3]), "documento": r[4],
                       "chave": r[5]} for r in impostos]),
            "origem_confirmada": _lista([{"movimento_id": str(r[0]), "nome": r[1], "data": str(r[2]),
                                          "documento": r[3], "chave": r[4],
                                          **({"venda_estado": r[5],
                                              "recebimento_pdv": ({"movimento_id": str(r[6]), "nome": r[7]}
                                                                  if r[6] else None)} if len(r) > 5 else {})}
                                         for r in origem]),
            "nota": "Esperado zero: o lançamento automático de imposto só nasce na autorização em produção."}


def diagnosticar(env, cid, hoje: dt.date | None = None) -> dict:
    hoje = hoje or dt.date.today()
    contas = _contas(env, cid)
    saldos = _saldos_conta(env, cid)
    return {
        "empresa_id": str(cid),
        "gerado_em": dt.datetime.now().isoformat(timespec="seconds"),
        "valores": "Saldos acumulados de todos os lançamentos confirmados da empresa.",
        "1_contas": item1_contas(contas),
        "2_lancamentos_mistos_compensacao": item2_mistos(env, cid, contas),
        "3_saldos": item3_saldos(contas, saldos),
        "4_data_linha_diferente_do_cabecalho": item4_datas(env, cid),
        "5_impostos_automaticos_fora_da_data_da_nota": item5_impostos(env, cid),
        "6_candidatos_extemporaneo": item6_extemporaneos(env, cid),
        "7_regras_e_papeis": item7_regras(env, cid, contas),
        "8_disponibilidades_sem_tipo_caixa": item8_disponibilidades(contas),
        "9_cod_nat_ecd": {"nota": "Só depois da Etapa 7a (colunas de natureza)."},
        "10_balancete_antes": item10_balancete(env, cid, hoje),
        "nomes_repetidos_entre_nos": item_nomes_repetidos(env, cid),
        "raiz": item_raiz(env, cid),
        "11_cancelamento_data_estimada": item_cancelamento_estimado(env, cid),
        "12_lancamento_de_nota_cancelada_localmente": item_lancamento_de_cancelada_local(env, cid),
    }


def gravar(doc: dict, pasta: str | Path = "var/contabil", acao: str = "diagnostico") -> Path:
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"{acao}-{doc['empresa_id']}-{dt.date.today():%Y%m%d}.json"
    caminho.write_text(json.dumps(doc, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return caminho
