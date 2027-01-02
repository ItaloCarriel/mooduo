"""Primeira fronteira de leitura de custo, somente no laboratório descartável.

O seletor de compra usa valor_compra, mas a requisição não pode escolher
arbitrariamente outro atributo nem filtrar pelo valor invisível. Isto não
concede o direito global de custo: os outros canais ainda não estão ligados.
"""
from mooduo.orm import AccessError
from mooduo.orm.domain import And, Cond, Not, Or, TrueNode
from mooduo.orm.operacoes import leitura_custo_seletor_no_lab
from mooduo.orm.politica_custo import Classe, classe_produto

PRECOS_VENDA = frozenset({"preco_base", "preco_atacado", "preco_prazo", "preco_caixa", "preco_revendedor"})
SUB_PRODUTO = frozenset({"categoria_id", "marca_id", "linha_id", "sublinha_id", "fabricante_id"})
BUSCA_PRODUTO = frozenset({"nome", "sku", "gtin"})
# Só domínios públicos nativos, mesmo para quem pode ler custo: contagens
# do seletor não distinguem registros compartilhados de outra origem.
DOMINIO_PRODUTO = BUSCA_PRODUTO | SUB_PRODUTO | {"id", "ativo", "company_id", "uom"}


def nativo(cls, campo):
    fld = cls._fields.get(campo)
    return bool(fld and not fld.custom and not fld.compute and fld.column)


def _negado():
    return AccessError("Você não tem permissão para consultar esse campo no seletor.")


def validar_preco(env, cls, preco):
    if not preco:
        return
    if cls._name != "core.produto" or not nativo(cls, preco):
        raise _negado()
    if preco in PRECOS_VENDA and classe_produto(preco) is Classe.COMUM:
        return
    if preco == "valor_compra" and leitura_custo_seletor_no_lab(env):
        return
    raise _negado()


def validar_sub(cls, sub):
    if sub and (sub not in SUB_PRODUTO or not nativo(cls, sub)):
        raise _negado()


def validar_facetas(cls, pares):
    for par in pares or ():
        campo, _, texto = (par or "").partition(":")
        if texto.strip() and (campo not in BUSCA_PRODUTO or not nativo(cls, campo)):
            raise _negado()


def validar_dominio(cls, no):
    if isinstance(no, TrueNode):
        return
    if isinstance(no, Cond) and no.field in DOMINIO_PRODUTO and nativo(cls, no.field):
        return
    if isinstance(no, (And, Or)):
        for filho in no.items:
            validar_dominio(cls, filho)
        return
    if isinstance(no, Not):
        validar_dominio(cls, no.item)
        return
    raise _negado()


def custo_da_origem_ativa(env, row):
    """Produto compartilhado não implica acesso econômico à empresa de origem."""
    return row.get("company_id") == env.company_id and env.company_id is not None
