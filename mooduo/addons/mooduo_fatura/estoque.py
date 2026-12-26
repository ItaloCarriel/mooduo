"""Estoque físico das faturas: o que a fatura de venda baixa, o que a devolução devolve e o que o estorno desfaz.

O livro é o mesmo de sempre (``estoque.movimento``, custo médio móvel). A fatura lança a contabilidade (receita, CMV); aqui
o saldo físico acompanha, uma vez só por documento (``origem`` + ``origem_id``):

* fatura de cliente lançada — saída pelo custo médio (``fatura_venda``);
* fatura de fornecedor avulsa (pedido de compra sem NF-e de entrada) — entrada pelo preço líquido (``fatura_compra``);
  a que nasce da NF-e já deu entrada pela própria nota;
* devolução de venda — entrada pelo custo da venda original (``devolucao_venda``);
* devolução de compra — saída pelo custo médio (``devolucao_compra``);
* estorno de qualquer um desses — o movimento inverso (``<origem>_estorno``, amarrado por ``estornado_de``).

Produto que controla lote (medicamento, vacina): a baixa sai do lote que vence primeiro (FEFO), repartindo entre lotes quando
um só não basta; a devolução de venda volta ao lote de onde saiu; a devolução de compra sai do lote recebido na nota; o
estorno repete lote e validade. Sem lote de origem conhecido a entrada não é inventada: fica anotado no log.

Não duplica quem já baixa por conta própria: fatura da ordem de serviço (``svc.ordem.movimento_id``) e da venda do PDV
(``pos.venda.movimento_id``) ficam de fora. Item de tipo sem estoque (serviço, uso e consumo) também.
"""

from __future__ import annotations

import logging
from decimal import ROUND_HALF_UP, Decimal

from mooduo import clock
from mooduo.orm import Filter

from ..mooduo_financeiro import regras_contabeis as regras
from ..mooduo_financeiro.custo import custo_medio

log = logging.getLogger("mooduo.fatura.estoque")

ZERO = Decimal("0")
SEIS = Decimal("0.000001")

ORIGEM_VENDA = "fatura_venda"
ORIGEM_COMPRA = "fatura_compra"
ORIGEM_DEV_VENDA = "devolucao_venda"
ORIGEM_DEV_COMPRA = "devolucao_compra"
ORIGENS = (ORIGEM_VENDA, ORIGEM_COMPRA, ORIGEM_DEV_VENDA, ORIGEM_DEV_COMPRA)
SUFIXO_ESTORNO = "_estorno"
ORIGEM_MANUAL = "ESTOQUE:"               # fatura de fornecedor criada pela entrada manual por compra (``ESTOQUE:<movimento>``)


def _d(v) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:  # noqa: BLE001
        return ZERO


def _qtd_fisica(env, mov, ln) -> Decimal:
    """Quantidade no livro de estoque: a da fatura vezes a embalagem da NF-e de entrada, quando houver."""
    q = _d(ln.quantidade)
    if q <= 0 or not mov or getattr(mov, 'tipo', None) != 'devolucao_compra' or 'entrada.nota' not in env:
        return q
    fatura = env['fin.movimento'].browse([mov.devolucao_de_id]) if mov.devolucao_de_id else None
    if not fatura:
        return q
    nota = None
    nid = getattr(fatura, 'entrada_nota_id', None)
    if nid:
        nota = env['entrada.nota'].browse([nid])
    if not nota:
        achadas = env['entrada.nota'].search(Filter.eq('movimento_id', fatura.id), limit=1)
        nota = achadas[0] if achadas else None
    if not nota:
        return q
    itens = [i for i in env['entrada.item'].search(Filter.eq('nota_id', nota.id), limit=500)
             if i.produto_id == ln.produto_id]
    if not itens:
        return q
    it = itens[0]
    if (it.conversao or '') == 'multiplicar' and _d(it.qtd_embalagem) > 0:
        return (q * _d(it.qtd_embalagem))
    return q


def _tem_estoque(env) -> bool:
    return "estoque.movimento" in env and "estoque.ponto" in env


def baixado_por_outro_modulo(env, mov) -> str | None:
    """Quem já mexe no estoque dessa fatura: a ordem de serviço ou a venda do PDV. Nada se a fatura é avulsa.

    O vínculo (``svc.ordem.movimento_id``, ``pos.venda.movimento_id``) só é gravado depois de lançar; por isso a fatura
    também é reconhecida pela origem que o módulo dá a ela: o número da OS ou "PDV <número>"."""
    origem = (mov.origem or "").strip()
    if "svc.ordem" in env:
        achou = Filter.eq("movimento_id", mov.id)
        if origem:
            achou = Filter.or_(achou, Filter.eq("nome", origem))
        if env["svc.ordem"].search_count(achou):
            return "ordem_servico"
    if "pos.venda" in env:
        if "movimento_id" in type(env["pos.venda"])._fields and env["pos.venda"].search_count(Filter.eq("movimento_id", mov.id)):
            return "pdv"
        if origem.startswith("PDV "):
            return "pdv"
    return None


def _linhas_fisicas(env, mov) -> list:
    """Itens da fatura que mexem no saldo: produto com quantidade, de tipo que tem estoque."""
    out = []
    for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id), order="sequencia, id", limit=5000):
        if (ln.tipo_linha or "produto") != "produto" or not ln.produto_id or _d(ln.quantidade) <= 0:
            continue
        if regras.tipo_sem_estoque(env, ln.produto_id):
            continue
        out.append(ln)
    return out


def _ja_lancado(env, origem: str, origem_id) -> bool:
    return env["estoque.movimento"].search_count(Filter.and_(
        Filter.eq("origem", origem), Filter.eq("origem_id", origem_id))) > 0


def _controla_lote(env, produto_id) -> bool:
    prod = env["core.produto"].browse([produto_id]) if produto_id else None
    return bool(prod and getattr(prod, "controla_lote", False))


def _repartir(lotes: list[dict], quantidade: Decimal) -> tuple[list[tuple[dict, Decimal]], Decimal]:
    """Reparte ``quantidade`` pelos lotes, na ordem recebida, até o saldo de cada um. Devolve (partes, sobra)."""
    partes, falta = [], quantidade
    for lote in lotes:
        if falta <= 0:
            break
        tira = min(_d(lote.get("saldo")), falta)
        if tira > 0:
            partes.append((lote, tira))
            falta -= tira
    return partes, falta


def _lotes_fefo(env, produto_id, ponto_id) -> list[dict]:
    from ..mooduo_entrada.lotes import saldo_por_lote

    return saldo_por_lote(env, produto_id, ponto_id)


def _lotes_da_baixa(env, fatura_id, produto_id) -> list[dict]:
    """Lotes de onde a fatura de venda tirou o produto, com o que ainda dá para devolver a cada um."""
    if not fatura_id:
        return []
    saiu: dict = {}
    for m in env["estoque.movimento"].search(Filter.and_(
            Filter.eq("origem", ORIGEM_VENDA), Filter.eq("origem_id", fatura_id), Filter.eq("produto_id", produto_id)),
            order="criado_em, id", limit=1000):
        if m.lote:
            chave = (m.lote, m.validade, m.fabricacao)
            saiu[chave] = saiu.get(chave, ZERO) + abs(_d(m.quantidade))
    if not saiu:
        return []
    devs = [d.id for d in env["fin.movimento"].search(Filter.eq("devolucao_de_id", fatura_id), limit=5000)]
    docs = devs + [r.id for r in env["fin.movimento"].search(Filter.in_("estorno_de", devs), limit=5000)] if devs else []
    voltou: dict = {}
    if docs:
        for m in env["estoque.movimento"].search(Filter.and_(
                Filter.in_("origem", [ORIGEM_DEV_VENDA, ORIGEM_DEV_VENDA + SUFIXO_ESTORNO]), Filter.in_("origem_id", docs),
                Filter.eq("produto_id", produto_id)), limit=5000):
            if m.lote:
                chave = (m.lote, m.validade, m.fabricacao)
                voltou[chave] = voltou.get(chave, ZERO) + _d(m.quantidade)
    return [{"lote": k[0], "validade": k[1], "fabricacao": k[2], "saldo": v - voltou.get(k, ZERO)} for k, v in saiu.items()
            if v - voltou.get(k, ZERO) > 0]


def _lotes_da_compra(env, fatura, produto_id, ponto_id) -> list[dict]:
    """Lotes que a NF-e da compra trouxe, limitados ao que ainda há em cada um (não se devolve o que já saiu)."""
    pedido = env["compra.pedido"].browse([fatura.compra_id]) if fatura.compra_id else None
    chave = pedido.chave if pedido else None
    if not chave:
        return []
    veio: dict = {}
    for m in env["estoque.movimento"].search(Filter.and_(
            Filter.eq("chave", chave), Filter.eq("origem", "nfe_entrada"), Filter.eq("produto_id", produto_id)),
            order="validade, id", limit=1000):
        if m.lote:
            k = (m.lote, m.validade, m.fabricacao)
            veio[k] = veio.get(k, ZERO) + _d(m.quantidade)
    em_estoque = {x["lote"]: _d(x["saldo"]) for x in _lotes_fefo(env, produto_id, ponto_id)}
    ja: dict = {}
    devs = [d.id for d in env["fin.movimento"].search(Filter.eq("devolucao_de_id", fatura.id), limit=5000)]
    if devs:
        for m in env["estoque.movimento"].search(Filter.and_(
                Filter.eq("origem", ORIGEM_DEV_COMPRA), Filter.in_("origem_id", devs), Filter.eq("produto_id", produto_id)),
                limit=5000):
            if m.lote:
                ja[m.lote] = ja.get(m.lote, ZERO) + abs(_d(m.quantidade))
    out = []
    for (lote, validade, fab), qtd in veio.items():
        saldo = min(qtd - ja.get(lote, ZERO), em_estoque.get(lote, ZERO))
        if saldo > 0:
            out.append({"lote": lote, "validade": validade, "fabricacao": fab, "saldo": saldo})
    return sorted(out, key=lambda x: (str(x["validade"] or "9999"), x["lote"]))


def _partes_por_lote(env, mov, ln, sinal, origem, ponto) -> list[dict] | None:
    """Como o produto com controle de lote se reparte: [{lote, validade, fabricacao, quantidade}]. ``None``: sem lote conhecido."""
    qtd = _qtd_fisica(env, mov, ln)
    if origem == ORIGEM_DEV_VENDA:
        lotes = _lotes_da_baixa(env, mov.devolucao_de_id, ln.produto_id)
    elif origem == ORIGEM_DEV_COMPRA:
        fatura = env["fin.movimento"].browse([mov.devolucao_de_id])
        vistos, lotes = set(), []
        for x in _lotes_da_compra(env, fatura, ln.produto_id, ponto.id) + _lotes_fefo(env, ln.produto_id, ponto.id):
            if x["lote"] not in vistos:                                 # o lote da nota primeiro; o mesmo lote não conta duas vezes
                vistos.add(x["lote"])
                lotes.append(x)
    elif sinal < 0:
        lotes = _lotes_fefo(env, ln.produto_id, ponto.id)               # FEFO: vence primeiro, sai primeiro
    else:
        return None                                                      # entrada de compra avulsa: a nota é quem traz o lote
    partes, sobra = _repartir(lotes, qtd)
    if sinal > 0 and (sobra > 0 or not partes):
        return None
    out = [{"lote": x["lote"], "validade": x.get("validade"), "fabricacao": x.get("fabricacao"), "quantidade": q}
           for x, q in partes]
    if sobra > 0:                                                        # saída além dos lotes: o resto fica sem lote
        out.append({"lote": None, "validade": None, "fabricacao": None, "quantidade": sobra})
    return out


def _criar(env, mov, sinal: int, origem: str, custos: dict | None = None) -> int:
    """Um movimento por linha de produto (por lote, se o produto controla lote). ``sinal`` -1 saída, +1 entrada."""
    from ..mooduo_entrada.importacao import ponto_padrao

    if _ja_lancado(env, origem, mov.id):
        return 0
    linhas = _linhas_fisicas(env, mov)
    if not linhas:
        return 0
    ponto = ponto_padrao(env)
    agora = clock.now()
    movs, n = [], 0
    for ln in linhas:
        custo = (custos or {}).get(ln.produto_id)
        if custo is None:
            custo = custo_medio(env, ln.produto_id)
        base = {
            "ponto_id": ponto.id, "produto_id": ln.produto_id, "tipo": "entrada" if sinal > 0 else "saida",
            "origem": origem, "origem_id": mov.id,
            "custo_unitario": custo.quantize(SEIS, ROUND_HALF_UP) if custo and custo > 0 else None,
            "parceiro_id": mov.parceiro_id, "motivo": {ORIGEM_VENDA: "venda", ORIGEM_COMPRA: "compra"}.get(origem, "devolucao"),
            "criado_em": agora}
        if not _controla_lote(env, ln.produto_id):
            movs.append({**base, "quantidade": _qtd_fisica(env, mov, ln) * sinal})
            continue
        partes = _partes_por_lote(env, mov, ln, sinal, origem, ponto)
        if partes is None:
            log.warning("fatura %s: %s controla lote e não há lote de origem; saldo físico não movimentado", mov.id, ln.produto_id)
            continue
        for p in partes:                                  # um a um: o saldo do lote lido na próxima linha já conta o anterior
            env["estoque.movimento"]._registrar_movimento({**base, "quantidade": p["quantidade"] * sinal, "lote": p["lote"],
                                             "validade": p["validade"], "fabricacao": p["fabricacao"]})
            n += 1
    if movs:
        env["estoque.movimento"]._registrar_lote(movs)
    return n + len(movs)


def custo_da_venda(env, fatura_id, produto_id) -> Decimal | None:
    """Custo unitário que a fatura de venda usou na baixa do produto (para a devolução voltar pelo mesmo custo)."""
    if not fatura_id or not _tem_estoque(env):
        return None
    for m in env["estoque.movimento"].search(Filter.and_(
            Filter.eq("origem", ORIGEM_VENDA), Filter.eq("origem_id", fatura_id), Filter.eq("produto_id", produto_id)), limit=1):
        if m.custo_unitario is not None and _d(m.custo_unitario) > 0:
            return _d(m.custo_unitario)
    return None


def _custos_da_compra(env, mov) -> dict:
    """Custo unitário de cada produto da fatura de fornecedor: valor líquido da linha dividido pela quantidade."""
    out = {}
    for ln in _linhas_fisicas(env, mov):
        valor = _d(ln.debito) or _d(ln.credito)
        if valor > 0:
            out[ln.produto_id] = valor / _d(ln.quantidade)
    return out


def _custos_da_devolucao(env, mov) -> dict:
    return {ln.produto_id: custo_da_venda(env, mov.devolucao_de_id, ln.produto_id)
            for ln in _linhas_fisicas(env, mov)} if getattr(mov, "devolucao_de_id", None) else {}


def desfazer(env, mov) -> int:
    """Estorno de uma fatura: devolve ao livro o inverso do que o documento original movimentou (uma vez só por movimento)."""
    n = 0
    for orig in env["estoque.movimento"].search(Filter.and_(
            Filter.in_("origem", list(ORIGENS)), Filter.eq("origem_id", mov.estorno_de)), limit=10000):
        if env["estoque.movimento"].search_count(Filter.eq("estornado_de", orig.id)):
            continue
        env["estoque.movimento"]._registrar_movimento({
            "ponto_id": orig.ponto_id, "produto_id": orig.produto_id, "tipo": "estorno",
            "quantidade": -_d(orig.quantidade), "custo_unitario": orig.custo_unitario,
            "lote": orig.lote, "fabricacao": orig.fabricacao, "validade": orig.validade,
            "origem": f"{orig.origem}{SUFIXO_ESTORNO}", "origem_id": mov.id, "estornado_de": orig.id,
            "parceiro_id": orig.parceiro_id, "motivo": "estorno", "criado_em": clock.now()})
        n += 1
    return n


def acompanhar(env, mov) -> int:
    """Chamado ao lançar o documento: ajusta o saldo físico conforme o tipo. Devolve quantos movimentos criou."""
    if not _tem_estoque(env):
        return 0
    if mov.estorno_de:
        return desfazer(env, mov)
    devolucao = bool(getattr(mov, "devolucao_de_id", None))
    if mov.tipo == "venda":
        if baixado_por_outro_modulo(env, mov):
            return 0
        return _criar(env, mov, -1, ORIGEM_VENDA)
    if mov.tipo == "compra":
        pedido = env["compra.pedido"].browse([mov.compra_id]) if mov.compra_id else None
        if pedido and pedido.nota_entrada_id:
            return 0                                     # a NF-e de entrada já deu entrada no estoque
        if (mov.origem or "").startswith(ORIGEM_MANUAL):
            return 0                                     # nasceu da entrada manual do Estoque, que já deu a entrada
        return _criar(env, mov, +1, ORIGEM_COMPRA, _custos_da_compra(env, mov))
    if mov.tipo == "devolucao_venda" and devolucao:
        return _criar(env, mov, +1, ORIGEM_DEV_VENDA, _custos_da_devolucao(env, mov))
    if mov.tipo == "devolucao_compra" and devolucao:
        return _criar(env, mov, -1, ORIGEM_DEV_COMPRA)
    return 0
