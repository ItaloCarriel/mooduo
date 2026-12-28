"""Fronteira de ajuste humano de regra contábil, apenas laboratório.

Não confundir a administração interativa com a semente de catálogo fixa.
O direito não autoriza criar movimentos, alterar regime ou plano de contas.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from psycopg import sql

from .domain import Filter, compile_domain
from .env import AccessError
from .operacoes import ajustar_regra_contabil_no_lab, modo_lab

_SEMENTE = ContextVar("semente_regra_contabil", default=None)
_CAMPOS = frozenset({"conta_debito_id", "conta_credito_id", "justificativa"})
_MENSAGEM = "Você não tem permissão para ajustar esta regra contábil na empresa ativa."


@contextmanager
def semente(env):
    """Escopo privado do catálogo nativo, não é concedido pelo grupo de acesso."""
    token = _SEMENTE.set(env)
    try:
        yield
    finally:
        _SEMENTE.reset(token)


def _semente(env):
    return _SEMENTE.get() is env and bool(env.acesso._sistema)


def validar_criacao(model, rows):
    env = model.env
    if not modo_lab(env.conn) or env.user_id is None:
        return
    if not _semente(env) or not env.company_id or any(
        r.get("shared") or r.get("company_id") != env.company_id for r in rows
    ):
        raise AccessError("Você não tem permissão para criar regras manualmente. "
                          "As regras contábeis são criadas pela configuração inicial do sistema.")


def validar_mutacao(model, vals, perm):
    """Chamado sob bloqueio da linha e savepoint antes dos efeitos."""
    env = model.env
    if env.user_id is None:
        return
    if _semente(env):
        if perm != "write" or set(vals) != {"lancamento"}:
            raise AccessError("A semente só atualiza a situação técnica da regra.")
    else:
        if env.acesso._sistema or not ajustar_regra_contabil_no_lab(env):
            raise AccessError(_MENSAGEM)
        if perm != "write" or not set(vals) <= _CAMPOS:
            raise AccessError("Você não tem permissão para alterar a estrutura da regra. "
                              "Ajuste somente débito, crédito e justificativa.")
    if not env.company_id:
        raise AccessError(_MENSAGEM)
    ids = set(model.ids)
    autorizados = {r[0] for r in env.conn.execute(
        "SELECT id FROM fin_regra_contabil WHERE company_id=%s AND id=ANY(%s::uuid[])",
        (env.company_id, list(ids)),
    ).fetchall()}
    if ids != autorizados:
        raise AccessError(_MENSAGEM)
    if not _semente(env):
        _validar_contas(env, vals)


def dominio_contas(env):
    """Mesmo recorte de elegibilidade no seletor e na validação de gravação.

    A ACL, RLS e o bloqueio da conta continuam sendo aplicados pelo chamador.
    """
    if not env.company_id:
        return Filter.not_(Filter.TRUE)
    return Filter.and_(
        Filter.or_(Filter.eq("company_id", env.company_id), Filter.is_null("company_id")),
        Filter.is_null("deleted_at"),
        Filter.eq("obsoleta", False),
    )


def _validar_contas(env, vals):
    try:
        ids = {UUID(str(vals[k])) for k in ("conta_debito_id", "conta_credito_id") if vals.get(k)}
    except (ValueError, TypeError) as exc:
        raise AccessError("Você não tem permissão para usar a conta informada. "
                          "Selecione uma conta contábil válida.") from exc
    if not ids:
        return
    contas = env["fin.conta"]
    dom = Filter.and_(
        contas._regra_final("read"),
        Filter.in_("id", ids),
        dominio_contas(env),
    )
    where, params = compile_domain(dom, contas._column_types())
    q = sql.SQL("SELECT t.id FROM fin_conta t WHERE ") + sql.SQL(where)
    q += sql.SQL(" ORDER BY t.id FOR SHARE OF t")
    with env.conn.cursor() as cur:
        cur.execute(q, params)
        achadas = {r[0] for r in cur.fetchall()}
    if achadas != ids:
        raise AccessError("Você não tem permissão para usar a conta informada. "
                          "Selecione uma conta ativa e acessível da empresa ou do plano compartilhado.")
