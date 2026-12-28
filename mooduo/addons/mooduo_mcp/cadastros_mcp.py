"""Cadastros operacionais revisados: sem preço, estoque, cobranças ou automação externa."""
from __future__ import annotations

from ...orm import Filter
from ...orm.domain import Raw
from ...orm.env import AccessError
from ..mooduo_core import segmentos
from ..mooduo_mensagens import acesso as mensagens_acesso, atividades

MODELOS = {
    "catalogo.marca": "mooduo_catalogo",
    "catalogo.linha": "mooduo_catalogo",
    "catalogo.categoria": "mooduo_catalogo",
    "rest.area": "mooduo_pos_restaurant",
    "msg.atividade_tipo": "mooduo_mensagens",
}
MODULOS = frozenset(MODELOS.values())


def disponivel(env, modelo, operacao):
    """Opt-in da empresa e perfil nativo: verificar estado atual, sem cache de UI."""
    if not env.user_id or not env.company_id or modelo not in MODELOS or modelo not in env:
        return False
    modulo = MODELOS[modelo]
    estado = segmentos.estado(env.conn, env.company_id)
    if modulo in segmentos.OPCIONAIS:
        ativo = estado.get(modulo, False) if estado is not None else segmentos.ligado_sem_configuracao(modulo, {modulo})
        if not ativo:
            return False
    if modelo == "msg.atividade_tipo" and not mensagens_acesso.pode_configurar(env):
        return False
    row = env.conn.execute(
        "SELECT modo FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=%s",
        (env.company_id, modulo),
    ).fetchone()
    return bool(row and (row[0] == "todas" or row[0] == "leitura" and operacao in ("search", "read")))


def gravar(env, modelo, valores, registro=None):
    """Mesmo ORM das telas; tipos de atividade seguem a API de configuração do módulo."""
    if modelo not in MODELOS or not disponivel(env, modelo, "create" if registro is None else "write"):
        raise AccessError("Cadastro indisponível.")
    if registro is not None and registro.company_id != env.company_id:
        raise AccessError("Cadastro não disponível nesta empresa.")
    campos = {"nome"}
    if modelo in ("catalogo.categoria", "rest.area"):
        campos.add("sequencia")
    elif modelo == "msg.atividade_tipo":
        campos.update(("prazo_qtd", "prazo_unidade"))
    if not valores or set(valores) - campos or (registro is None and not valores.get("nome")):
        raise ValueError("Campos do cadastro inválidos.")
    # Evita criação duplicada por repetição MCP e renomeação conflitante. A trava é apenas
    # para este cadastro e esta empresa; o ORM continua aplicando record rules/RLS e hooks.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mcp-cadastro:{env.company_id}:{modelo}",))
    if nome := valores.get("nome"):
        filtro = Filter.and_(Filter.eq("company_id", env.company_id), Raw("lower(btrim(t.nome))=lower(btrim(%s))", (nome,)))
        if registro is not None:
            filtro = Filter.and_(filtro, Filter.ne("id", registro.id))
        if env[modelo].search(filtro, limit=1):
            raise ValueError("Já existe um cadastro com este nome nesta empresa.")
    if modelo == "msg.atividade_tipo":
        # Preservar integralmente os campos nativos fora do contrato quando o operador edita.
        dados = {k: getattr(registro, k) for k in (
            "nome", "prazo_qtd", "prazo_unidade", "resumo_padrao", "encadeamento",
            "proximo_tipo_id", "responsavel_padrao_id", "ativo",
        )} if registro is not None else {}
        dados.update(valores)
        return atividades.salvar_tipo(env, dados, registro.id if registro is not None else None)
    if registro is None:
        return env[modelo].create({"company_id": env.company_id, **valores})
    registro.write(valores)
    return registro
