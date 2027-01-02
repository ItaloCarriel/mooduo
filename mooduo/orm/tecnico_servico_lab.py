"""Escopo de leitura de OS e linhas e mutação do cabeçalho/anexos/apontamentos/checklist, no laboratório.

O bloqueio da tela não protege search/browse/count/sum, exportação ou Studio.
O vínculo do técnico precisa ser conferido na consulta, não após paginar.
Não é uma política completa de ações na OS, demais linhas, agenda, tokens ou anexos externos.
"""
from uuid import UUID

from .domain import Filter, Raw, compile_domain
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


_TABELAS_EXECUCAO = {
    "svc.anexo": "svc_anexo", "svc.apontamento": "svc_apontamento", "svc.ordem_check": "svc_ordem_check",
}
_NEGADO_EXECUCAO = {
    "svc.anexo": "Você não tem permissão para alterar anexos desta OS ou vincular outra empresa.",
    "svc.apontamento": "Você não tem permissão para alterar apontamentos desta OS ou vincular outra empresa.",
    "svc.ordem_check": "Você não tem permissão para alterar o checklist desta OS ou vincular outra empresa.",
}


def linha_execucao_ativa(model):
    return (model._name in _TABELAS_EXECUCAO and model.env.user_id is not None
            and modo_lab(model.env.conn))


def conferir_pais_execucao(model, rows):
    """Valida o pai real, inclusive destino de um vínculo alterado.

    A FK simples só prova a existência da OS; não prova visibilidade nem
    igualdade de empresa. O lock e a regra nativa do pai complementam o
    escopo da linha; não atribuem novos direitos de modelo.
    """
    if not linha_execucao_ativa(model):
        return
    env = model.env
    pares = {(str(row.get("company_id", env.company_id) or ""), str(row.get("ordem_id") or ""))
             for row in rows}
    pai = env["svc.ordem"]
    for empresa, ordem_id in sorted(pares):
        if not empresa or not ordem_id or empresa not in set(map(str, env.company_ids)):
            raise AccessError(_NEGADO_EXECUCAO[model._name])
        try:
            oid, cid = UUID(ordem_id), UUID(empresa)
        except ValueError as exc:
            raise AccessError(_NEGADO_EXECUCAO[model._name]) from exc
        where, params = compile_domain(Filter.and_(pai._regra_final("read"), pai._base_domain(),
            Filter.eq("id", oid), Filter.eq("company_id", cid)), pai._column_types())
        if not env.conn.execute("SELECT t.id FROM svc_ordem t WHERE " + where +
                                " FOR SHARE OF t", params).fetchone():
            raise AccessError(_NEGADO_EXECUCAO[model._name])


def conferir_mutacao_execucao(model, vals, perm):
    """Trava e relê origens; verifica também cada pai de destino antes dos hooks."""
    if not linha_execucao_ativa(model):
        return
    model._travar_regra_mutacao_lab(perm)
    tabela = _TABELAS_EXECUCAO[model._name]  # mapa fechado, nunca input de requisição
    rows = model.env.conn.execute(
        f"SELECT company_id, ordem_id FROM {tabela} WHERE id=ANY(%s::uuid[]) ORDER BY id",
        (model.ids,)).fetchall()
    if len(rows) != len(model.ids):
        raise AccessError(_NEGADO_EXECUCAO[model._name])
    origens = [dict(company_id=c, ordem_id=o) for c, o in rows]
    conferir_pais_execucao(model, origens + [{**r, **vals} for r in origens])



def conferir_evento(model, *, nativo=False):
    """Linha do tempo somente gerada pelo serviço, não pelo CRUD do ator.

    A criação nativa conserva a ACL existente e os ganchos de espelho. A
    exceção é um argumento privado de código, não um campo ou flag de sessão.
    O fluxo sem usuário (incluindo a resposta pública validada por token)
    mantém o comportamento anterior. Não é uma restrição SQL global.
    """
    if (model._name == "svc.evento" and model.env.user_id is not None
            and modo_lab(model.env.conn) and not nativo):
        raise AccessError("A linha do tempo da OS é gerada pelo sistema e não pode ser alterada manualmente.")
