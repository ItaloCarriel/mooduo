"""Limite de desconto por usuário.

O cadastro do usuário pode definir o maior desconto (em %) que ele pode
conceder. Vazio = sem limite; administrador e usuário de sistema (seed,
relay, testes sem ``user_id``) também não têm limite.

A trava vale para o desconto **efetivo** da linha: desconto do item e
desconto do pedido/total juntos (10% + 10% = 19% de desconto dado).
Desconto que já existia não é bloqueado ao consultar nem ao salvar outra
coisa — só ao aplicar ou aumentar além do limite (``anterior``).
"""

from __future__ import annotations

from decimal import Decimal


def _d(v) -> Decimal:
    return Decimal(str(v if v not in (None, "") else 0))


def limite_desconto(env) -> Decimal | None:
    """Limite (%) do usuário logado, ou ``None`` quando ele não tem limite."""
    if env.user_id is None:
        return None
    row = env.conn.execute(
        "SELECT is_admin, desconto_maximo_percentual FROM core_user WHERE id=%s AND ativo",
        (env.user_id,)).fetchone()
    if not row or row[0] or row[1] is None:
        return None
    return Decimal(str(row[1]))


def desconto_efetivo(desc_item, desc_pedido) -> Decimal:
    """Desconto do item e do pedido/total juntos, em % da linha."""
    um = Decimal("1")
    d = um - (um - _d(desc_item) / Decimal("100")) * (um - _d(desc_pedido) / Decimal("100"))
    return d * Decimal("100")


def _pct_br(v: Decimal) -> str:
    texto = f"{v.normalize():f}".replace(".", ",")
    return texto


def checar_limite_desconto(env, percentual, *, anterior=None) -> None:
    """Recusa desconto acima do limite do usuário.

    ``anterior`` é o desconto efetivo que já estava gravado: manter ou
    reduzir um desconto antigo acima do limite continua permitido; só
    aplicar/aumentar além do limite é recusado.
    """
    limite = limite_desconto(env)
    if limite is None:
        return
    pct = _d(percentual)
    if pct <= limite:
        return
    if anterior is not None and pct <= _d(anterior):
        return
    raise ValueError(
        f"Desconto de {_pct_br(pct.quantize(Decimal('0.01')))}% passa do seu limite de "
        f"{_pct_br(limite)}%. Aplique no máximo {_pct_br(limite)}% ou peça a um administrador.")
