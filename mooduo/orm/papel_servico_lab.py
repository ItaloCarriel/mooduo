"""Administração dos papéis de Serviços, exclusivamente em laboratório.

A tela já exige gerente; a mesma autoridade deve ser verificada no ORM,
inclusive no importador e em chamadas indiretas. Não há semente de papéis
no serviço. A ausência de um usuário humano nunca concede esse direito.
"""
from .env import AccessError
from .operacoes import _desativados, _instalados, modo_lab

_NEGADO = ("Você não tem permissão para alterar os acessos aos serviços. "
           "Apenas o gerente ou administrador ativo desta empresa pode fazer isso.")


def _autoridade(env):
    cid = env.company_id
    if not env.user_id or env.acesso._sistema or not cid or cid not in env.company_ids:
        return False
    usuario = env.conn.execute(
        """SELECT u.is_admin, COALESCE((to_jsonb(u)->>'portal')::boolean, false)
             FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
             JOIN core_company c ON c.id=uc.company_id
            WHERE u.id=%s AND uc.company_id=%s AND u.ativo AND c.ativo""",
        (env.user_id, cid)).fetchone()
    if not usuario or usuario[1]:
        return False
    if "mooduo_service" not in _instalados(env.conn) or "mooduo_service" in _desativados(env.conn, cid):
        return False
    if usuario[0]:
        return True
    return bool(env.conn.execute(
        "SELECT 1 FROM svc_papel WHERE user_id=%s AND company_id=%s AND ativo AND papel='gerente'",
        (env.user_id, cid)).fetchone())


def _exigir(env):
    if not _autoridade(env):
        raise AccessError(_NEGADO)


def _empresa(env, vals):
    if str(vals.get("company_id", env.company_id)) != str(env.company_id):
        raise AccessError("Os acessos aos serviços pertencem à empresa ativa.")


def _usuario(env, uid):
    if not uid or not env.conn.execute(
        """SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
            WHERE u.id=%s AND uc.company_id=%s AND u.ativo
              AND NOT COALESCE((to_jsonb(u)->>'portal')::boolean, false)""",
        (uid, env.company_id)).fetchone():
        raise AccessError("Escolha um usuário interno ativo vinculado à empresa.")


def validar_criacao(model, rows):
    env = model.env
    if not modo_lab(env.conn):
        return
    _exigir(env)
    for row in rows:
        _empresa(env, row)
        _usuario(env, row.get("user_id"))


def validar_mutacao(model, vals, perm):
    env = model.env
    if not modo_lab(env.conn):
        return model
    _exigir(env)
    _empresa(env, vals)
    model._travar_regra_mutacao_lab(perm)
    atual = model.browse(model.ids)
    if set(atual.ids) != set(model.ids) or any(r.company_id != env.company_id for r in atual):
        raise AccessError("Os acessos aos serviços pertencem à empresa ativa.")
    _exigir(env)
    for row in atual:
        # É permitido inativar um acesso de usuário que já saiu da empresa.
        # Criar nova associação ou reativar/promover exige vínculo atual.
        if "user_id" in vals or vals.get("ativo") or "papel" in vals:
            _usuario(env, vals.get("user_id", row.user_id))
    return atual
