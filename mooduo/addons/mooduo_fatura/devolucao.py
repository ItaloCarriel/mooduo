"""Devolução de Compra e Devolução de Venda: parcial, a partir da fatura (e do pedido), até o faturado ou recebido.

Como no Odoo (``out_refund`` e ``in_refund`` criados do documento original), a devolução é uma fatura própria, ligada à
original por ``devolucao_de_id``; ela NÃO leva ``venda_id``/``compra_id`` (a fatura do pedido é uma só). Cada devolução:

* **Estoque** — volta na de venda (entrada, pelo custo da venda original) e sai na de compra (custo médio); ver ``estoque``.
* **Contabilidade** — venda: D devoluções de vendas (dedução da receita), C clientes; D estoque, C CMV; e, quando a NF-e
  de venda foi autorizada em produção, os impostos lançados sobre ela voltam na proporção devolvida.
  Compra: D fornecedores, C estoque; e o crédito de ICMS (e PIS/COFINS no Lucro Real) da compra é estornado, na proporção.
* **Financeiro** — o valor abate primeiro os títulos em aberto da fatura original (do mais antigo ao mais novo). O que
  sobrar (título já pago) fica como título em aberto da devolução: devolver o dinheiro ou usar como crédito.
* **Nota fiscal** — a devolução já guarda a finalidade 4, a chave da NF-e original e o CFOP de cada item (5202/6202 e
  5411/6411 na devolução de compra; 1202/2202 e 1411/2411 na de venda), prontos para o emissor.
"""

from __future__ import annotations

import logging
from decimal import ROUND_HALF_UP, Decimal

from mooduo.orm import Filter

from . import servico as F
from .servico import FaturaErro

log = logging.getLogger("mooduo.fatura.devolucao")

ZERO = Decimal("0")
CENT = Decimal("0.01")

TIPO_DEVOLUCAO = {"venda": "devolucao_venda", "compra": "devolucao_compra"}
ROTULO = {"venda": "Devolução de venda", "compra": "Devolução de compra"}
NATUREZA = {"venda": "Devolução de venda de mercadoria", "compra": "Devolução de compra para comercialização"}

# CFOP original em operação com substituição tributária: a devolução usa o CFOP próprio de ST.
CFOP_ST_VENDA = {"5401", "5402", "5403", "5405", "6401", "6402", "6403", "6404"}
CFOP_ST_COMPRA = {"1401", "1403", "1404", "2401", "2403", "2404"}


class DevolucaoErro(FaturaErro):
    pass


def _d(v) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:  # noqa: BLE001
        return ZERO


def _q(v: Decimal) -> Decimal:
    return v.quantize(CENT, ROUND_HALF_UP)


def _modo(mov) -> str:
    if mov.tipo in ("venda", "compra"):
        return mov.tipo
    raise DevolucaoErro("Só a fatura de cliente ou de fornecedor tem devolução.")


# --------------------------------------------------------------------------- o que dá para devolver
def _valor_da_linha(ln) -> Decimal:
    return _q(_d(ln.debito) or _d(ln.credito))


def _devolucoes_validas(env, fatura_id) -> list:
    return [m for m in env["fin.movimento"].search(Filter.eq("devolucao_de_id", fatura_id), limit=5000)
            if m.estado == "lancado" and not m.estornado and not m.estorno_de]


def devolucoes_da_fatura(env, fatura_id) -> list:
    """Devoluções lançadas da fatura (as estornadas ficam de fora)."""
    return sorted(_devolucoes_validas(env, fatura_id), key=lambda m: (str(m.data), m.nome or ""))


def _devolvido(env, fatura_id) -> dict:
    """{linha original: (quantidade, valor)} já devolvidos."""
    out: dict = {}
    for dev in _devolucoes_validas(env, fatura_id):
        for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", dev.id), limit=5000):
            if (ln.tipo_linha or "") == "produto" and ln.linha_origem_id:
                q, v = out.get(ln.linha_origem_id, (ZERO, ZERO))
                out[ln.linha_origem_id] = (q + _d(ln.quantidade), v + _valor_da_linha(ln))
    return out


def _recebido_por_produto(env, fatura) -> dict | None:
    """Compra avulsa com carrinho de recebimento: só se devolve o que o setor já recebeu. ``None`` = sem esse limite."""
    if fatura.tipo != "compra" or not fatura.compra_id or "ped.carrinho" not in env:
        return None
    carrinhos = [c for c in env["ped.carrinho"].search(Filter.eq("compra_id", fatura.compra_id), limit=50)
                 if c.estado != "cancelado"]
    if not carrinhos:
        return None
    rec: dict = {}
    for c in carrinhos:
        for it in env["ped.carrinho_item"].search(Filter.eq("carrinho_id", c.id), limit=5000):
            rec[it.produto_id] = rec.get(it.produto_id, ZERO) + _d(it.quantidade_feita)
    return rec


def itens_devolviveis(env, fatura_id) -> list[dict]:
    """Itens da fatura com o que já foi devolvido e o que ainda pode voltar (até o faturado; na compra, até o recebido)."""
    fatura = env["fin.movimento"].browse([fatura_id])
    if not fatura:
        raise DevolucaoErro("Fatura não encontrada nesta empresa.")
    _modo(fatura)
    ja = _devolvido(env, fatura.id)
    recebido = _recebido_por_produto(env, fatura)
    sobra_recebido = dict(recebido) if recebido is not None else None
    out = []
    for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", fatura.id), order="sequencia, id", limit=5000):
        if (ln.tipo_linha or "produto") != "produto" or _d(ln.quantidade) <= 0 or _valor_da_linha(ln) <= 0:
            continue
        q_dev, v_dev = ja.get(ln.id, (ZERO, ZERO))
        faturado = _d(ln.quantidade)
        limite = faturado
        if sobra_recebido is not None and ln.produto_id:
            ate = min(faturado, sobra_recebido.get(ln.produto_id, ZERO))
            sobra_recebido[ln.produto_id] = sobra_recebido.get(ln.produto_id, ZERO) - ate
            limite = ate
        prod = env["core.produto"].browse([ln.produto_id]) if ln.produto_id else None
        out.append({
            "linha_id": ln.id, "produto_id": ln.produto_id, "descricao": ln.nome or (prod.display_name if prod else "Item"),
            "faturado": faturado, "recebido": limite if recebido is not None else None, "devolvido": q_dev,
            "disponivel": max(limite - q_dev, ZERO), "preco_unitario": _d(ln.preco_unitario), "desconto": _d(ln.desconto),
            "valor": _valor_da_linha(ln), "valor_devolvido": v_dev})
    return out


def faturas_do_pedido(env, pedido) -> list:
    """Faturas lançadas do pedido (venda.pedido ou compra.pedido) que ainda valem."""
    campo = "venda_id" if pedido._name == "venda.pedido" else "compra_id"
    return [m for m in env["fin.movimento"].search(Filter.and_(Filter.eq(campo, pedido.id), Filter.is_null("estorno_de")), limit=100)
            if m.estado == "lancado" and not m.estornado]


# --------------------------------------------------------------------------- nota fiscal da devolução
def _uf(env, parceiro_id) -> tuple[str, str]:
    empresa = env["core.company"].browse([env.company_id])
    par = env["core.parceiro"].browse([parceiro_id]) if parceiro_id else None
    return (getattr(empresa, "uf", "") or "").upper(), (getattr(par, "estado", "") or "").upper() if par else ""


def cfop_devolucao(modo: str, mesma_uf: bool, st: bool, cfop_origem=None, env=None) -> str:
    """Compra devolvida (saída): 5202/6202, ST 5411/6411. Venda devolvida (entrada): 1202/2202, ST 1411/2411.

    Se houver tabela de padronização e CFOP de origem, a regra cadastrada manda.
    """
    if env is not None and cfop_origem and "entrada.cfop_regra" in env:     # tabela de padronização (Entrada)
        from mooduo.addons.mooduo_entrada.cfop_padrao import USO_DEV_COMPRA, USO_DEV_VENDA, cfop_destino
        uso = USO_DEV_VENDA if modo == "venda" else USO_DEV_COMPRA
        achado = cfop_destino(env, cfop_origem, uso)
        if achado:
            if not mesma_uf and achado[0] in "15":
                achado = {"1": "2", "5": "6"}[achado[0]] + achado[1:]
            elif mesma_uf and achado[0] in "26":
                achado = {"2": "1", "6": "5"}[achado[0]] + achado[1:]
            return achado
    if modo == "compra":
        return ("5" if mesma_uf else "6") + ("411" if st else "202")
    return ("1" if mesma_uf else "2") + ("411" if st else "202")


def _e_st(modo: str, ln) -> bool:
    cfop = str(ln.cfop or "")
    if cfop in (CFOP_ST_VENDA if modo == "venda" else CFOP_ST_COMPRA):
        return True
    return _d(ln.icms_st_valor) > 0


def chave_da_original(env, fatura) -> str | None:
    """Chave da NF-e da fatura original: a emitida (venda) ou a da nota de entrada (compra)."""
    if fatura.tipo == "venda" and "fiscal.emitido" in env:
        achada = env["fiscal.emitido"].search(Filter.and_(
            Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(fatura.id)),
            Filter.eq("situacao", "autorizada"), Filter.in_("documento", ["nfe", "nfce"])), limit=1)
        for e in achada:
            return e.chave
        return None
    if fatura.tipo == "compra":
        from . import vinculo_fiscal as VF
        chaves = VF.chaves_da_fatura(env, fatura)
        if chaves:
            return chaves[0]
        if fatura.compra_id:
            ped = env["compra.pedido"].browse([fatura.compra_id])
            return (ped.chave or None) if ped else None
    return None


def dados_da_nota(env, dev_id) -> dict:
    """O que o emissor precisa para a nota fiscal da devolução: finalidade 4, natureza, chave da original e itens com CFOP."""
    dev = env["fin.movimento"].browse([dev_id])
    if not dev or dev.tipo not in TIPO_DEVOLUCAO.values():
        raise DevolucaoErro("Devolução não encontrada.")
    modo = "venda" if dev.tipo == "devolucao_venda" else "compra"
    itens = []
    for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", dev.id), order="sequencia, id", limit=5000):
        if (ln.tipo_linha or "") == "produto":
            itens.append({"produto_id": ln.produto_id, "descricao": ln.nome, "quantidade": _d(ln.quantidade),
                          "preco_unitario": _d(ln.preco_unitario), "valor": _valor_da_linha(ln), "cfop": ln.cfop,
                          "ncm": ln.ncm, "cest": ln.cest, "cst_icms": ln.cst_icms,
                          "icms_base": _d(ln.icms_base), "icms_aliquota": _d(ln.icms_aliquota),
                          "icms_valor": _d(ln.icms_valor), "icms_st_valor": _d(ln.icms_st_valor),
                          "ipi_valor": _d(ln.ipi_valor), "pis_valor": _d(ln.pis_valor),
                          "cofins_valor": _d(ln.cofins_valor),
                          "origem_chave": getattr(ln, "origem_chave", None),
                          "origem_numero": getattr(ln, "origem_numero", None)})
    return {"finalidade": dev.finalidade_nfe or 4, "natureza": NATUREZA[modo],
            "tipo_operacao": "entrada" if modo == "venda" else "saida",      # venda devolvida: nota de entrada própria
            "chave_referenciada": dev.chave_referenciada, "parceiro_id": dev.parceiro_id, "itens": itens,
            "total": _d(dev.valor_total), "informacao_complementar": getattr(dev, "informacao_complementar", None),
            "frete_modalidade": getattr(dev, "frete_modalidade", "9")}


# --------------------------------------------------------------------------- criar a devolução
def _txt(valor) -> str:
    """Quantidade para ler na mensagem: 1 (não 1.0000) e vírgula como decimal."""
    return f"{Decimal(str(valor)).normalize():f}".replace(".", ",")


def _qtd(v) -> Decimal:
    try:
        q = Decimal(str(v).strip().replace(" ", "").replace(".", "").replace(",", ".") if "," in str(v) else str(v).strip())
    except Exception:  # noqa: BLE001
        raise DevolucaoErro("Quantidade inválida.") from None
    if not q.is_finite() or q <= 0 or q != q.quantize(Decimal("0.0001")):
        raise DevolucaoErro("A quantidade devolvida precisa ser maior que zero (até 4 casas decimais).")
    return q


def _valor_da_devolucao(ln, q: Decimal, dev_q: Decimal, dev_v: Decimal) -> Decimal:
    """Valor da quantidade devolvida. Devolver tudo (ou o que falta) fecha exatamente o valor original, sem sobra de centavos."""
    total = _valor_da_linha(ln)
    if dev_q + q >= _d(ln.quantidade):
        return total - dev_v
    return _q(total * q / _d(ln.quantidade))


def _estorno_dos_impostos(env, fatura, ln, q: Decimal, q_dev: Decimal, seq: int, conta_item) -> list[dict]:
    """Devolução de compra: inverte, na proporção devolvida, as partidas de imposto que a compra lançou sobre o item.

    São os créditos de ICMS, PIS e COFINS (que baixaram o custo) e o ICMS ST, DIFAL ou antecipação apurados (que
    subiram o custo ou viraram ativo a recuperar). Lê o que foi lançado, então só volta o que de fato entrou no regime
    daquela época. Frete, seguro, outras despesas e IPI já estão no valor do item e voltam junto com ele."""
    base = int(ln.sequencia or 0)
    originais = [x for x in env["fin.movimento_linha"].search(Filter.eq("movimento_id", fatura.id), order="sequencia, id", limit=5000)
                 if (x.tipo_linha or "") == "imposto" and 8000 + base <= int(x.sequencia or 0) < 8000 + base + 10]
    if not originais:
        return []
    revertido: dict = {}
    for dev in _devolucoes_validas(env, fatura.id):
        for x in env["fin.movimento_linha"].search(Filter.eq("movimento_id", dev.id), limit=5000):
            if (x.tipo_linha or "") == "imposto" and x.linha_origem_id:
                revertido[x.linha_origem_id] = revertido.get(x.linha_origem_id, ZERO) + _valor_da_linha(x)
    qtd = _d(ln.quantidade)
    out = []
    for n, x in enumerate(originais):
        valor = _valor_da_linha(x)
        alvo = valor if q_dev + q >= qtd else _q(valor * (q_dev + q) / qtd)       # fechar o item zera o imposto, sem sobra
        parte = alvo - revertido.get(x.id, ZERO)
        if parte <= 0:
            continue
        out.append({"sequencia": 8000 + seq + n, "tipo_linha": "imposto", "conta_id": x.conta_id, "nome": f"Estorno — {x.nome or ''}".strip(),
                    "debito": parte if _d(x.credito) > 0 else ZERO, "credito": parte if _d(x.debito) > 0 else ZERO,
                    "produto_id": ln.produto_id, "linha_origem_id": x.id})
    return out


def _referencia_debito(dev_id) -> str:
    from ..mooduo_financeiro import lancamentos_auto as L

    return L.referencia("comissao_debito", dev_id)


def _comissao_a_estornar(env, fatura, total: Decimal, excluir=None) -> dict | None:
    """Quanto da comissão da venda a devolução de ``total`` desfaz: proporcional ao valor devolvido, descontado o que
    as devoluções anteriores já desfizeram (na provisão ou em débito do vendedor). ``None`` se não há o que estornar."""
    if fatura.tipo != "venda" or _d(fatura.comissao_valor) <= 0 or _d(fatura.valor_total) <= 0:
        return None
    todas = env["fin.movimento_linha"].search(Filter.eq("movimento_id", fatura.id), order="sequencia, id", limit=5000)
    provisao = [x for x in todas if (x.tipo_linha or "") == "comissao" and _d(x.credito) > 0]
    despesa = [x for x in todas if (x.tipo_linha or "") == "comissao" and _d(x.debito) > 0]
    if not provisao or not despesa:
        return None
    prov, desp = provisao[0], despesa[0]
    devs = [d for d in _devolucoes_validas(env, fatura.id) if d.id != excluir]
    ja_valor = sum((_valor_da_linha(ln) for d in devs for ln in env["fin.movimento_linha"].search(
        Filter.and_(Filter.eq("movimento_id", d.id), Filter.eq("tipo_linha", "produto")), limit=5000)), ZERO)
    ja_comissao = ZERO
    for d in devs:
        pares = sum((_valor_da_linha(x) for x in env["fin.movimento_linha"].search(
            Filter.and_(Filter.eq("movimento_id", d.id), Filter.eq("tipo_linha", "comissao")), limit=50)
            if x.linha_origem_id == prov.id), ZERO)
        ja_comissao += pares / 2                                     # cada devolução leva o par provisão/despesa
        for deb in env["fin.movimento"].search(Filter.eq("ref", _referencia_debito(d.id)), limit=1):
            if deb.estado == "lancado" and not deb.estornado:
                ja_comissao += sum((_d(x.credito) for x in env["fin.movimento_linha"].search(
                    Filter.eq("movimento_id", deb.id), limit=20) if x.linha_origem_id == prov.id), ZERO)
    comissao = _d(fatura.comissao_valor)
    fim = ja_valor + total >= _d(fatura.valor_total)
    alvo = comissao if fim else _q(comissao * (ja_valor + total) / _d(fatura.valor_total))
    parte = min(alvo, comissao) - ja_comissao
    if parte <= 0:
        return None
    return {"parte": parte, "prov": prov, "desp": desp}


def _comissao_da_devolucao(env, fatura, total: Decimal) -> list[dict]:
    """Devolução de venda: a comissão provisionada na venda volta na proporção do valor devolvida (despesa a crédito,
    provisão a débito). Comissão que já virou fatura do vendedor não entra aqui: vira débito do vendedor
    (``_debito_da_comissao``)."""
    c = _comissao_a_estornar(env, fatura, total)
    if not c or c["prov"].comissao_fatura_id:
        return []
    prov, desp, parte = c["prov"], c["desp"], c["parte"]
    nome = "Estorno da comissão — devolução"
    return [{"sequencia": 9500, "tipo_linha": "comissao", "conta_id": prov.conta_id, "parceiro_id": prov.parceiro_id, "nome": nome,
             "debito": parte, "credito": ZERO, "linha_origem_id": prov.id},
            {"sequencia": 9501, "tipo_linha": "comissao", "conta_id": desp.conta_id, "parceiro_id": desp.parceiro_id, "nome": nome,
             "debito": ZERO, "credito": parte, "linha_origem_id": prov.id}]


def _debito_da_comissao(env, dev, fatura):
    """Comissão já faturada ao vendedor: a devolução gera um débito dele, proporcional ao devolvido. É um lançamento
    (título a receber do vendedor contra a despesa de comissão) que a próxima fatura de comissão desconta; sem próxima,
    fica a receber. Idempotente pela referência da devolução. Devolve o lançamento ou ``None``."""
    ref = _referencia_debito(dev.id)
    existente = next(iter(env["fin.movimento"].search(Filter.eq("ref", ref), limit=1)), None)
    if existente:
        return existente
    c = _comissao_a_estornar(env, fatura, _d(dev.valor_total), excluir=dev.id)
    if not c or not c["prov"].comissao_fatura_id:
        return None
    prov, desp, parte = c["prov"], c["desp"], c["parte"]
    vendedor = prov.parceiro_id
    receber = F.conta_do_parceiro(env, vendedor, "receber")
    nome = f"Débito de comissão — devolução {dev.nome or ''}".strip()
    deb = env["fin.movimento"].create({
        "tipo": "lancamento", "parceiro_id": vendedor, "data": dev.data, "origem": F.ORIGEM_DEBITO_COMISSAO, "ref": ref,
        "valor_total": parte, "narracao": f"{nome} (fatura {fatura.nome or ''}). A próxima fatura de comissão do vendedor desconta este valor."})
    deb.write({"linha_ids": [
        ("create", {"sequencia": 10, "tipo_linha": "contrapartida", "conta_id": receber.id, "parceiro_id": vendedor, "nome": nome,
                    "debito": parte, "credito": ZERO, "vencimento": dev.data}),
        ("create", {"sequencia": 20, "tipo_linha": "lancamento", "conta_id": desp.conta_id, "parceiro_id": vendedor, "nome": nome,
                    "debito": ZERO, "credito": parte, "linha_origem_id": prov.id})]})
    env["fin.parcela"].create({"movimento_id": deb.id, "numero": 1, "vencimento": dev.data, "valor": parte})
    return F.lancar(env, env["fin.movimento"].browse([deb.id]))


def _ncm_sugerido(env, ln) -> str:
    if getattr(ln, "ncm", None):
        return ln.ncm
    from .origem_manual import ncm_do_produto
    return ncm_do_produto(env, getattr(ln, "produto_id", None)) or ""


def _linhas_da_devolucao(env, fatura, modo, escolhidos, data):
    """(linhas de produto, linhas de imposto) com débito e crédito; o total e as sobras de crédito estornadas."""
    ja = _devolvido(env, fatura.id)
    empresa_uf, parceiro_uf = _uf(env, fatura.parceiro_id)
    mesma_uf = not empresa_uf or not parceiro_uf or empresa_uf == parceiro_uf
    produtos, impostos, total = [], [], ZERO
    seq = 10
    for ln, q in escolhidos:
        q_dev, v_dev = ja.get(ln.id, (ZERO, ZERO))
        valor = _valor_da_devolucao(ln, q, q_dev, v_dev)
        conta_item = (env["fin.conta"].browse([ln.conta_id]) if ln.conta_id else None)
        if modo == "venda":
            conta_item = F.conta_do_item(env, "devolucao_venda", ln.produto_id)
        elif not conta_item:
            conta_item = F.conta_do_item(env, "compra", ln.produto_id)
        base = {
            "sequencia": seq, "tipo_linha": "produto", "produto_id": ln.produto_id, "conta_id": conta_item.id,
            "nome": ln.nome, "quantidade": q, "preco_unitario": ln.preco_unitario, "desconto": ln.desconto,
            "linha_origem_id": ln.id,
            "cfop": cfop_devolucao(modo, mesma_uf, _e_st(modo, ln), ln.cfop, env),
            "ncm": ln.ncm or _ncm_sugerido(env, ln),
            "cest": ln.cest, "cst_icms": ln.cst_icms, "data": data,
            "debito": valor if modo == "venda" else ZERO, "credito": ZERO if modo == "venda" else valor}
        produtos.append(base)
        total += valor
        if modo == "compra":                              # o que a compra lançou sobre o item volta, na proporção devolvida
            impostos.extend(_estorno_dos_impostos(env, fatura, ln, q, q_dev, seq, conta_item))
        seq += 10
    return produtos, impostos, total


def _parcelas(env, dev, original, total: Decimal, data) -> Decimal:
    """Parcelas da devolução: a parte que abate título aberto da original nasce paga; o resto fica em aberto (crédito ou
    devolução do dinheiro). Devolve quanto abate o que a original ainda devia."""
    abertas = [p for p in F._parcelas_abertas(env, original) if _d(p.saldo) > 0]
    abertas.sort(key=lambda p: (str(p.vencimento), p.numero or 0))
    restante, abatido, novas, n = total, ZERO, [], 1
    for p in abertas:
        if restante <= 0:
            break
        uso = min(_d(p.saldo), restante)
        novas.append({"movimento_id": dev.id, "numero": n, "vencimento": data, "valor": uso, "situacao": "paga", "pago": uso})
        n += 1
        restante -= uso
        abatido += uso
    if restante > 0:
        novas.append({"movimento_id": dev.id, "numero": n, "vencimento": data, "valor": restante, "situacao": "aberta"})
    env["fin.parcela"].create_batch(novas)
    return abatido


def _contrapartida_da_parcela(env, mov, parcela):
    """Linha a pagar ou a receber que a parcela representa (ou, sem vínculo, a primeira contrapartida do documento)."""
    contras = [ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida"]
    ligada = next((ln for ln in contras if ln.parcela_id == parcela.id), None)
    return ligada or (contras[0] if contras else None)


def _abater_titulos_da_original(env, original, valor: Decimal, dev=None) -> None:
    """Desconta da(s) parcela(s) em aberto da fatura original, do mais antigo ao mais novo.

    Cada abatimento grava ``fin.parcela_baixa`` com a devolução no lugar do pagamento (é ela que abate), e a parcela
    da própria devolução que nasceu paga ganha a baixa correspondente. Assim a soma das baixas é o ``pago`` de cada
    parcela, e o estorno da devolução desfaz só o que ela aplicou (um recebimento em dinheiro feito depois continua)."""
    abertas = [p for p in F._parcelas_abertas(env, original) if _d(p.saldo) > 0]
    abertas.sort(key=lambda p: (str(p.vencimento), p.numero or 0))
    sobra = valor
    for p in abertas:
        if sobra <= 0:
            break
        uso = min(_d(p.saldo), sobra)
        novo_pago = _d(p.pago) + uso
        p.write({"pago": novo_pago, "situacao": "paga"} if _d(p.valor) - novo_pago <= 0 else {"pago": novo_pago})
        if dev is not None and uso > 0:
            ln = _contrapartida_da_parcela(env, original, p)
            env["fin.parcela_baixa"].create({"parcela_id": p.id, "pagamento_id": dev.id, "linha_id": ln.id if ln else None,
                                             "valor": uso})
        sobra -= uso
    if dev is None:
        return
    for p in env["fin.parcela"].search(Filter.eq("movimento_id", dev.id), limit=500):
        if p.situacao == "paga" and _d(p.pago) > 0:
            ln = _contrapartida_da_parcela(env, dev, p)
            env["fin.parcela_baixa"].create({"parcela_id": p.id, "pagamento_id": dev.id, "linha_id": ln.id if ln else None,
                                             "valor": _d(p.pago)})


def devolver(env, fatura_id, itens: dict, motivo: str, data=None, frete=None):
    """Cria e lança a devolução. ``itens`` é {id da linha da fatura: quantidade}.

    ``frete`` é a modalidade (modFrete) e, se for por conta do remetente (0 ou 3), os dados de transporte.
    Devolve a devolução lançada, com a NF-e em rascunho validado quando o emissor está disponível.
    """
    fatura = env["fin.movimento"].browse([fatura_id])
    if not fatura:
        raise DevolucaoErro("Fatura não encontrada nesta empresa.")
    env = F._na_empresa(env, fatura.company_id)
    modo = _modo(fatura)
    if fatura.estado != "lancado" or fatura.estornado or fatura.estorno_de:
        raise DevolucaoErro("Só a fatura lançada e em vigor tem devolução (estornada ou em rascunho não).")
    motivo = " ".join(str(motivo or "").split())
    if len(motivo) < 5:
        raise DevolucaoErro("Informe o motivo da devolução.")
    if not itens:
        raise DevolucaoErro("Escolha pelo menos um item e a quantidade a devolver.")
    disponiveis = {i["linha_id"]: i for i in itens_devolviveis(env, fatura.id)}
    escolhidos = []
    for linha_id, bruto in itens.items():
        item = disponiveis.get(linha_id)
        if not item:
            raise DevolucaoErro("Item que não pertence a esta fatura.")
        q = _qtd(bruto)
        if q > item["disponivel"]:
            quando = "recebido" if item["recebido"] is not None else "faturado"
            raise DevolucaoErro(f"{item['descricao']}: só dá para devolver {_txt(item['disponivel'])} (já devolvido "
                                f"{_txt(item['devolvido'])} do {quando} {_txt(item['recebido'] if item['recebido'] is not None else item['faturado'])}).")
        escolhidos.append((env["fin.movimento_linha"].browse([linha_id]), q))
    dia = data or F._hoje(env)
    from . import nfe_devolucao as ND
    from . import vinculo_fiscal as VF
    frete = ND.preencher_veiculo(env, frete or {"frete_modalidade": "9"})
    if not frete.get("peso_liquido") and not frete.get("peso_bruto"):
        liq, bru = ND.sugerir_pesos(env, [{"produto_id": ln.produto_id, "quantidade": q} for ln, q in escolhidos])
        frete["peso_liquido"] = liq or None              # '' da tela também conta como "não informado"
        frete["peso_bruto"] = bru or None
    frete_vals = ND.vals_frete_movimento(frete)
    VF.sincronizar(env, fatura)
    produtos, impostos, total = _linhas_da_devolucao(env, fatura, modo, escolhidos, dia)
    empresa_uf, parceiro_uf = _uf(env, fatura.parceiro_id)
    mesma_uf = not empresa_uf or not parceiro_uf or empresa_uf == parceiro_uf
    produtos = ND.enriquecer_produtos(env, fatura, modo, produtos, escolhidos, mesma_uf)
    if total <= 0:
        raise DevolucaoErro("O valor da devolução é zero.")
    infcpl = ND.montar_infcpl(env, fatura, produtos, escolhidos)
    chaves = VF.chaves_da_fatura(env, fatura)
    chave = chaves[0] if chaves else chave_da_original(env, fatura)
    if modo == "venda":
        impostos = [*impostos, *_comissao_da_devolucao(env, fatura, total)]
    conta_contra = F.conta_do_parceiro(env, fatura.parceiro_id, "pagar" if modo == "compra" else "receber")
    contra = {"sequencia": 9000, "tipo_linha": "contrapartida", "conta_id": conta_contra.id, "parceiro_id": fatura.parceiro_id,
              "nome": conta_contra.nome, "vencimento": dia,
              "debito": total if modo == "compra" else ZERO, "credito": ZERO if modo == "compra" else total}
    dev = env["fin.movimento"].create({
        "tipo": TIPO_DEVOLUCAO[modo], "parceiro_id": fatura.parceiro_id, "data": dia, "data_vencimento": dia,
        "ref": fatura.nome, "origem": fatura.nome, "devolucao_de_id": fatura.id, "devolucao_motivo": motivo,
        "finalidade_nfe": 4, "chave_referenciada": chave, "valor_total": total,
        "informacao_complementar": infcpl, "entrada_nota_id": getattr(fatura, "entrada_nota_id", None),
        "narracao": f"{ROTULO[modo]} da fatura {fatura.nome or ''}. Motivo: {motivo}".strip(),
        **frete_vals})
    dev.write({"linha_ids": [("create", ln) for ln in [*produtos, contra, *impostos]]})
    dev = env["fin.movimento"].browse([dev.id])
    if modo == "venda":
        F._cmv(env, dev, list(env["fin.movimento_linha"].search(
            Filter.and_(Filter.eq("movimento_id", dev.id), Filter.eq("tipo_linha", "produto")), order="sequencia", limit=5000)))
    abatido = _parcelas(env, dev, fatura, total, dia)
    dev = F.lancar(env, dev)                                  # lança e mexe no estoque físico (ver ``estoque``)
    _abater_titulos_da_original(env, fatura, abatido, dev=dev)
    if modo == "venda":
        from ..mooduo_financeiro import lancamentos_auto as L

        L.lancar_estorno_impostos_devolucao(env, dev, fatura)
        _debito_da_comissao(env, dev, fatura)
    try:
        from . import nfe_devolucao as ND
        with env.conn.transaction():
            ND.preparar_rascunho(env, dev.id)
    except Exception as exc:  # noqa: BLE001
        log.warning("NF-e de devolução em rascunho não foi gerada: %s", exc)
        # a fatura da devolução já está lançada; a nota pode ser gerada depois pelo botão Emitir / preparar
        dev = env["fin.movimento"].browse([dev.id])
        if not getattr(dev, "emitido_id", None):
            log.info("devolução %s sem rascunho de NF-e (%s)", dev.nome, exc)
    return env["fin.movimento"].browse([dev.id])


def estornar_devolucao(env, dev_id, justificativa: str | None = None):
    """Desfaz a devolução: contabilidade e estoque pelo estorno do documento, os títulos da original voltam a abrir."""
    dev = env["fin.movimento"].browse([dev_id])
    if not dev or dev.tipo not in TIPO_DEVOLUCAO.values() or not dev.devolucao_de_id:
        raise DevolucaoErro("Devolução não encontrada.")
    if dev.estornado:
        raise DevolucaoErro("Esta devolução já foi estornada.")
    original = env["fin.movimento"].browse([dev.devolucao_de_id])
    debito = next(iter(env["fin.movimento"].search(Filter.eq("ref", _referencia_debito(dev.id)), limit=1)), None)
    if debito and debito.estado == "lancado" and not debito.estornado and any(
            _d(p.pago) > 0 for p in env["fin.parcela"].search(Filter.eq("movimento_id", debito.id), limit=50)):
        raise DevolucaoErro("O débito de comissão desta devolução já foi descontado ou recebido do vendedor. "
                            "Estorne a fatura de comissão ou o recebimento antes.")
    parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", dev.id), limit=500))
    compensado = sum((_d(p.pago) for p in parcelas if p.situacao == "paga"), ZERO)
    if any(_d(p.pago) > 0 and p.situacao != "paga" for p in parcelas):
        raise DevolucaoErro("Já há pagamento ou devolução do dinheiro desta devolução. Estorne o pagamento antes.")
    # o que a devolução abateu com rastro (fin.parcela_baixa) volta pelo estorno do documento; só o abatimento antigo,
    # sem rastro, ainda é reaberto pela regra de antes (do mais novo ao mais antigo)
    rastreado = ZERO
    if original:
        ids_original = {p.id for p in env["fin.parcela"].search(Filter.eq("movimento_id", original.id), limit=500)}
        rastreado = sum((_d(b.valor) for b in F._baixas_do_pagamento(env, dev.id) if b.parcela_id in ids_original), ZERO)
    compensado = max(compensado - rastreado, ZERO)
    rev = F.estornar_movimento(env, dev, **({"justificativa": justificativa} if justificativa else {}))
    for p in parcelas:
        p.write({"situacao": "cancelada"})
    if debito and debito.estado == "lancado" and not debito.estornado:
        for p in env["fin.parcela"].search(Filter.eq("movimento_id", debito.id), limit=50):
            p.write({"situacao": "cancelada"})
        F.estornar_movimento(env, debito)               # o débito do vendedor some com a devolução
    if rev:
        for x in env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", rev.id), Filter.eq("tipo_linha", "comissao")), limit=50):
            x.write({"comissao_fatura_id": rev.id})     # o estorno devolve a provisão à venda; não é comissão a pagar
        for p in env["fin.parcela"].search(Filter.eq("movimento_id", rev.id), limit=500):
            p.write({"situacao": "cancelada"})          # o documento do estorno não gera título novo
    if original and compensado > 0:                     # reabre, do mais novo ao mais antigo, o que a devolução tinha abatido
        ps = [p for p in env["fin.parcela"].search(Filter.eq("movimento_id", original.id), limit=500) if _d(p.pago) > 0]
        ps.sort(key=lambda p: (str(p.vencimento), p.numero or 0), reverse=True)
        sobra = compensado
        for p in ps:
            if sobra <= 0:
                break
            tira = min(_d(p.pago), sobra)
            p.write({"pago": _d(p.pago) - tira, "situacao": "aberta"})
            sobra -= tira
    from ..mooduo_financeiro import lancamentos_auto as L

    L.estornar(env, L.referencia("devolucao_impostos", dev.id))
    return rev
