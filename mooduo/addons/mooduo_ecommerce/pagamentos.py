"""Seleciona a forma cadastrada para esta empresa; o navegador não decide o provedor."""

from __future__ import annotations

import uuid

from . import configuracao, online


def _mercado():
    from . import mercadopago

    return mercadopago


def opcoes(env,total):
    return configuracao.pagamentos_disponiveis(env) + online.opcoes(env,total) + _mercado().opcoes(env,total)


def reservar(env,pid,total,forma):
    if forma["tipo"] == "infinitepay":
        online.reservar(env,pid,total)
    elif forma["tipo"] == "mercado_pago":
        _mercado().reservar(env,pid,total,forma["id"])


def situacao(env,pid):
    ch = online.para_pedido(env,pid)
    if ch:
        return {**ch,"provedor":"InfinitePay"}
    ch = _mercado().para_pedido(env,pid)
    if ch:
        return {**ch,"provedor":"Mercado Pago"}
    return None


def visitante(env,site,numero,chave):
    try:
        chave = uuid.UUID(chave)
    except (TypeError,ValueError,AttributeError):
        return None
    pedido = env.conn.execute("""SELECT id FROM ecommerce_pedido WHERE company_id=%s AND site_id=%s
        AND numero=%s AND chave=%s""",(env.company_id,site.id,numero,chave)).fetchone()
    if not pedido:
        return None
    ch = online.para_visitante(env,site,numero,str(chave))
    if ch:
        return {**ch,"provedor":"InfinitePay"}
    ch = _mercado().para_pedido(env,pedido[0])
    if ch:
        return {**ch,"provedor":"Mercado Pago"}
    return None
