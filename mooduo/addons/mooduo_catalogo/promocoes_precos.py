"""Regra única de convivência do preço por produto e campanhas novas."""
from decimal import Decimal

from .promocoes import decimal


def preco_legado(preco_canal, cadastro: dict, dia):
    """Retorna (preço, oferta legada efetiva).

    A tabela do canal / preço de venda positivo continua sendo o ponto de
    partida. Se a oferta antiga (datas inclusivas) reduz esse preço, prevalece
    e não acumula nova campanha. Oferta inválida nunca torna um produto de
    preço-base zero vendável. Uma tabela mais barata não é elevada.
    """
    base = decimal(preco_canal)
    if base <= 0:
        return base, False
    oferta = decimal(cadastro.get("preco_promocao") or 0)
    ini, fim = cadastro.get("promocao_inicio"), cadastro.get("promocao_fim")
    ativa = cadastro.get("em_promocao") and (ini is None or ini <= dia) and (fim is None or dia <= fim)
    return (oferta, True) if ativa and Decimal(0) < oferta < base else (base, False)
