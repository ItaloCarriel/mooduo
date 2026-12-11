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
    "mooduo_core": (("etiquetas_gerenciais", "etiquetas gerenciais", "etiqueta.gerencial", "nome", ("nome", "ativo")),),
    "mooduo_dfe": (("documentos_recebidos", "metadados de documentos fiscais recebidos", "dfe.documento", "nsu", ("nsu", "tipo", "data_documento")),),
    "mooduo_entrada": (("notas_entrada", "notas de entrada", "entrada.nota", "numero", ("numero", "serie", "emissao")),),
    "mooduo_escrituracao": (("geracoes_sped", "metadados de geracoes do SPED", "escrituracao.geracao", None, ("tipo", "dt_ini", "dt_fin")),),
    "mooduo_fiscal_br": (("documentos_emitidos", "metadados de documentos fiscais emitidos", "fiscal.emitido", None, ("documento", "serie", "numero", "ambiente")),),
    "mooduo_infinitepay": (("cobrancas_infinitepay", "situacao das cobrancas InfinitePay", "infinitepay.cobranca", "referencia", ("referencia", "estado", "valor_centavos")),),
    "mooduo_loja_roupas": (("variacoes_roupas", "variacoes de roupas", "loja.variacao", "cor", ("cor", "tamanho")),),
    "mooduo_mensagens": (("tipos_atividade", "tipos de atividade personalizados", "msg.atividade_tipo", "nome", ("codigo", "nome", "prazo_qtd", "prazo_unidade")),),
    "mooduo_oficina": (("veiculos_oficina", "nomes e modelos de veiculos da oficina", "svc.veiculo", "nome", ("nome", "modelo", "marca")),),
    "mooduo_petshop": (("pacotes_petshop", "pacotes de banho e tosa", "petshop.pacote", "nome", ("nome", "sessoes", "validade_dias", "preco", "ativo")),),
    "mooduo_pos_base": (("vendas_pdv", "vendas de PDV", "pos.venda", "numero", ("numero", "estado", "modalidade")),),
    "mooduo_pos_retail": (("vendas_varejo", "vendas no cadastro de PDV compartilhado pelo varejo", "pos.venda", "numero", ("numero", "estado", "modalidade")),),
    "mooduo_service": (("ordens_servico", "ordens de servico", "svc.ordem", "nome", ("nome", "estado", "data_entrada")),),
    "mooduo_sync": (("eventos_sincronizacao", "metadados da fila de sincronizacao", "sync.outbox", "event_type", ("seq", "event_type", "aggregate_type")),),
    "mooduo_website": (("sites", "sites da empresa", "site.site", "nome", ("nome", "segmento", "subdominio", "dominio_status")),),
    "mooduo_whatsapp": (("modelos_whatsapp", "modelos de WhatsApp aprovados ou em revisao", "wa.modelo", "nome_meta", ("nome_meta", "idioma", "status_meta", "ativo")),),
    "mooduo_barbearia": (("servicos_barbearia", "servicos de barbearia", "svc.tipo", "nome", ("codigo", "nome", "duracao_min", "preco", "ativo")),),
    "mooduo_salao": (("servicos_salao", "servicos de salao", "svc.tipo", "nome", ("codigo", "nome", "duracao_min", "preco", "ativo")),),
    "mooduo_refrigeracao": (("servico_refrigeracao", "tipo de atendimento de refrigeracao", "svc.tipo", "nome", ("codigo", "nome", "ativo")),),
    "mooduo_food99": (("pedidos_99food", "pedidos 99Food", "rest.ifood_pedido", "display_id", ("display_id", "estado", "tipo")),),
    "mooduo_entregas": (("entregas_recebimentos", "entregas e recebimentos", "ped.carrinho", "nome", ("nome", "tipo", "estado", "data")),),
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
    slug, _, model, search, fields = view
    domain = Filter.eq("company_id", env.company_id)
    if slug == "pedidos_99food":
        domain = Filter.and_(domain, Filter.eq("canal", "food99"))
    elif slug == "servico_refrigeracao":
        domain = Filter.and_(domain, Filter.eq("codigo", "refrigeracao"))
    elif slug in {"servicos_barbearia", "servicos_salao"}:
        if slug == "servicos_barbearia":
            from ..mooduo_barbearia.servicos import SERVICOS as presets
        else:
            from ..mooduo_salao.servicos import SERVICOS as presets
        domain = Filter.and_(domain, Filter.in_("codigo", [c for c, _, _ in presets]))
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
