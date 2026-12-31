"""Cancelamento da OS não faturada, somente no laboratório isolado."""
from contextlib import contextmanager
from contextvars import ContextVar

from .env import AccessError
from .operacoes import cancelar_servico_parcial_no_lab, modo_lab, reabrir_servico_parcial_no_lab

_NEGADO = "Você não tem permissão para cancelar a ordem de serviço nesta empresa."
_FATURA = "Esta OS já tem fatura. Estorne o recebimento em vez de cancelar."
_ABERTA = "Só uma OS aberta pode ser cancelada."
_ACAO = "Use a ação de cancelamento da ordem de serviço."
_ORIGEM = ContextVar("cancelamento_os_lab", default=None)
_REABERTURA = ContextVar("reabertura_os_lab", default=None)
_NEGADO_REABRIR = "Você não tem permissão para reabrir a ordem de serviço nesta empresa."
_ACAO_REABRIR = "Use a ação de reabertura da ordem de serviço."
ESTORNO_EM_REVISAO = ("Estorno de ordem de serviço indisponível neste laboratório: "
                      "as permissões financeiras, fiscais e de estoque ainda estão em revisão.")
CAMPOS_TRANSICAO = frozenset({"estado", "situacao_id", "venda_id", "movimento_id",
                             "estoque_baixado", "equipamento_inativado"})


def exigir_estorno_revisado(env):
    """Não iniciar efeitos financeiros/fiscais cujo fluxo ainda não foi revisado."""
    if modo_lab(env.conn):
        raise AccessError(ESTORNO_EM_REVISAO)


def fase_cancelada(env, vals):
    if not vals.get("situacao_id"):
        return False
    sit = env["svc.situacao"].browse([vals["situacao_id"]])
    return bool(sit and sit.fase == "cancelada")


def validar_criacao_aberta(env, vals):
    """Uma OS nova ainda não percorreu recebimento, cancelamento ou estoque.

    Chamado antes e depois dos hooks de criação, inclusive em lote. Não
    aceita a fase fechada/cancelada nem indicadores de efeitos pré-existentes.
    """
    fase = vals.get("estado", "aberta")
    if fase == "cancelada":
        raise AccessError("Crie a ordem aberta e use a ação de cancelamento.")
    if vals.get("situacao_id"):
        sit = env["svc.situacao"].browse([vals["situacao_id"]])
        if sit and sit.fase == "cancelada":
            raise AccessError("Crie a ordem aberta e use a ação de cancelamento.")
        if not sit or sit.fase != "aberta" or sit.company_id != env.company_id:
            raise AccessError("Crie a ordem aberta com uma situação aberta da empresa ativa.")
    if fase != "aberta" or any(vals.get(k) for k in (
            "venda_id", "movimento_id", "estoque_baixado", "equipamento_inativado")):
        raise AccessError("Crie a ordem aberta, sem vínculos de recebimento ou indicadores de estoque.")


def _destino_cancelamento(env, sit):
    return (sit and sit.fase == "cancelada" and sit.codigo == "cancelada"
            and sit.company_id == env.company_id and sit.ativo
            and not sit.tipo_id and not sit.ao_concluir)


def escopo_transicao_ativo(model):
    return any(origem is not None and origem[0] is model.env
               for origem in (_ORIGEM.get(), _REABERTURA.get()))


@contextmanager
def escrita_da_acao(env, ordem, situacao, *, data_situacao=None):
    """Escopo interno, não derivado de parâmetros ou contexto da requisição."""
    if not modo_lab(env.conn):
        yield
        return
    if _ORIGEM.get() is not None or _REABERTURA.get() is not None or not _destino_cancelamento(env, situacao):
        raise AccessError(_ACAO)
    token = _ORIGEM.set((env, ordem.id, situacao.id, data_situacao))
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
    _sem_efeitos_cancelamento(atual)
    return atual


def _sem_efeitos_cancelamento(ordem):
    if ordem.movimento_id:
        raise AccessError(_FATURA)
    if ordem.venda_id or ordem.estoque_baixado or ordem.equipamento_inativado:
        raise AccessError("OS com vínculo de venda ou estoque exige revisão antes de cancelar.")


def _autoridade_reabertura(env):
    return bool(env.user_id and not env.acesso._sistema and env.company_id
                and reabrir_servico_parcial_no_lab(env) and _papel(env))


def _ordem_reabrivel(env, ordem):
    if not ordem or ordem.company_id != env.company_id or not _autoridade_reabertura(env):
        raise AccessError(_NEGADO_REABRIR)
    if ordem.estado != "cancelada":
        raise AccessError("Só uma OS cancelada pode ser reaberta por esta ação.")
    if ordem.movimento_id or ordem.venda_id or ordem.estoque_baixado or ordem.equipamento_inativado:
        raise AccessError("OS com vínculo financeiro ou estoque exige revisão antes de reabrir.")


def validar_reabertura(env, ordem):
    if not modo_lab(env.conn):
        return ordem
    from .desconto_servico_lab import _pais

    _ordem_reabrivel(env, ordem)
    atual = _pais(env, {ordem.id})[ordem.id]
    _ordem_reabrivel(env, atual)
    return atual


def _destino_reabertura(env, sit):
    # Uma situação configurada para concluir automaticamente pode faturar.
    # Esta liberação não autoriza esse efeito.
    return (sit and sit.fase == "aberta" and sit.codigo == "aberta"
            and sit.company_id == env.company_id and sit.ativo
            and not sit.tipo_id and not sit.ao_concluir)


@contextmanager
def escrita_da_reabertura(env, ordem, situacao):
    if not modo_lab(env.conn):
        yield
        return
    if _ORIGEM.get() is not None or _REABERTURA.get() is not None or not _destino_reabertura(env, situacao):
        raise AccessError(_ACAO_REABRIR)
    token = _REABERTURA.set((env, ordem.id, situacao.id))
    try:
        yield
    finally:
        _REABERTURA.reset(token)


def _validar_saida_cancelada(model, vals, pais):
    env = model.env
    canceladas = [r for r in pais.values() if r.estado == "cancelada"]
    if not canceladas:
        return model.browse(model.ids)
    for ordem in canceladas:
        _ordem_reabrivel(env, ordem)
    origem = _REABERTURA.get()
    if (origem is None or origem[0] is not env or list(model.ids) != [origem[1]]
            or set(vals) != {"estado", "situacao_id"} or vals["estado"] != "aberta"
            or str(vals["situacao_id"]) != str(origem[2])):
        raise AccessError(_ACAO_REABRIR)
    sit = env["svc.situacao"].browse([origem[2]])
    if not _destino_reabertura(env, sit):
        raise AccessError(_ACAO_REABRIR)
    return model.browse(model.ids)


def validar_estado_cancelado(model, vals):
    """Protege a escrita da fase, inclusive depois dos hooks; não libera estorno."""
    from .desconto_servico_lab import _pais

    env = model.env
    # Mesmo que um hook retire todos os campos de transição, não transforme
    # a ação auditada em um no-op ou em uma edição de outra natureza.
    cancelamento, reabertura = _ORIGEM.get(), _REABERTURA.get()
    if cancelamento is not None and cancelamento[0] is env:
        if (list(model.ids) != [cancelamento[1]]
                or set(vals) - {"estado", "situacao_id", "data_situacao"}
                or vals.get("estado") != "cancelada"
                or str(vals.get("situacao_id")) != str(cancelamento[2])
                or ("data_situacao" in vals and vals["data_situacao"] != cancelamento[3])):
            raise AccessError(_ACAO)
    if reabertura is not None and reabertura[0] is env:
        if (list(model.ids) != [reabertura[1]] or set(vals) != {"estado", "situacao_id"}
                or vals["estado"] != "aberta" or str(vals["situacao_id"]) != str(reabertura[2])):
            raise AccessError(_ACAO_REABRIR)
    if vals.get("estado") != "cancelada" and not fase_cancelada(env, vals):
        # Releitura sob lock: uma atualização concorrente pode ter encerrado a OS.
        pais = _pais(env, set(model.ids))
        if any(ordem.estado == "fechada" for ordem in pais.values()):
            # Não contornar o estorno por edição de estado, situação ou retirada
            # dos vínculos/indicadores que representam os efeitos do recebimento.
            raise AccessError(ESTORNO_EM_REVISAO)
        if any(ordem.estado == "cancelada" for ordem in pais.values()):
            return _validar_saida_cancelada(model, vals, pais)
        if reabertura is not None and reabertura[0] is env:
            raise AccessError(_ACAO_REABRIR)
        from .receber_servico_lab import validar_escrita_aberta

        validar_escrita_aberta(model, vals, pais)
        return model.browse(model.ids)
    if (not _autoridade(env)
            or ("company_id" in vals and str(vals["company_id"]) != str(env.company_id))):
        raise AccessError(_NEGADO)
    pais = _pais(env, set(model.ids))
    for ordem in pais.values():
        if ordem.company_id != env.company_id or not _autoridade(env):
            raise AccessError(_NEGADO)
        if ordem.estado != "aberta":
            raise AccessError(_ABERTA)
        _sem_efeitos_cancelamento(ordem)
        if vals.get("movimento_id"):
            raise AccessError(_FATURA)
    origem = _ORIGEM.get()
    if (origem is None or origem[0] is not env or list(model.ids) != [origem[1]]
            or set(vals) - {"estado", "situacao_id", "data_situacao"}
            or vals.get("estado") != "cancelada"
            or str(vals.get("situacao_id")) != str(origem[2])
            or not _destino_cancelamento(env, env["svc.situacao"].browse([origem[2]]))):
        raise AccessError(_ACAO)
    return model.browse(model.ids)
