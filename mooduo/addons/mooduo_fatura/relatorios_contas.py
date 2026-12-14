"""Relatórios gerenciais de títulos; não alteram partidas nem efetuam baixas."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from ...orm import Filter
from .servico import lado_da_partida

ZERO = Decimal("0")
FAIXAS = ("A vencer / vence hoje", "1–30 dias", "31–60 dias", "61–90 dias", "Mais de 90 dias")


def faixa(vencimento: date, corte: date) -> str:
    dias = (corte - vencimento).days
    return FAIXAS[sum(dias > limite for limite in (0, 30, 60, 90))]


def _visiveis(env, modelo, ids):
    if not ids:
        return set()
    return {str(r.id) for r in env[modelo].search(Filter.in_("id", list(set(ids))))}


def carregar(env, corte: date, *, parcelas=None) -> tuple[list, list]:
    """Reconstitui as parcelas e seus eventos até a data, sem usar o saldo atual como saldo histórico."""
    registros = env.conn.execute("""
        SELECT p.id, m.id, p.numero, p.vencimento, p.valor, p.pago, m.data, m.tipo,
               m.nome, m.estornado, p.situacao, m.vendedor_id, m.comprador_id,
               pa.id, pa.nome, ps.nome, pc.nome,
               l.id, l.debito, l.credito, l.conta_id, doc.debito, doc.credito, doc.conta_id,
               rev.data, ARRAY(SELECT e.etiqueta_id FROM fin_movimento_etiqueta e
                               WHERE e.movimento_id=m.id)
          FROM fin_parcela p
          JOIN fin_movimento m ON m.id=p.movimento_id AND m.company_id=p.company_id
          LEFT JOIN core_parceiro pa ON pa.id=COALESCE(p.parceiro_id,m.parceiro_id)
          LEFT JOIN core_parceiro ps ON ps.id=m.vendedor_id
          LEFT JOIN core_parceiro pc ON pc.id=m.comprador_id
          LEFT JOIN LATERAL (
            SELECT l.id, l.debito, l.credito, l.conta_id FROM fin_movimento_linha l
             WHERE l.company_id=m.company_id AND l.movimento_id=m.id AND l.parcela_id=p.id
               AND l.tipo_linha='contrapartida' ORDER BY l.sequencia,l.id LIMIT 1
          ) l ON true
          LEFT JOIN LATERAL (
            SELECT SUM(l.debito) AS debito, SUM(l.credito) AS credito,
                   CASE WHEN COUNT(DISTINCT l.conta_id)=1 THEN MIN(l.conta_id::text)::uuid END AS conta_id
              FROM fin_movimento_linha l WHERE l.company_id=m.company_id
               AND l.movimento_id=m.id AND l.tipo_linha='contrapartida'
          ) doc ON true
          LEFT JOIN LATERAL (
            SELECT MIN(r.data) AS data FROM fin_movimento r WHERE r.company_id=m.company_id
             AND r.estorno_de=m.id AND r.estado='lancado'
          ) rev ON true
         WHERE p.company_id=%s AND m.estado='lancado' AND m.estorno_de IS NULL AND m.data<=%s
           AND (%s OR p.id=ANY(%s::uuid[]))
         ORDER BY p.vencimento,m.nome,p.numero,p.id
    """, (env.company_id, corte, parcelas is None, list(parcelas or ()))).fetchall()
    parceiros_ok = (_visiveis(env, "core.parceiro", [r[i] for r in registros for i in (11, 12, 13) if r[i]])
                    if env.acesso.pode("core.parceiro", "read") else set())
    parcelas_ok = _visiveis(env, "fin.parcela", [r[0] for r in registros])
    docs_ok = _visiveis(env, "fin.movimento", [r[1] for r in registros])
    linhas_ok = _visiveis(env, "fin.movimento_linha", [r[17] for r in registros if r[17]])
    selecionadas = [r for r in registros if str(r[0]) in parcelas_ok and str(r[1]) in docs_ok
                    and (not r[17] or str(r[17]) in linhas_ok)]
    if not selecionadas:
        return [], []
    eventos = env.conn.execute("""
        SELECT b.id,b.parcela_id,m.id,m.data,m.nome,b.valor,b.estornada,m.estornado,rev.id,rev.data,
               cx.liquido,m.origem
          FROM fin_parcela_baixa b
          JOIN fin_movimento m ON m.id=b.pagamento_id AND m.company_id=b.company_id
          LEFT JOIN LATERAL (
            SELECT r.id,r.data FROM fin_movimento r WHERE r.company_id=m.company_id
             AND r.estorno_de=m.id AND r.estado='lancado' ORDER BY r.data,r.id LIMIT 1
          ) rev ON true
          LEFT JOIN LATERAL (
            SELECT SUM(l.debito-l.credito) AS liquido
              FROM fin_movimento_linha l JOIN fin_conta c ON c.id=l.conta_id AND (c.tipo='asset_cash' OR c.codigo LIKE '1.1.01%%')
             WHERE l.movimento_id=m.id AND l.company_id=m.company_id
          ) cx ON true
         WHERE b.company_id=%s AND b.parcela_id=ANY(%s) AND m.estado='lancado'
    """, (env.company_id, [r[0] for r in selecionadas])).fetchall()
    baixas_ok = _visiveis(env, "fin.parcela_baixa", [e[0] for e in eventos])
    pagamentos_ok = _visiveis(env, "fin.movimento", [i for e in eventos for i in (e[2], e[8]) if i])
    ativos = defaultdict(lambda: ZERO)
    na_data = defaultdict(lambda: ZERO)
    incertezas = defaultdict(bool)
    por_parcela = {}
    lista = []
    for e in eventos:
        bid,pid,pag,data,nome,valor,est_b,est_m,rev,rev_data,caixa,_origem = e
        if str(bid) not in baixas_ok or str(pag) not in pagamentos_ok or (rev and str(rev) not in pagamentos_ok):
            incertezas[pid] = True
            continue
        if not est_b and not est_m and not rev:
            ativos[pid] += valor
        if (est_b or est_m) and not rev_data:
            incertezas[pid] = True
            continue
        if not data:
            incertezas[pid] = True
            continue
        if data <= corte:
            if not rev_data or rev_data > corte:
                na_data[pid] += valor
            lista.append({"parcela_id": pid, "data": data, "id": pag, "documento": nome,
                          "valor": valor, "tipo": "Baixa", "estornado": bool(rev_data and rev_data <= corte), "caixa": abs(caixa or ZERO), "tem_caixa": bool(caixa)})
        if rev_data and rev_data <= corte:
            lista.append({"parcela_id": pid, "data": rev_data, "id": rev, "documento": nome,
                          "valor": -valor, "tipo": "Estorno", "estornado": True,
                          "caixa": abs(caixa or ZERO), "tem_caixa": bool(caixa)})
    for r in selecionadas:
        (pid, mid, numero, venc, valor, pago, data, tipo, nome, estornado, situacao,
         vendedor, comprador, parceiro, nome_par, nome_v, nome_c, lid, ld, lc, conta_l, dd, dc, conta_d,
         rev, etiquetas) = r
        if str(parceiro) not in parceiros_ok:
            parceiro = nome_par = None
        if str(vendedor) not in parceiros_ok:
            vendedor = nome_v = None
        if str(comprador) not in parceiros_ok:
            comprador = nome_c = None
        lado = lado_da_partida(ld or ZERO, lc or ZERO, tipo) if (ld or lc) else (
            lado_da_partida(dd or ZERO, dc or ZERO, tipo))
        incerto = incertezas[pid] or pago != ativos[pid] or (estornado and not rev) or (
            situacao == "cancelada" and not rev) or na_data[pid] > valor
        encerrado = bool(rev and rev <= corte)
        saldo = ZERO if encerrado else max(ZERO, valor - na_data[pid])
        por_parcela[pid] = {"id": pid, "lado": lado, "movimento": mid, "linha": lid, "numero": numero,
                           "documento": nome or "Documento", "parceiro": parceiro, "nome": nome_par or "Sem parceiro",
                           "resp_id": vendedor if lado == "receber" else comprador,
                           "responsavel": nome_v if lado == "receber" else nome_c,
                           "etiquetas": etiquetas, "data": data, "vencimento": venc, "faixa": faixa(venc, corte),
                           "valor": valor, "saldo": saldo, "conta": conta_l or conta_d,
                           "incerto": bool(incerto), "endereco": (f"/financeiro/lancamentos/{lid}" if lid
                                                                else f"/financeiro/movimentos/{mid}")}
    for evt in lista:
        evt["titulo"] = por_parcela[evt["parcela_id"]]
        evt["endereco"] = f"/financeiro/movimentos/{evt['id']}"
    return list(por_parcela.values()), lista


def razao_contas(env, corte: date, tipo="liability_payable") -> list:
    """Saldo do Razão de contas classificadas a pagar; débitos e créditos até a data."""
    linhas = env.conn.execute("""
        SELECT l.id, m.id, c.id, c.codigo, c.nome, l.debito, l.credito
          FROM fin_movimento_linha l
          JOIN fin_movimento m ON m.id=l.movimento_id AND m.company_id=l.company_id
          JOIN fin_conta c ON c.id=l.conta_id AND (c.tipo=%s OR (%s='asset_cash' AND c.codigo LIKE '1.1.01%%'))
         WHERE l.company_id=%s AND m.estado='lancado' AND COALESCE(l.data,m.data)<=%s
    """, (tipo, tipo, env.company_id, corte)).fetchall()
    vis_l = _visiveis(env,"fin.movimento_linha",[r[0] for r in linhas])
    vis_m = _visiveis(env,"fin.movimento",[r[1] for r in linhas])
    vis_c = _visiveis(env,"fin.conta",[r[2] for r in linhas])
    out = {}
    for lid, mid, cid, codigo, nome, debito, credito in linhas:
        if str(lid) not in vis_l or str(mid) not in vis_m or str(cid) not in vis_c:
            continue
        item = out.setdefault(cid, {"id":cid, "nome":f"{codigo} · {nome}", "razao":ZERO})
        item["razao"] += credito - debito if tipo == "liability_payable" else debito - credito
    return list(out.values())

