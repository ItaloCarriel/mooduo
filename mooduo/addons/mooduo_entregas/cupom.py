"""Cupom de desconto do fechamento da compra.

O cupom vale sobre as mercadorias depois dos descontos dos itens e do pedido.
O valor concedido fica gravado no pedido (``cupom_codigo`` +
``cupom_desconto_valor``) e entra na fatura como desconto efetivo das linhas,
pelo caminho normal de venda. Preço nunca vem da tela: o desconto é sempre
recalculado no servidor a partir do cupom cadastrado pelo administrador.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from ...orm import Filter
from .models import normalizar_codigo_cupom

CENT = Decimal("0.01")


class CupomErro(RuntimeError):
    """Texto pronto para o cliente/operador."""


def _d(valor) -> Decimal:
    return Decimal(str(valor or 0))


def _brl(valor: Decimal) -> str:
    texto = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def base_mercadorias(env, pedido) -> Decimal:
    """Mercadorias depois dos descontos de item/pedido, antes do cupom."""
    subtotal = _d(getattr(pedido, "subtotal", None))
    desconto = _d(getattr(pedido, "desconto_valor", None))
    cupom_atual = _d(getattr(pedido, "cupom_desconto_valor", None))
    return max(subtotal - desconto + cupom_atual, Decimal("0"))


def buscar(env, company_id, codigo: str):
    codigo = normalizar_codigo_cupom(codigo)
    if not codigo or "entrega.cupom" not in env:
        return None
    return env["entrega.cupom"].search(Filter.and_(
        Filter.eq("company_id", company_id), Filter.eq("codigo", codigo),
        Filter.eq("ativo", True)), limit=1) or None


def usos(env, cupom, *, exceto_pedido_id=None) -> int:
    """Pedidos confirmados/faturados que já usaram o cupom (rascunho não consome)."""
    total = 0
    for pedido in env["venda.pedido"].search(Filter.and_(
            Filter.eq("company_id", cupom.company_id),
            Filter.eq("cupom_codigo", cupom.codigo))):
        if exceto_pedido_id and pedido.id == exceto_pedido_id:
            continue
        if pedido.estado in ("confirmado", "faturado"):
            total += 1
    return total


def _validar(env, pedido, cupom, *, hoje: date | None = None) -> Decimal:
    """Confere validade/mínimo/limite e devolve o desconto em reais."""
    hoje = hoje or date.today()
    if cupom.validade_inicio and hoje < cupom.validade_inicio:
        raise CupomErro(f"O cupom {cupom.codigo} só vale a partir de "
                        f"{cupom.validade_inicio.strftime('%d/%m/%Y')}.")
    if cupom.validade_fim and hoje > cupom.validade_fim:
        raise CupomErro(f"O cupom {cupom.codigo} venceu em "
                        f"{cupom.validade_fim.strftime('%d/%m/%Y')}.")
    base = base_mercadorias(env, pedido)
    if base <= 0:
        raise CupomErro("Adicione itens à compra antes de aplicar o cupom.")
    minimo = _d(cupom.valor_minimo)
    if minimo > 0 and base < minimo:
        raise CupomErro(f"O cupom {cupom.codigo} vale em compras a partir de {_brl(minimo)} "
                        f"em mercadorias. Faltam {_brl(minimo - base)}.")
    limite = int(cupom.limite_usos or 0)
    if limite > 0 and usos(env, cupom, exceto_pedido_id=pedido.id) >= limite:
        raise CupomErro(f"O cupom {cupom.codigo} já atingiu o limite de usos.")
    if cupom.tipo == "percentual":
        desconto = (base * _d(cupom.valor) / Decimal("100")).quantize(CENT, ROUND_HALF_UP)
    else:
        desconto = _d(cupom.valor).quantize(CENT, ROUND_HALF_UP)
    return min(desconto, base)


def _conferir_limite_do_operador(env, pedido, desconto_cupom: Decimal) -> None:
    """Respeita o limite de desconto do usuário (cadastro do usuário).

    Usa o validador central do core: sem limite definido, ou admin, nada
    muda. Com limite, o desconto efetivo total (itens + pedido + cupom)
    não pode passar do percentual do operador.
    """
    from ..mooduo_core.desconto import limite_desconto

    limite = limite_desconto(env)
    if limite is None:
        return
    subtotal = _d(getattr(pedido, "subtotal", None))
    if subtotal <= 0:
        return
    desconto_total = _d(getattr(pedido, "desconto_valor", None)) \
        - _d(getattr(pedido, "cupom_desconto_valor", None)) + desconto_cupom
    efetivo = desconto_total / subtotal * Decimal("100")
    if efetivo > limite:
        raise CupomErro(
            f"Com o cupom, o desconto chega a {efetivo:.1f}% e passa do seu limite de "
            f"{limite:.0f}%. Peça a um administrador ou use um cupom menor.".replace(".", ","))


def _gravar_snapshot(pedido, vals):
    from ...orm.operacoes import modo_lab

    if modo_lab(pedido.env.conn):
        from ...orm.cupom_pedido_lab import origem_servico

        with origem_servico(pedido, vals):
            pedido.write(vals)
        return
    pedido.write(vals)


def aplicar(env, pedido, codigo: str) -> dict:
    """Aplica o cupom ao pedido em rascunho e grava o snapshot do desconto."""
    if pedido.estado != "rascunho":
        raise CupomErro("O pedido já foi confirmado; o cupom não muda mais no fechamento.")
    cupom = buscar(env, pedido.company_id, codigo)
    if cupom is None:
        raise CupomErro("Cupom não encontrado ou inativo. Confira o código e tente de novo.")
    desconto = _validar(env, pedido, cupom)
    _conferir_limite_do_operador(env, pedido, desconto)
    _gravar_snapshot(pedido, {"cupom_codigo": cupom.codigo, "cupom_desconto_valor": desconto})
    return {"codigo": cupom.codigo, "descricao": cupom.descricao or "",
            "desconto": desconto,
            "mensagem": f"Cupom {cupom.codigo} aplicado: {_brl(desconto)} de desconto."}


def remover(env, pedido) -> dict:
    if pedido.estado != "rascunho":
        raise CupomErro("O pedido já foi confirmado; o cupom não muda mais no fechamento.")
    codigo = getattr(pedido, "cupom_codigo", None) or ""
    _gravar_snapshot(pedido, {"cupom_codigo": None, "cupom_desconto_valor": None})
    return {"codigo": codigo, "desconto": Decimal("0"),
            "mensagem": f"Cupom {codigo} removido." if codigo else "Nenhum cupom aplicado."}


def recalcular(env, pedido, *, exigir_valido: bool = False) -> dict | None:
    """Reconfere o cupom já aplicado (itens podem ter mudado depois de aplicar).

    Atualiza o snapshot do desconto. Se o cupom não vale mais: com
    ``exigir_valido`` (finalizar) levanta erro claro; sem, remove o cupom e
    devolve a mensagem para a tela avisar — nunca cobra a mais em silêncio
    nem mantém desconto indevido.
    """
    codigo = getattr(pedido, "cupom_codigo", None)
    if not codigo or pedido.estado != "rascunho":
        return None
    cupom = buscar(env, pedido.company_id, codigo)
    try:
        if cupom is None:
            raise CupomErro(f"O cupom {codigo} não está mais disponível.")
        desconto = _validar(env, pedido, cupom)
        _conferir_limite_do_operador(env, pedido, desconto)
    except CupomErro:
        if exigir_valido:
            raise
        _gravar_snapshot(pedido, {"cupom_codigo": None, "cupom_desconto_valor": None})
        return {"codigo": codigo, "desconto": Decimal("0"), "removido": True,
                "mensagem": f"O cupom {codigo} não vale mais para esta compra e foi removido."}
    if desconto != _d(getattr(pedido, "cupom_desconto_valor", None)):
        _gravar_snapshot(pedido, {"cupom_desconto_valor": desconto})
    return {"codigo": cupom.codigo, "descricao": cupom.descricao or "",
            "desconto": desconto,
            "mensagem": f"Cupom {cupom.codigo} aplicado: {_brl(desconto)} de desconto."}
