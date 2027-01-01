"""Ações de aprendizagem: somente usuário interno, papel nativo e empresa ativa."""

from mooduo.orm import AccessError
from mooduo.orm.acesso import Acesso

MODULO = "mooduo_treinamentos"
APP = "treinamentos"


def papel(env):
    """Sem acesso anônimo, do portal, sistema técnico ou grupo Usuário nesta fase."""
    if env.user_id is None or not env.company_id or env.company_id not in env.company_ids:
        raise AccessError("Você não tem acesso aos treinamentos desta empresa.")
    row = env.conn.execute(
        """SELECT u.is_admin FROM core_user u
        JOIN core_user_company uc ON uc.user_id=u.id
        JOIN core_company co ON co.id=uc.company_id
        JOIN core_company_module cm ON cm.company_id=co.id AND cm.module=%s AND cm.ativo
        JOIN mooduo_module_state ms ON ms.name=cm.module AND ms.state='installed'
        WHERE u.id=%s AND co.id=%s AND co.ativo AND u.ativo
          AND NOT coalesce((to_jsonb(u)->>'portal')::boolean,false)""",
        (MODULO, env.user_id, env.company_id),
    ).fetchone()
    if row is None:
        raise AccessError("Você não tem acesso aos treinamentos desta empresa ou o módulo está desligado.")
    if row[0]:
        return "admin"
    # Releitura, sem o cache e sem o contexto sistema/interno do ORM.
    acesso = Acesso(env)
    if acesso.tem_grupo(APP, "Administrador"):
        return "admin"
    if acesso.tem_grupo(APP, "Instrutor"):
        return "instrutor"
    raise AccessError("Você não tem permissão para administrar cursos. Peça acesso de Instrutor ou Administrador.")
