"""Pizza: preço por tamanho e meio a meio (dois sabores).

Um sabor é um item do cardápio com ``pizza=True``. O preço de cada sabor no tamanho pedido vem de
``rest.item_tamanho``; sem tamanho cadastrado, vale o preço base do item.

Meio a meio: os dois sabores precisam aceitar meio a meio e ser do mesmo tamanho. O preço sai da regra
``regra_meio`` do sabor principal (o primeiro escolhido): ``maior`` cobra o sabor mais caro,
``media`` cobra a média dos dois, arredondada em centavos.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .servico import RestauranteErro

MAX_SABORES = 2
CENTAVO = Decimal("0.01")


def _dec(valor) -> Decimal:
    return Decimal(str(valor or 0))


def _tamanhos(item) -> list:
    """Registros dos tamanhos do item (o campo One2many devolve só os ids)."""
    ids = list(item.tamanho_ids or [])
    return list(item.env["rest.item_tamanho"].browse(ids)) if ids else []


def preco_do_sabor(item, tamanho: str | None) -> Decimal:
    """Preço do sabor no tamanho pedido. Sem tamanho, o preço base."""
    if not tamanho:
        if item.tamanho_ids:
            raise RestauranteErro(f"Escolha o tamanho de {item.nome}.")
        return _dec(item.preco)
    for t in _tamanhos(item):
        if t.nome == tamanho:
            return _dec(t.preco)
    raise RestauranteErro(f"{item.nome} não tem o tamanho {tamanho}.")


def preco_pizza(sabores: list, tamanho: str | None = None) -> Decimal:
    """Preço de uma pizza com um ou dois sabores no tamanho escolhido."""
    if not sabores:
        raise RestauranteErro("Escolha pelo menos um sabor.")
    if len(sabores) > MAX_SABORES:
        raise RestauranteErro(f"A pizza aceita no máximo {MAX_SABORES} sabores.")
    if any(not s.pizza for s in sabores):
        raise RestauranteErro("Só sabor de pizza pode entrar na pizza.")
    if len(sabores) == 1:
        return preco_do_sabor(sabores[0], tamanho)
    if any(not s.meio_a_meio for s in sabores):
        raise RestauranteErro("Um dos sabores não aceita meio a meio.")
    precos = [preco_do_sabor(s, tamanho) for s in sabores]
    if sabores[0].regra_meio == "media":
        return (sum(precos, Decimal("0")) / len(precos)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    return max(precos)


def tamanhos_do_item(item) -> list[dict]:
    """Tamanhos para o cardápio: nome e preço, na ordem cadastrada."""
    return [{"nome": t.nome, "preco": float(_dec(t.preco))} for t in _tamanhos(item)]
