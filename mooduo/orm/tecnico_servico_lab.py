"""Escopo de leitura de OS e linhas e de mutação do cabeçalho, no laboratório.

O bloqueio da tela não protege search/browse/count/sum, exportação ou Studio.
O vínculo do técnico precisa ser conferido na consulta, não após paginar.
Não é uma política completa de ações na OS, edição de linhas, agenda, tokens ou anexos externos.
"""
from .domain import Filter, Raw
from .env import AccessError
from .operacoes import modo_lab

_LINHAS = frozenset({
    "svc.item", "svc.ordem_tecnico", "svc.ordem_check", "svc.aprovacao",
    "svc.evento", "svc.apontamento", "svc.anexo",
})
MODELOS = _LINHAS | {"svc.ordem"}


def dominio_leitura(model):
    env = model.env
    if model._name not in MODELOS or not modo_lab(env.conn) or env.user_id is None:
        return Filter.TRUE
    if not env.company_id or env.company_id not in env.company_ids:
        return Filter.in_("id", [])
    # Alias fixo do ORM. O pai da linha deve pertencer à mesma empresa.
    pai = "t.id" if model._name == "svc.ordem" else "t.ordem_id"
    return Raw(
        f"""EXISTS (
            SELECT 1 FROM core_user u
            JOIN core_user_company uc ON uc.user_id=u.id
            JOIN core_company c ON c.id=uc.company_id
            WHERE u.id=%s AND u.ativo AND c.ativo
              AND uc.company_id=t.company_id
              AND NOT COALESCE((to_jsonb(u)->>'portal')::boolean,false)
              AND (
                u.is_admin OR NOT EXISTS (
                    SELECT 1 FROM svc_papel p
                    WHERE p.user_id=u.id AND p.ativo AND p.papel='tecnico'
                      AND p.company_id IN (t.company_id,%s)
                ) OR (
                    t.company_id=%s AND EXISTS (
                        SELECT 1 FROM svc_ordem os
                        JOIN svc_papel p ON p.company_id=os.company_id
                        WHERE os.id={pai} AND os.company_id=t.company_id
                          AND p.user_id=u.id AND p.ativo AND p.papel='tecnico'
                          AND p.tecnico_id IS NOT NULL
                          AND (
                            os.funcionario_id=p.tecnico_id OR EXISTS (
                                SELECT 1 FROM svc_ordem_tecnico ot
                                WHERE ot.ordem_id=os.id AND ot.company_id=os.company_id
                                  AND ot.tecnico_id=p.tecnico_id
                            )
                          )
                    )
                )
              )
        )""",
        (env.user_id, env.company_id, env.company_id),
    )


_EQUIPE = "svc.ordem_tecnico"
_CAMPOS_VINCULO = frozenset({"funcionario_id", "tecnico_ids", "company_id"})
_NEGADO = "Você não tem permissão para alterar os responsáveis ou a equipe desta OS."


def conferir_vinculo(model, vals, *, criacao=False):
    """Impedir que o técnico fabrique seu próprio direito de leitura.

    Nas OS existentes, a restrição cobre também o responsável principal e
    comandos na grade. O fluxo de criação de OS por agenda é outro recorte.
    Ações nativas de situação, horas e anexos não alteram esses vínculos.
    """
    env = model.env
    if model._name != _EQUIPE and (model._name != "svc.ordem" or criacao
                                  or not _CAMPOS_VINCULO.intersection(vals)):
        return
    if not modo_lab(env.conn) or env.user_id is None:
        return
    if not env.company_id or env.company_id not in env.company_ids:
        raise AccessError(_NEGADO)
    empresas = {env.company_id}
    if vals.get("company_id"):
        empresas.add(vals["company_id"])
    if not criacao:
        empresas.update(r.company_id for r in model if r.company_id)
    # Releia o papel; não aceite is_admin ou flags do contexto como prova.
    usuario = env.conn.execute(
        """SELECT u.is_admin, EXISTS (
             SELECT 1 FROM svc_papel p WHERE p.user_id=u.id AND p.ativo
               AND p.papel='tecnico' AND p.company_id=ANY(%s::uuid[])
           ) FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
             JOIN core_company c ON c.id=uc.company_id
           WHERE u.id=%s AND uc.company_id=%s AND u.ativo AND c.ativo
             AND NOT COALESCE((to_jsonb(u)->>'portal')::boolean,false)""",
        (sorted(map(str, empresas)), env.user_id, env.company_id)).fetchone()
    if not usuario or (not usuario[0] and usuario[1]):
        raise AccessError(_NEGADO)
