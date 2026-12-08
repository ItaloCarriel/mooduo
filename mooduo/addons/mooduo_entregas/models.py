"""Regra de gravação do app Entregas (carregada só com o módulo instalado; o instalador importa ``models``).

Com o app ligado para a empresa, mudar o entregue/recebido de um item do carrinho exige o acesso ao app, venha a mudança
da janela de registro, do "Marcar tudo" ou do formulário genérico do carrinho. A criação do item (o pedido confirmado
abre o carrinho com zero feito) não passa por aqui, então confirmar venda ou compra continua igual para todos. Diminuir o
que já foi registrado é desfazer: fica com o Administrador, como cancelar e reabrir.
"""

from __future__ import annotations

from decimal import Decimal

from ..mooduo_fatura.models import CarrinhoItem


def _registrar_exige_o_app(model, vals, rec):
    if rec is None or "quantidade_feita" not in vals:
        return vals
    novo, antes = Decimal(str(vals["quantidade_feita"] or 0)), Decimal(str(rec.quantidade_feita or 0))
    if novo != antes:
        from .acesso import conferir

        # diminuir o que já foi registrado desfaz a entrega (e reabre o concluído): só o Administrador
        conferir(model.env, "registrar" if novo > antes else "reabrir")
    return vals


if _registrar_exige_o_app not in CarrinhoItem._vals_hooks:
    CarrinhoItem._vals_hooks.append(_registrar_exige_o_app)
