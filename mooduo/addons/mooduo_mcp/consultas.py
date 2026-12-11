"""Explicit MCP views. Module authorization is not permission to browse its ORM."""
from datetime import date
from decimal import Decimal
from uuid import UUID

from ...orm import Filter

# slug, resource label, model, searchable field, projected scalar fields
VIEWS = {
    "mooduo_clientes": (("clientes", "clientes e contatos", "core.parceiro", "nome", ("nome", "ativo")),),
    "mooduo_fatura": (
        ("vendas", "pedidos de venda", "venda.pedido", "nome", ("nome", "estado", "data")),
        ("compras", "pedidos de compra", "compra.pedido", "nome", ("nome", "estado", "data")),
        ("faturas", "faturas e lançamentos", "fin.movimento", "nome", ("nome", "tipo", "estado", "data")),
    ),
    "mooduo_estoque": (("pontos_estoque", "pontos de estoque", "estoque.ponto", "nome", ("nome", "ativo")),),
    "mooduo_locacao": (("locacoes", "contratos de locação", "loc.contrato", None, ("numero", "estado", "inicio", "fim", "total")),),
    "mooduo_financeiro": (("contas_contabeis", "contas contábeis", "fin.conta", "nome", ("codigo", "nome", "tipo", "obsoleta")),),
    "mooduo_settings": (("formas_pagamento", "formas de pagamento", "pgto.forma", "nome", ("nome", "tipo", "ativo")),),
    "mooduo_email": (("modelos_email", "modelos de e-mail (metadados)", "email.modelo", "nome", ("codigo", "nome", "categoria")),),
    "mooduo_frete": (("tabelas_frete", "tabelas de frete", "frete.tabela", "nome", ("nome", "vigencia_ini", "vigencia_fim", "ativo")),),
    "mooduo_pos_restaurant": (("categorias_cardapio", "categorias do cardápio", "rest.categoria", "nome", ("nome", "ativo")),),
}

TOOLS = {f"{op}_{v[0]}": (mod, op, v)
         for mod, views in VIEWS.items() for v in views for op in ("buscar", "ler")}


def visao_valida(env, v):
    _, _, model, search, fields = v
    metadata = env[model]._fields if model in env else {}
    return {"company_id", *fields, *([search] if search else [])} <= set(metadata)


def definidas(env):
    return {mod for mod, views in VIEWS.items() if all(visao_valida(env, v) for v in views)}


def liberadas(env, conexao):
    from . import catalogo as K

    if not conexao:
        return {}
    row = env.conn.execute("SELECT modulos_leitura FROM mcp_conexao WHERE id=%s AND company_id=%s",
                           (conexao, env.company_id)).fetchone()
    if not row or not row[0]:
        return {}
    geradas = K.modulos_consulta_ativos(env)
    aceitos = set(row[0]) & geradas
    return {name: (op, view) for name, (mod, op, view) in TOOLS.items()
            if mod in aceitos and env.acesso.pode(view[2], "read")}


def schema(nome, op, view):
    props = {"id": {"type": "string", "format": "uuid"}} if op == "ler" else {
        "limite": {"type": "integer", "minimum": 1, "maximum": 30},
    }
    if op == "buscar" and view[3]:
        props["busca"] = {"type": "string", "minLength": 2, "maxLength": 120}
    return {
        "name": nome, "description": f"{'Consulta' if op == 'buscar' else 'Lê pelo identificador'} {view[1]} da empresa da conexão.",
        "inputSchema": {"type": "object", "properties": props, "required": ["id"] if op == "ler" else [],
                        "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    }


def _normal(v):
    if isinstance(v, (UUID, Decimal, date)):
        return str(v)
    if isinstance(v, str):
        return v[:320]
    if v is None or type(v) in (bool, int):
        return v
    raise ValueError("Tipo não permitido.")


def chamar(env, op, view, args):
    _, _, model, search, fields = view
    domain = Filter.eq("company_id", env.company_id)
    if op == "ler":
        if set(args) != {"id"} or not isinstance(args["id"], str) or len(args["id"]) != 36:
            raise ValueError("Identificador inválido.")
        domain = Filter.and_(domain, Filter.eq("id", UUID(args["id"])))
        limite = 1
    else:
        if set(args) - ({"busca", "limite"} if search else {"limite"}):
            raise ValueError("Parâmetro inválido.")
        limite = args.get("limite", 20)
        if type(limite) is not int or not 1 <= limite <= 30:
            raise ValueError("Limite inválido.")
        if "busca" in args:
            q = args["busca"]
            if not isinstance(q, str) or not 2 <= len(q.strip()) <= 120 or any(c in q for c in "%_" + chr(92)):
                raise ValueError("Busca inválida.")
            domain = Filter.and_(domain, Filter.ilike(search, q.strip()))
    dados = [{"id": str(r.id), **{field: _normal(getattr(r, field)) for field in fields}}
             for r in env[model].search(domain, order="id", limit=limite)]
    return {"registros": dados, "quantidade": len(dados)}
