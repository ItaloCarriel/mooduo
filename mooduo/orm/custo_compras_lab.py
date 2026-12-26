"""Projeção do pedido e item de compra, apenas recorte de laboratório.

Não altera as linhas do ORM usadas por cálculo, confirmação ou fatura.
List/form e painel específicos ainda precisam utilizar projeção própria.
"""
from .domain import Filter
from .env import AccessError
from .operacoes import leitura_economica_parcial_no_lab, modo_lab
from .politica_custo import VER_CUSTO

PEDIDO = "compra.pedido"
ITEM = "compra.item"
MODELOS = frozenset({PEDIDO, ITEM})
COMUNS = {
    PEDIDO: frozenset({"id", "company_id", "nome", "parceiro_id", "comprador_id", "data",
                       "ref", "origem", "chave", "nota_entrada_id", "estado", "forma_pagamento_id", "condicao_id"}),
    ITEM: frozenset({"id", "company_id", "pedido_id", "sequencia", "produto_id",
                     "quantidade", "entrada_item_id", "conta_id", "descricao"}),
}
ECONOMICOS = {
    PEDIDO: frozenset({"comissao_percentual", "desconto_percentual"}),
    ITEM: frozenset({"preco_unitario", "desconto", "subtotal"}),
}
TOTAIS = frozenset({"subtotal", "desconto_valor", "total"})


def ativo(model):
    return model._name in MODELOS and modo_lab(model.env.conn)


def permitido(env):
    return leitura_economica_parcial_no_lab(env, VER_CUSTO)


def _campo(model, nome, grupo):
    fld = model._fields.get(nome)
    return bool(fld and fld.column and not fld.custom and nome in grupo[model._name])


def escopar(model, domain, *, order=None, soma=None):
    from .custo_consulta_lab import _campos_dominio

    campos = list(_campos_dominio(domain))
    if order:
        campos.extend(p.strip().split()[0] for p in order.split(",") if p.strip())
    if soma is not None:
        campos.append(soma)
    economico = False
    for nome in campos:
        if _campo(model, nome, COMUNS):
            continue
        if not _campo(model, nome, ECONOMICOS) or not permitido(model.env):
            raise AccessError("Campo de compra econômico ou não revisado: permissão insuficiente.")
        economico = True
    return Filter.and_(domain, Filter.eq("company_id", model.env.company_id)) if economico else domain


def _totais(env, pedido):
    from ..addons.mooduo_fatura.models import totais_do_pedido

    itens = env[ITEM].search(Filter.eq("pedido_id", pedido.id), limit=5001)
    total = env.conn.execute("SELECT count(*) FROM compra_item WHERE pedido_id=%s", (pedido.id,)).fetchone()[0]
    if len(itens) != total or total > 5000 or any(it.company_id != env.company_id for it in itens):
        raise AccessError("Totais indisponíveis: itens fora do recorte autorizado.")
    return totais_do_pedido(pedido, ITEM)


def projetar(model):
    if not model.ids:
        return []
    env = model.env
    rows = {r["id"]: r for r in model._select(Filter.in_("id", model.ids), "id", None, None)}
    acesso = permitido(env)
    saida = []
    for rid in model.ids:
        if rid not in rows:
            continue
        row = rows[rid]
        dados = {n: v for n, v in row.items() if _campo(model, n, COMUNS)}
        if acesso and row.get("company_id") == env.company_id:
            dados.update({n: v for n, v in row.items() if _campo(model, n, ECONOMICOS)})
            if model._name == PEDIDO:
                totais = _totais(env, type(model)(env, [row]))
                dados.update({n: totais[n] for n in TOTAIS if n in model._fields and not model._fields[n].custom})
        saida.append(dados)
    return saida
