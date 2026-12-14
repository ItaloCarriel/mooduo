"""Correção dos títulos antigos (plano A Pagar/A Receber, etapas 1 e 2), uma empresa por vez, pelo ORM.

``python -m mooduo contabil titulos --empresa <id>`` só simula; com ``--aplicar --por <quem>`` grava. Os ajustes:

1. **Devolução sem rastro**: a devolução antiga abatia ``fin.parcela.pago`` da fatura original sem gravar
   ``fin.parcela_baixa``. Grava a baixa (pagamento = a devolução) na parcela da própria devolução e nas parcelas da
   original, no pago que não tem baixa, do vencimento mais antigo ao mais novo (a mesma ordem do abatimento).
   O ``pago`` não muda: só ganha o rastro.
2. **Crediário do PDV**: a venda com parte paga no caixa e o resto no crediário tinha o ``valor`` da primeira parcela
   reduzido. Devolve o valor original, soma o recebido ao ``pago`` (o saldo não muda) e grava a baixa do recebimento.
   Só quando a soma das parcelas mais o recebido é exatamente o total da fatura (prova da redução).
3. **Desconto do débito de comissão**: a fatura de comissão descontava o débito do vendedor escrevendo ``pago`` sem
   baixa. Grava a baixa (pagamento = a fatura de comissão), no pago que não tem baixa. O ``pago`` não muda.
   **Vale só para a fatura de comissão lançada.** A em rascunho não ganha baixa: só é listada em
   ``descontos_de_comissao_para_conferir``, com a marcação da subida (``marcacao``: ``marcado`` ou ``conferir``, migração
   0039) quando é anterior à regra nova. A baixa dela nasce no lançamento.
4. **Parcela aberta em estorno (R1)**: a parcela aberta do documento de estorno e a do lançamento estornado (guia,
   ICMS-ST/IPI, débito de comissão) passam a ``cancelada``. Só a situação da parcela muda; nenhum lançamento.
5. **Duplicata da Entrada**: liga ``entrada.parcela`` ao ``fin.parcela`` da fatura de fornecedor
   (``importacao.vincular_parcelas_financeiro``), quando o campo existir.

O JSON traz o detalhe de cada baixa (``baixas``), quantos documentos foram examinados e a ``conferencia`` (só
leitura): parcelas cujo lado mudou com o critério único, os totais do card e o saldo das mesmas contas no Razão.

Cada mudança vai para ``fin_mig_0034_bkp``. ``contabil titulos-reverter`` restaura os valores antigos e marca as baixas
criadas como estornadas (nada é apagado). Nunca altera ``fin.movimento`` nem ``fin.movimento_linha``."""

from __future__ import annotations

import uuid
from decimal import Decimal

from mooduo.orm import Filter

from . import servico as F

ZERO = Decimal("0")
CENT = Decimal("0.01")
REF_PDV = "auto:pdv_recebimento:"
ORIGEM_COMISSAO = "Comissão"
TIPOS_ANTIGOS = {"venda": "receber", "devolucao_compra": "receber", "compra": "pagar", "devolucao_venda": "pagar"}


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


def _nome(env, mid) -> str | None:
    m = env["fin.movimento"].browse([mid]) if mid else None
    return m.nome if m else None


def _criar_baixa(env, aplicar, parcela, pagamento_id, linha, valor, motivo, detalhes, origem) -> None:
    detalhes.append({"origem": origem, "parcela_id": str(parcela.id), "documento": _nome(env, parcela.movimento_id),
                     "parcela": parcela.numero, "vencimento": str(parcela.vencimento) if parcela.vencimento else None,
                     "valor": str(valor), "pagamento": _nome(env, pagamento_id), "pagamento_id": str(pagamento_id)})
    if not aplicar:
        return
    b = env["fin.parcela_baixa"].create({"parcela_id": parcela.id, "pagamento_id": pagamento_id,
                                         "linha_id": linha.id if linha else None, "valor": valor})
    _bkp(env, aplicar, "fin_parcela_baixa", b.id, "criada", None, valor, motivo)


def _linha_da_parcela(env, mov, parcela):
    contras = [ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida"]
    return next((ln for ln in contras if ln.parcela_id == parcela.id), contras[0] if contras else None)


def _devolucoes(env, aplicar, motivo, detalhes) -> dict:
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
            _criar_baixa(env, aplicar, p, dev.id, _linha_da_parcela(env, original, p), uso, motivo, detalhes,
                         "devolucao_na_original")
            baixas += 1
            sobra -= uso
        for p, v in falta_dev:
            _criar_baixa(env, aplicar, p, dev.id, _linha_da_parcela(env, dev, p), v, motivo, detalhes,
                         "devolucao_na_propria")
            baixas += 1
        item = {"devolucao": dev.nome, "devolucao_id": str(dev.id), "original": original.nome, "abatido": str(abatido)}
        if sobra > 0:
            parciais.append({**item, "sem_parcela_para_rastrear": str(sobra)})
        else:
            feitas.append(item)
    return {"devolucoes_examinadas": len(devs), "devolucoes": feitas, "devolucoes_parciais": parciais,
            "baixas_de_devolucao": baixas}


def _crediario_pdv(env, aplicar, motivo, detalhes) -> dict:
    feitas, ignoradas = [], []
    if "pos.venda" not in env:
        return {"recebimentos_pdv_examinados": 0, "crediario_pdv": feitas, "crediario_pdv_ignoradas": ignoradas}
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
        if aplicar:
            _bkp(env, aplicar, "fin_parcela", alvo.id, "valor", _d(alvo.valor), valor, motivo)
            _bkp(env, aplicar, "fin_parcela", alvo.id, "pago", _d(alvo.pago), pago, motivo)
            _bkp(env, aplicar, "fin_parcela", alvo.id, "situacao", alvo.situacao,
                 "paga" if valor - pago <= 0 else alvo.situacao, motivo)
            alvo.write({"valor": valor, "pago": pago, **({"situacao": "paga"} if valor - pago <= 0 else {})})
            alvo = env["fin.parcela"].browse([alvo.id])
        _criar_baixa(env, aplicar, alvo, mov.id, _linha_da_parcela(env, fatura, alvo), total, motivo, detalhes,
                     "crediario_pdv")
    return {"recebimentos_pdv_examinados": len(movs), "crediario_pdv": feitas, "crediario_pdv_ignoradas": ignoradas}


def _marcacoes_de_rascunho_antigo(env) -> dict:
    rows = env.conn.execute(
        "SELECT movimento_id, linha_id, valor, situacao FROM fin_comissao_rascunho_antigo "
        "WHERE company_id = %s AND resolvido_em IS NULL", (env.company_id,)).fetchall()
    return {(str(r[0]), str(r[1])): (_d(r[2]), r[3]) for r in rows}


def _descontos_de_comissao(env, aplicar, motivo, detalhes) -> dict:
    feitas, conferir = [], []
    marcas = _marcacoes_de_rascunho_antigo(env)
    faturas = [m for m in env["fin.movimento"].search(Filter.eq("origem", ORIGEM_COMISSAO), order="data, nome", limit=100000)
               if m.estado in ("rascunho", "lancado") and not m.estornado and not m.estorno_de]
    for fc in faturas:
        for ln in F._linhas(env, fc):
            if not ln.parcela_id or _d(ln.credito) <= 0 or (ln.tipo_linha or "") != "lancamento":
                continue
            p = env["fin.parcela"].browse([ln.parcela_id])
            if not p or p.situacao == "cancelada":
                continue
            ja = sum((_d(b.valor) for b in env["fin.parcela_baixa"].search(Filter.and_(
                Filter.eq("parcela_id", p.id), Filter.eq("pagamento_id", fc.id), Filter.eq("estornada", False)),
                limit=100)), ZERO)
            uso = min(_d(ln.credito) - ja, _d(p.pago) - _baixado(env, p.id))
            if uso <= 0:
                continue
            debito = env["fin.movimento"].browse([p.movimento_id])
            if fc.estado == "rascunho":
                # G2: rascunho não sustenta baixa; o pago já descontado por rascunho antigo fica para conferência
                marca = marcas.get((str(fc.id), str(ln.id)))
                conferir.append({"fatura_comissao": fc.nome or str(fc.id), "fatura_comissao_id": str(fc.id),
                                 "debito": debito.nome, "parcela_id": str(p.id), "valor": str(uso),
                                 "marcacao": marca[1] if marca else None,
                                 "valor_marcado": str(marca[0]) if marca else None,
                                 "motivo": ("rascunho anterior à regra nova, marcado na subida: o lançamento grava só a "
                                            "baixa e o cancelamento devolve o pago" if marca and marca[1] == "marcado"
                                            else "fatura de comissão em rascunho com o débito já descontado no pago")})
                continue
            _criar_baixa(env, aplicar, p, fc.id, _linha_da_parcela(env, debito, p), uso, motivo, detalhes,
                         "desconto_de_comissao")
            feitas.append({"fatura_comissao": fc.nome or str(fc.id), "debito": debito.nome, "valor": str(uso)})
    return {"faturas_de_comissao_examinadas": len(faturas), "descontos_de_comissao": feitas,
            "descontos_de_comissao_para_conferir": conferir}


def _parcelas_de_estorno(env, aplicar, motivo) -> dict:
    rows = env.conn.execute(
        """SELECT p.id, p.situacao, p.saldo, p.pago, m.nome, m.tipo, m.estorno_de IS NOT NULL AS e_estorno
             FROM fin_parcela p JOIN fin_movimento m ON m.id = p.movimento_id
            WHERE p.company_id = %s AND p.situacao <> 'cancelada'
              AND (m.estorno_de IS NOT NULL OR COALESCE(m.estornado, false))
            ORDER BY m.data, m.nome""", (env.company_id,)).fetchall()
    canceladas, pagas = [], []
    for pid, situacao, saldo, pago, nome, tipo, e_estorno in rows:
        item = {"parcela_id": str(pid), "documento": nome, "tipo": tipo, "saldo": str(_d(saldo)),
                "motivo": "documento de estorno" if e_estorno else "documento estornado"}
        if situacao != "aberta":
            pagas.append({**item, "situacao": situacao, "pago": str(_d(pago))})      # só relata: tem baixa para conferir
            continue
        canceladas.append(item)
        if aplicar:
            _bkp(env, aplicar, "fin_parcela", pid, "situacao", situacao, "cancelada", motivo)
            env["fin.parcela"].browse([pid]).write({"situacao": "cancelada"})
    return {"parcelas_de_estorno_canceladas": canceladas, "parcelas_pagas_em_estorno": pagas}


def conferencia(env) -> dict:
    """Só leitura: o card por lado e por conta contra o saldo das mesmas contas no Razão (documentos lançados), e as
    parcelas cujo lado mudou do critério antigo (tipo do documento) para o critério único."""
    titulos = F.titulos_em_aberto(env)
    card = {"pagar": ZERO, "receber": ZERO}
    por_conta: dict = {}
    mudaram = []
    if titulos:
        ids = [t["parcela_id"] for t in titulos]
        contas = dict(env.conn.execute(
            """SELECT p.id, COALESCE(
                      (SELECT l.conta_id FROM fin_movimento_linha l WHERE l.parcela_id = p.id
                          AND l.tipo_linha = 'contrapartida' ORDER BY l.sequencia, l.id LIMIT 1),
                      (SELECT l.conta_id FROM fin_movimento_linha l WHERE l.movimento_id = p.movimento_id
                          AND l.tipo_linha = 'contrapartida' ORDER BY l.sequencia, l.id LIMIT 1))
                 FROM fin_parcela p WHERE p.id = ANY(%s)""", (ids,)).fetchall())
        codigos = dict(env.conn.execute("SELECT id, codigo FROM fin_conta WHERE id = ANY(%s)",
                                        (list({c for c in contas.values() if c}),)).fetchall())
        tipos = dict(env.conn.execute("SELECT id, tipo FROM fin_movimento WHERE id = ANY(%s)",
                                      (list({t["movimento_id"] for t in titulos}),)).fetchall())
        for t in titulos:
            card[t["lado"]] += t["saldo"]
            cod = codigos.get(contas.get(t["parcela_id"])) or "-"
            item = por_conta.setdefault(cod, {"conta": cod, "pagar": ZERO, "receber": ZERO})
            item[t["lado"]] += t["saldo"]
            antigo = TIPOS_ANTIGOS.get(tipos.get(t["movimento_id"]))
            if antigo != t["lado"]:
                mudaram.append({"parcela_id": str(t["parcela_id"]), "tipo": tipos.get(t["movimento_id"]),
                                "lado_antigo": antigo or "fora do card", "lado_novo": t["lado"], "saldo": str(t["saldo"])})
    razao = dict(env.conn.execute(
        """SELECT c.codigo, COALESCE(SUM(l.debito - l.credito), 0)
             FROM fin_movimento_linha l JOIN fin_movimento m ON m.id = l.movimento_id JOIN fin_conta c ON c.id = l.conta_id
            WHERE m.company_id = %s AND m.estado = 'lancado'
              AND (c.codigo = ANY(%s) OR c.codigo LIKE '1.1.02.001%%' OR c.codigo LIKE '2.1.01.001%%')
            GROUP BY c.codigo""", (env.company_id, list(por_conta))).fetchall())
    linhas = []
    for cod in sorted(set(por_conta) | set(razao)):
        if cod == "-":
            continue
        t = por_conta.get(cod, {"pagar": ZERO, "receber": ZERO})
        titulos_liq = t["receber"] - t["pagar"]                        # títulos a receber (+) menos a pagar (−)
        saldo = _d(razao.get(cod))
        linhas.append({"conta": cod, "titulos_receber": str(t["receber"]), "titulos_pagar": str(t["pagar"]),
                       "razao_saldo_devedor": str(saldo), "diferenca": str(saldo - titulos_liq)})
    return {"card": {k: str(v) for k, v in card.items()}, "por_conta": linhas, "parcelas_que_mudam_de_lado": mudaram,
            "sem_conta": str(por_conta.get("-", {}).get("receber", ZERO) - por_conta.get("-", {}).get("pagar", ZERO))}


def _duplicatas_entrada(env, aplicar, motivo) -> dict:
    if "entrada.parcela" not in env or "fin_parcela_id" not in env["entrada.parcela"]._fields:
        return {"duplicatas_ligadas": 0, "notas_sem_par": [], "duplicatas_implementado": False}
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
    return {"duplicatas_ligadas": ligadas, "notas_sem_par": sem_par, "duplicatas_implementado": True}


def _simular_ligacao(env, I, nota) -> int:
    return sum(1 for a, b in I.pares_duplicata_titulo(env, nota) or [] if a.fin_parcela_id != b.id)


def corrigir(env, cid, a) -> dict:
    aplicar = bool(getattr(a, "aplicar", False))
    motivo = f"contabil titulos --por {getattr(a, 'por', None) or '-'}"
    doc = {"empresa_id": str(cid), "acao": "titulos", "aplicado": aplicar, "por": getattr(a, "por", None)}
    detalhes: list = []
    doc["conferencia_antes"] = conferencia(env)
    doc.update(_devolucoes(env, aplicar, motivo, detalhes))
    doc.update(_crediario_pdv(env, aplicar, motivo, detalhes))
    doc.update(_descontos_de_comissao(env, aplicar, motivo, detalhes))
    doc.update(_parcelas_de_estorno(env, aplicar, motivo))
    doc.update(_duplicatas_entrada(env, aplicar, motivo))
    doc["baixas"] = detalhes
    if aplicar:
        doc["conferencia_depois"] = conferencia(env)
    doc["resumo"] = {"devolucoes_examinadas": doc["devolucoes_examinadas"],
                     "baixas_de_devolucao": doc["baixas_de_devolucao"],
                     "parcelas_de_crediario_restauradas": len(doc["crediario_pdv"]),
                     "baixas_de_desconto_de_comissao": len(doc["descontos_de_comissao"]),
                     "parcelas_de_estorno_canceladas": len(doc["parcelas_de_estorno_canceladas"]),
                     "duplicatas_da_entrada_ligadas": doc["duplicatas_ligadas"],
                     "baixas": len(detalhes), "valor_das_baixas": str(sum((_d(b["valor"]) for b in detalhes), ZERO))}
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
