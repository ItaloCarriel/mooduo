"""Cancelamento da OS não faturada, somente no laboratório isolado."""
from contextlib import contextmanager
from contextvars import ContextVar

from .env import AccessError
from .operacoes import cancelar_servico_parcial_no_lab, modo_lab

_NEGADO = "Você não tem permissão para cancelar a ordem de serviço nesta empresa."
_FATURA = "Esta OS já tem fatura. Estorne o recebimento em vez de cancelar."
_ABERTA = "Só uma OS aberta pode ser cancelada."
_ACAO = "Use a ação de cancelamento da ordem de serviço."
_ORIGEM = ContextVar("cancelamento_os_lab", default=None)


def fase_cancelada(env, vals):
    if not vals.get("situacao_id"):
        return False
    sit = env["svc.situacao"].browse([vals["situacao_id"]])
    return bool(sit and sit.fase == "cancelada")


@contextmanager
def escrita_da_acao(env, ordem, situacao):
    """Escopo interno, não derivado de parâmetros ou contexto da requisição."""
    if not modo_lab(env.conn):
        yield
        return
    if _ORIGEM.get() is not None or situacao.fase != "cancelada":
        raise AccessError(_ACAO)
    token = _ORIGEM.set((env, ordem.id, situacao.id))
    try:
        yield
    finally:
        _ORIGEM.reset(token)



def _papel(env):
    from mooduo.addons.mooduo_core.models import is_admin
    from mooduo.addons.mooduo_service.acesso import papel_do_usuario

    return papel_do_usuario(env.conn, env.user_id, env.company_id, is_admin(env))[0] in ("atendente", "gerente")


def _autoridade(env):
    return bool(env.user_id and not env.acesso._sistema and env.company_id
                and cancelar_servico_parcial_no_lab(env) and _papel(env))


def validar_cancelamento(env, ordem):
    """Use a OS relida sob ACL/RLS e lock antes dos efeitos da ação."""
    if not modo_lab(env.conn):
        return ordem
    from .desconto_servico_lab import _pais

    if not ordem or ordem.company_id != env.company_id or not _autoridade(env):
        raise AccessError(_NEGADO)
    atual = _pais(env, {ordem.id})[ordem.id]
    if atual.company_id != env.company_id or not _autoridade(env):
        raise AccessError(_NEGADO)
    if atual.estado != "aberta":
        raise AccessError(_ABERTA)
    if atual.movimento_id:
        raise AccessError(_FATURA)
    return atual


def validar_estado_cancelado(model, vals):
    """Protege a escrita da fase, inclusive depois dos hooks; não libera estorno."""
    if vals.get("estado") != "cancelada" and not fase_cancelada(model.env, vals):
        return model
    from .desconto_servico_lab import _pais

    env = model.env
    if (not _autoridade(env)
            or ("company_id" in vals and str(vals["company_id"]) != str(env.company_id))):
        raise AccessError(_NEGADO)
    pais = _pais(env, set(model.ids))
    for ordem in pais.values():
        if ordem.company_id != env.company_id or not _autoridade(env):
            raise AccessError(_NEGADO)
        if ordem.estado != "aberta":
            raise AccessError(_ABERTA)
        if ordem.movimento_id or vals.get("movimento_id"):
            raise AccessError(_FATURA)
    origem = _ORIGEM.get()
    if (origem is None or origem[0] is not env or list(model.ids) != [origem[1]]
            or vals.get("estado") != "cancelada"
            or str(vals.get("situacao_id")) != str(origem[2])
            or not fase_cancelada(env, vals)):
        raise AccessError(_ACAO)
    return model.browse(model.ids)
