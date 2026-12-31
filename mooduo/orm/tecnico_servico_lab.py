"""Escopo de leitura de OS e suas linhas, apenas no laboratório.

O bloqueio da tela não protege search/browse/count/sum, exportação ou Studio.
O vínculo do técnico precisa ser conferido na consulta, não após paginar.
Não é uma política completa de edição, agenda, tokens ou anexos externos.
"""
from .domain import Filter, Raw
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
