"""Estoque físico das faturas: o que a fatura de venda baixa, o que a devolução devolve e o que o estorno desfaz.

O livro é o mesmo de sempre (``estoque.movimento``, custo médio móvel). A fatura lança a contabilidade (receita, CMV); aqui
o saldo físico acompanha, uma vez só por documento (``origem`` + ``origem_id``):

* fatura de cliente lançada — saída pelo custo médio (``fatura_venda``);
* fatura de fornecedor avulsa (pedido de compra sem NF-e de entrada) — entrada pelo preço líquido (``fatura_compra``);
  a que nasce da NF-e já deu entrada pela própria nota;
* devolução de venda — entrada pelo custo da venda original (``devolucao_venda``);
* devolução de compra — saída pelo custo médio (``devolucao_compra``);
* estorno de qualquer um desses — o movimento inverso (``<origem>_estorno``, amarrado por ``estornado_de``).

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


def _d(v) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:  # noqa: BLE001
        return ZERO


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


def _criar(env, mov, sinal: int, origem: str, custos: dict | None = None) -> int:
    """Um movimento por linha de produto. ``sinal`` -1 saída, +1 entrada. Devolve quantos criou."""
    from ..mooduo_entrada.importacao import ponto_padrao

    if _ja_lancado(env, origem, mov.id):
        return 0
    linhas = _linhas_fisicas(env, mov)
    if not linhas:
        return 0
    ponto = ponto_padrao(env)
    agora = clock.now()
    movs = []
    for ln in linhas:
        custo = (custos or {}).get(ln.produto_id)
        if custo is None:
            custo = custo_medio(env, ln.produto_id)
        movs.append({
            "ponto_id": ponto.id, "produto_id": ln.produto_id, "tipo": "entrada" if sinal > 0 else "saida",
            "quantidade": _d(ln.quantidade) * sinal, "origem": origem, "origem_id": mov.id,
            "custo_unitario": custo.quantize(SEIS, ROUND_HALF_UP) if custo and custo > 0 else None,
            "parceiro_id": mov.parceiro_id, "motivo": {ORIGEM_VENDA: "venda", ORIGEM_COMPRA: "compra"}.get(origem, "devolucao"),
            "criado_em": agora})
    env["estoque.movimento"].create_batch(movs)
    return len(movs)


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
        env["estoque.movimento"].create({
            "ponto_id": orig.ponto_id, "produto_id": orig.produto_id, "tipo": "estorno",
            "quantidade": -_d(orig.quantidade), "custo_unitario": orig.custo_unitario,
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
        return _criar(env, mov, +1, ORIGEM_COMPRA, _custos_da_compra(env, mov))
    if mov.tipo == "devolucao_venda" and devolucao:
        return _criar(env, mov, +1, ORIGEM_DEV_VENDA, _custos_da_devolucao(env, mov))
    if mov.tipo == "devolucao_compra" and devolucao:
        return _criar(env, mov, -1, ORIGEM_DEV_COMPRA)
    return 0
