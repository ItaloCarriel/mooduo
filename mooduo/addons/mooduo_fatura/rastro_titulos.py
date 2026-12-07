"""Correção dos títulos antigos (plano A Pagar/A Receber, etapas 1 e 2), uma empresa por vez, pelo ORM.

``python -m mooduo contabil titulos --empresa <id>`` só simula; com ``--aplicar --por <quem>`` grava. Três ajustes:

1. **Devolução sem rastro**: a devolução antiga abatia ``fin.parcela.pago`` da fatura original sem gravar
   ``fin.parcela_baixa``. Grava a baixa (pagamento = a devolução) na parcela da própria devolução e nas parcelas da
   original, no pago que não tem baixa, do vencimento mais antigo ao mais novo (a mesma ordem do abatimento).
   O ``pago`` não muda: só ganha o rastro.
2. **Crediário do PDV**: a venda com parte paga no caixa e o resto no crediário tinha o ``valor`` da primeira parcela
   reduzido. Devolve o valor original, soma o recebido ao ``pago`` (o saldo não muda) e grava a baixa do recebimento.
   Só quando a soma das parcelas mais o recebido é exatamente o total da fatura (prova da redução).
3. **Duplicata da Entrada**: liga ``entrada.parcela`` ao ``fin.parcela`` da fatura de fornecedor
   (``importacao.vincular_parcelas_financeiro``).

Cada mudança vai para ``fin_mig_0034_bkp``. ``contabil titulos-reverter`` restaura os valores antigos e marca as baixas
criadas como estornadas (nada é apagado)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from mooduo.orm import Filter

from . import servico as F

ZERO = Decimal("0")
CENT = Decimal("0.01")
REF_PDV = "auto:pdv_recebimento:"


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def _bkp(env, aplicar, tabela, rid, coluna, antigo, novo, motivo) -> None:
    if aplicar:
        env.conn.execute(
            "INSERT INTO fin_mig_0034_bkp (company_id, tabela, id, coluna, valor_antigo, valor_novo, motivo) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (env.company_id, tabela, rid, coluna, None if antigo is None else str(antigo),
             None if novo is None else str(novo), motivo))


def _baixado(env, parcela_id) -> Decimal:
    return sum((_d(b.valor) for b in env["fin.parcela_baixa"].search(Filter.and_(
        Filter.eq("parcela_id", parcela_id), Filter.eq("estornada", False)), limit=1000)), ZERO)


def _criar_baixa(env, aplicar, parcela, pagamento_id, linha, valor, motivo) -> None:
    if not aplicar:
        return
    b = env["fin.parcela_baixa"].create({"parcela_id": parcela.id, "pagamento_id": pagamento_id,
                                         "linha_id": linha.id if linha else None, "valor": valor})
    _bkp(env, aplicar, "fin_parcela_baixa", b.id, "criada", None, valor, motivo)


def _linha_da_parcela(env, mov, parcela):
    contras = [ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida"]
    return next((ln for ln in contras if ln.parcela_id == parcela.id), contras[0] if contras else None)


def _devolucoes(env, aplicar, motivo) -> dict:
    feitas, parciais, baixas = [], [], 0
    devs = [m for m in env["fin.movimento"].search(Filter.not_null("devolucao_de_id"), order="data, nome", limit=100000)
            if m.estado == "lancado" and not m.estornado and not m.estorno_de]
    for dev in devs:
        proprias = [p for p in env["fin.parcela"].search(Filter.eq("movimento_id", dev.id), limit=500)
                    if p.situacao == "paga" and _d(p.pago) > 0]
        falta_dev = [(p, _d(p.pago) - _baixado(env, p.id)) for p in proprias]
        falta_dev = [(p, v) for p, v in falta_dev if v > 0]
        abatido = sum((v for _p, v in falta_dev), ZERO)
        if abatido <= 0:
            continue
        original = env["fin.movimento"].browse([dev.devolucao_de_id])
        ps = sorted((p for p in env["fin.parcela"].search(Filter.eq("movimento_id", original.id), limit=500)
                     if p.situacao != "cancelada" and _d(p.pago) > 0),
                    key=lambda p: (str(p.vencimento), p.numero or 0))
        sobra = abatido
        for p in ps:
            if sobra <= 0:
                break
            sem_rastro = _d(p.pago) - _baixado(env, p.id)
            uso = min(sem_rastro, sobra)
            if uso <= 0:
                continue
            _criar_baixa(env, aplicar, p, dev.id, _linha_da_parcela(env, original, p), uso, motivo)
            baixas += 1
            sobra -= uso
        for p, v in falta_dev:
            _criar_baixa(env, aplicar, p, dev.id, _linha_da_parcela(env, dev, p), v, motivo)
            baixas += 1
        item = {"devolucao": dev.nome, "devolucao_id": str(dev.id), "original": original.nome, "abatido": str(abatido)}
        if sobra > 0:
            parciais.append({**item, "sem_parcela_para_rastrear": str(sobra)})
        else:
            feitas.append(item)
    return {"devolucoes": feitas, "devolucoes_parciais": parciais, "baixas_de_devolucao": baixas}


def _crediario_pdv(env, aplicar, motivo) -> dict:
    feitas, ignoradas = [], []
    if "pos.venda" not in env:
        return {"crediario_pdv": feitas, "crediario_pdv_ignoradas": ignoradas}
    movs = [m for m in env["fin.movimento"].search(Filter.ilike("ref", REF_PDV + "%"), limit=100000)
            if (m.ref or "").startswith(REF_PDV) and m.estado == "lancado" and not m.estornado]
    for mov in movs:
        if env["fin.parcela_baixa"].search_count(Filter.and_(Filter.eq("pagamento_id", mov.id),
                                                             Filter.eq("estornada", False))):
            continue
        try:
            venda = env["pos.venda"].browse([uuid.UUID(mov.ref[len(REF_PDV):])])
        except ValueError:
            continue
        fatura = env["fin.movimento"].browse([venda.movimento_id]) if venda and venda.movimento_id else None
        if not fatura or fatura.estado != "lancado" or fatura.estornado:
            continue
        total = sum((_d(ln.debito) for ln in F._linhas(env, mov)), ZERO)
        parcelas = sorted((p for p in env["fin.parcela"].search(Filter.eq("movimento_id", fatura.id), limit=1000)
                           if p.situacao != "cancelada"), key=lambda p: (p.numero or 0, str(p.vencimento), str(p.id)))
        soma = sum((_d(p.valor) for p in parcelas), ZERO)
        item = {"venda": venda.numero, "fatura": fatura.nome, "recebido_no_caixa": str(total)}
        if total <= 0 or not parcelas or abs(soma + total - _d(fatura.valor_total)) >= CENT:
            ignoradas.append({**item, "motivo": "parcelas não mostram redução pelo recebido"})
            continue
        alvo = parcelas[0]
        valor, pago = _d(alvo.valor) + total, _d(alvo.pago) + total
        feitas.append({**item, "parcela": alvo.numero, "valor_antes": str(_d(alvo.valor)), "valor_depois": str(valor)})
        if not aplicar:
            continue
        _bkp(env, aplicar, "fin_parcela", alvo.id, "valor", _d(alvo.valor), valor, motivo)
        _bkp(env, aplicar, "fin_parcela", alvo.id, "pago", _d(alvo.pago), pago, motivo)
        _bkp(env, aplicar, "fin_parcela", alvo.id, "situacao", alvo.situacao,
             "paga" if valor - pago <= 0 else alvo.situacao, motivo)
        alvo.write({"valor": valor, "pago": pago, **({"situacao": "paga"} if valor - pago <= 0 else {})})
        _criar_baixa(env, aplicar, env["fin.parcela"].browse([alvo.id]), mov.id,
                     _linha_da_parcela(env, fatura, alvo), total, motivo)
    return {"crediario_pdv": feitas, "crediario_pdv_ignoradas": ignoradas}


def _duplicatas_entrada(env, aplicar, motivo) -> dict:
    if "entrada.parcela" not in env or "fin_parcela_id" not in env["entrada.parcela"]._fields:
        return {"duplicatas_ligadas": 0, "notas_sem_par": []}
    from mooduo.addons.mooduo_entrada import importacao as I

    ligadas, sem_par = 0, []
    notas = {p.nota_id for p in env["entrada.parcela"].search(Filter.is_null("fin_parcela_id"), limit=100000)
             if p.nota_id and p.situacao != "cancelada"}
    for nid in notas:
        nota = env["entrada.nota"].browse([nid])
        if not nota or not nota.movimento_id:
            continue
        antes = {p.id: p.fin_parcela_id for p in env["entrada.parcela"].search(Filter.eq("nota_id", nid), limit=1000)}
        if not aplicar:
            n = _simular_ligacao(env, I, nota)
        else:
            n = I.vincular_parcelas_financeiro(env, nota)
            for p in env["entrada.parcela"].search(Filter.eq("nota_id", nid), limit=1000):
                if p.fin_parcela_id and p.fin_parcela_id != antes.get(p.id):
                    _bkp(env, aplicar, "entrada_parcela", p.id, "fin_parcela_id", antes.get(p.id), p.fin_parcela_id, motivo)
        if n:
            ligadas += n
        elif any(v is None for v in antes.values()):
            sem_par.append({"nota": nota.numero, "chave": nota.chave})
    return {"duplicatas_ligadas": ligadas, "notas_sem_par": sem_par}


def _simular_ligacao(env, I, nota) -> int:
    return sum(1 for a, b in I.pares_duplicata_titulo(env, nota) or [] if a.fin_parcela_id != b.id)


def corrigir(env, cid, a) -> dict:
    aplicar = bool(getattr(a, "aplicar", False))
    motivo = f"contabil titulos --por {getattr(a, 'por', None) or '-'}"
    doc = {"empresa_id": str(cid), "acao": "titulos", "aplicado": aplicar, "por": getattr(a, "por", None)}
    doc.update(_devolucoes(env, aplicar, motivo))
    doc.update(_crediario_pdv(env, aplicar, motivo))
    doc.update(_duplicatas_entrada(env, aplicar, motivo))
    doc["resumo"] = {"baixas_de_devolucao": doc["baixas_de_devolucao"],
                     "parcelas_de_crediario_restauradas": len(doc["crediario_pdv"]),
                     "duplicatas_da_entrada_ligadas": doc["duplicatas_ligadas"]}
    return doc


def reverter(env, cid, a) -> dict:
    """Desfaz o que ``corrigir`` gravou nesta empresa: valores antigos de volta, baixas criadas marcadas como
    estornadas, ligação da duplicata desfeita. Nada é apagado; a linha de backup ganha ``revertido_em``."""
    aplicar = bool(getattr(a, "aplicar", False))
    rows = env.conn.execute(
        """SELECT tabela, id, coluna, valor_antigo FROM fin_mig_0034_bkp
            WHERE company_id = %s AND revertido_em IS NULL ORDER BY migrado_em DESC""", (cid,)).fetchall()
    cont = {"baixas_estornadas": 0, "parcelas_restauradas": 0, "duplicatas_desligadas": 0}
    parcelas: dict = {}
    for tabela, rid, coluna, antigo in rows:
        if tabela == "fin_parcela_baixa":
            cont["baixas_estornadas"] += 1
            if aplicar:
                env["fin.parcela_baixa"].browse([rid]).write({"estornada": True})
        elif tabela == "fin_parcela":
            parcelas.setdefault(rid, {})[coluna] = antigo
        elif tabela == "entrada_parcela":
            cont["duplicatas_desligadas"] += 1
            if aplicar:
                env["entrada.parcela"].browse([rid]).write({"fin_parcela_id": antigo or None})
    for rid, vals in parcelas.items():
        cont["parcelas_restauradas"] += 1
        if aplicar:
            novo = {k: (Decimal(v) if k in ("valor", "pago") else v) for k, v in vals.items() if v is not None}
            env["fin.parcela"].browse([rid]).write(novo)
    if aplicar:
        env.conn.execute("UPDATE fin_mig_0034_bkp SET revertido_em = now() WHERE company_id = %s AND revertido_em IS NULL",
                         (cid,))
    return {"empresa_id": str(cid), "acao": "titulos-reverter", "aplicado": aplicar, "por": getattr(a, "por", None),
            **cont}
