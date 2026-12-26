"""Explicit MCP views. Module authorization is not permission to browse its ORM."""
from datetime import date
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from psycopg import sql

from ..mooduo_core import segmentos
from ...orm import Filter
from ...orm.env import AccessError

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
    # CRM da Mooduo: só o funil, sem dado pessoal do lead (nome, e-mail, telefone, mensagem, IP).
    "mooduo_crm": (("funil_leads", "leads do CRM da Mooduo por etapa e origem, sem dados pessoais", "crm.lead", None,
                    ("estado", "origem", "ramo", "plano_interesse", "criado_em")),),
    "mooduo_food99": (("pedidos_99food", "pedidos 99Food", "rest.ifood_pedido", "display_id", ("display_id", "estado", "tipo")),),
    # Personalizador 3D: só os metadados do catálogo (sem receita, valores de projeto nem arquivos).
    "mooduo_3d": (("modelos_3d", "modelos do Personalizador 3D", "m3d.modelo", "nome", ("codigo", "nome", "estado")),),
    # Planos da Mooduo: só o resumo da vitrine (sem fiscal, gateways nem ids externos).
    "mooduo_planos": (("planos_mooduo", "planos da Mooduo e a versao vigente", "pln.plano", "nome",
                       ("codigo", "nome", "situacao", "preco_mensal_txt", "preco_anual_txt", "visivel_site")),),
    # Site da Mooduo: só o registro das publicações (número, data e situação); nada de texto nem caminho de pasta.
    "mooduo_institucional": (("publicacoes_site", "publicacoes do site da Mooduo", "inst.publicacao", None,
                              ("numero", "criado_em", "situacao")),),
    "mooduo_entregas": (("entregas_recebimentos", "entregas e recebimentos", "ped.carrinho", "nome", ("nome", "tipo", "estado", "data")),),
}

# Fixed projections, admin only. Never expose credentials, code, errors or payloads.
TECNICAS = {
    "mooduo_mcp": (("conexao_mcp", "estado da propria conexao MCP", "mcp_conexao", None,
                   ("criado_em", "expira_em")),),
    "mooduo_studio": (("agendamentos_studio", "estado das acoes programadas", "studio_cron", "name",
                      ("name", "active", "last_run", "last_status", "next_run")),),
    "mooduo_sync_receptor": (("eventos_receptor", "metadados de sincronizacao recebida", "receptor_inbox", "event_type",
                             ("event_type", "status", "received_at")),),
    "mooduo_ecommerce": (("categorias_vitrine", "categorias do catalogo da loja", "ecommerce_categoria", "nome",
                          ("nome", "site_id")),),
    "mooduo_whatsapp_evolution": (("eventos_evolution", "metadados de webhooks Evolution", "evo_webhook_evento", "tipo",
                                  ("tipo", "origem", "recebido_em")),),
}
TRANSPORTADORAS = {
    "mooduo_entrega_99": ("entrega_99", "99"),
    "mooduo_entrega_correios": ("entrega_correios", "correios"),
    "mooduo_entrega_uber": ("entrega_uber", "uber"),
}
ESTADOS_ENTREGA = {
    modulo: ((slug, "situacao da transportadora", modulo, None, ("nome", "situacao")),)
    for modulo, (slug, _) in TRANSPORTADORAS.items()
}

TECNICAS_POR_SLUG = {v[0]: v for vs in TECNICAS.values() for v in vs}
TODAS_VISOES = VIEWS | TECNICAS | ESTADOS_ENTREGA
VISOES_ADMIN = TECNICAS | ESTADOS_ENTREGA


def _admin(env):
    if not env.user_id:
        return False
    row = env.conn.execute("SELECT is_admin FROM core_user WHERE id=%s AND ativo", (env.user_id,)).fetchone()
    return bool(row and row[0])


TOOLS = {f"{op}_{v[0]}": (mod, op, v)
         for mod, views in TODAS_VISOES.items() for v in views for op in ("buscar", "ler")}


def visao_valida(env, v):
    _, _, model, search, fields = v
    metadata = env[model]._fields if model in env else {}
    return {"company_id", *fields, *([search] if search else [])} <= set(metadata)


def definidas(env):
    tecnicas = {mod for mod, vistas in TECNICAS.items()
                if env.conn.execute("SELECT to_regclass(%s) IS NOT NULL", (vistas[0][2],)).fetchone()[0]}
    return tecnicas | ESTADOS_ENTREGA.keys() | {mod for mod, views in VIEWS.items() if all(visao_valida(env, v) for v in views)}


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
    admin = _admin(env) if aceitos & VISOES_ADMIN.keys() else False
    return {name: (op, view) for name, (mod, op, view) in TOOLS.items()
            if mod in aceitos and (admin if mod in VISOES_ADMIN else env.acesso.pode(view[2], "read"))}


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


def _tecnica(env, conexao, vista, ident, busca, limite):
    slug, _, table, search, fields = vista
    if not _admin(env) or not conexao:
        raise AccessError("Diagnostico tecnico exige uma conexao administrativa.")
    pk = sql.Identifier("event_id" if slug == "eventos_receptor" else "id")
    filtros = [sql.SQL("company_id=%s")]
    params = [env.company_id]
    if slug == "conexao_mcp":
        filtros.append(sql.SQL("id=%s AND user_id=%s"))
        params.extend((conexao, env.user_id))
    if ident:
        filtros.append(sql.SQL("{}=%s").format(pk))
        params.append(ident)
    if busca:
        filtros.append(sql.SQL("{} ILIKE %s").format(sql.Identifier(search)))
        params.append(f"%{busca}%")
    campos = sql.SQL(", ").join([pk, *(sql.Identifier(f) for f in fields)])
    query = sql.SQL("SELECT {} FROM {} WHERE {} ORDER BY {} LIMIT %s").format(
        campos, sql.Identifier(table), sql.SQL(" AND ").join(filtros), pk,
    )
    rows = env.conn.execute(query, (*params, limite)).fetchall()
    return [dict(zip(("id", *fields), map(_normal, row))) for row in rows]


def _estado_entrega(env, conexao, modulo, ident):
    from ..mooduo_entregas.cotacao import instalados, situacao_transportadoras

    if not _admin(env) or not conexao:
        raise AccessError("Diagnostico tecnico exige uma conexao administrativa.")
    if modulo not in instalados(env) or "mooduo_entregas" in segmentos.desligados(env.conn, env.company_id):
        return []
    _, codigo = TRANSPORTADORAS[modulo]
    registro_id = uuid5(NAMESPACE_URL, f"mooduo:mcp:{env.company_id}:{modulo}")
    if ident and ident != registro_id:
        return []
    return [{"id": str(registro_id), "nome": item["nome"], "situacao": item["situacao"]}
            for item in situacao_transportadoras(env, {modulo}) if item["codigo"] == codigo]


def chamar(env, op, view, args, conexao=None):
    slug, _, model, search, fields = view
    ident = busca = None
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
        ident = UUID(args["id"])
        domain = Filter.and_(domain, Filter.eq("id", ident))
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
            busca = q.strip()
            domain = Filter.and_(domain, Filter.ilike(search, busca))
    if model in ESTADOS_ENTREGA:
        dados = _estado_entrega(env, conexao, model, ident)
        return {"registros": dados, "quantidade": len(dados)}
    if slug in TECNICAS_POR_SLUG:
        dados = _tecnica(env, conexao, TECNICAS_POR_SLUG[slug], ident, busca, limite)
        return {"registros": dados, "quantidade": len(dados)}
    dados = [{"id": str(r.id), **{field: _normal(getattr(r, field)) for field in fields}}
             for r in env[model].search(domain, order="id", limit=limite)]
    return {"registros": dados, "quantidade": len(dados)}
