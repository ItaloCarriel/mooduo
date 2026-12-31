"""Guarda parcial de entrada no faturamento/recebimento da OS em laboratório."""
from contextlib import contextmanager
from contextvars import ContextVar

from .env import AccessError
from .operacoes import modo_lab, receber_servico_parcial_no_lab

_NEGADO = "Você não tem permissão para receber a ordem de serviço nesta empresa."
_OPERADOR = "Receba a ordem de serviço com o seu próprio usuário de caixa."


def validar_entrada(env, ordem, *, usuario_caixa=None, balcao=False):
    """A concessão não substitui papel nativo, ACL, RLS ou outras autorizações.

    O mesmo lock dos itens impede iniciar sobre uma origem mudada.
    Não autoriza baixar título diretamente, enviar nota, estornar ou editar
    vínculos da OS; esses canais têm políticas próprias.
    """
    if not modo_lab(env.conn):
        return ordem
    from mooduo.addons.mooduo_service.acesso import pode_receber_pagamento

    from .desconto_servico_lab import _pais

    if (not env.user_id or env.acesso._sistema or not ordem or not env.company_id
            or ordem.company_id != env.company_id or not receber_servico_parcial_no_lab(env)):
        raise AccessError(_NEGADO)
    if balcao and str(usuario_caixa) != str(env.user_id):
        raise AccessError(_OPERADOR)
    if not pode_receber_pagamento(env):
        raise AccessError(_NEGADO)
    atual = _pais(env, {ordem.id})[ordem.id]
    if atual.company_id != env.company_id:
        raise AccessError(_NEGADO)
    # Revogação/empresa desativada enquanto se aguardava o lock.
    if not receber_servico_parcial_no_lab(env) or not pode_receber_pagamento(env):
        raise AccessError(_NEGADO)
    return atual


_CAMPOS_EFEITO = frozenset({"venda_id", "movimento_id", "estoque_baixado", "equipamento_inativado"})
_ORIGEM = ContextVar("efeitos_recebimento_os_lab", default=None)
_ACAO = "Use o recebimento da ordem de serviço para registrar fechamento ou efeitos de estoque."


@contextmanager
def escrita_da_acao(env, ordem, vals, *, data_situacao=None):
    """Só o chamador nativo registra os valores efetivamente produzidos.

    A cópia impede que hooks alterem o escopo; não há token de requisição.
    """
    if not modo_lab(env.conn):
        yield
        return
    if _ORIGEM.get() is not None:
        raise AccessError(_ACAO)
    token = _ORIGEM.set((env, ordem.id, dict(vals), data_situacao))
    try:
        yield
    finally:
        _ORIGEM.reset(token)


def escopo_ativo(model):
    origem = _ORIGEM.get()
    return origem is not None and origem[0] is model.env


def validar_escrita_aberta(model, vals, pais):
    """Após a releitura sob lock, separe edição de situação e recebimento."""
    env = model.env
    fase = vals.get("estado", "aberta")
    sit = None
    if vals.get("situacao_id"):
        sit = env["svc.situacao"].browse([vals["situacao_id"]])
        if not sit or sit.company_id != env.company_id:
            raise AccessError(_ACAO)
    elif "situacao_id" in vals:
        raise AccessError(_ACAO)
    tem_efeito = bool(_CAMPOS_EFEITO & vals.keys()) or fase != "aberta" or bool(sit and sit.fase != "aberta")
    if not tem_efeito and not escopo_ativo(model):
        return
    origem = _ORIGEM.get()
    if origem is None or origem[0] is not env or list(model.ids) != [origem[1]]:
        raise AccessError(_ACAO)
    esperado, dia = origem[2], origem[3]
    # A mudança de situação deriva a data pelo hook nativo; nada além
    # dos valores da ação e essa data previamente determinada é aceito.
    efetivo = dict(vals)
    if "data_situacao" in efetivo:
        if dia is None or efetivo.pop("data_situacao") != dia:
            raise AccessError(_ACAO)
    if efetivo != esperado:
        raise AccessError(_ACAO)
    ordem = validar_entrada(env, pais[origem[1]])
    if ordem.estado != "aberta":
        raise AccessError(_ACAO)
    if fase == "fechada":
        if (not sit or sit.fase != "fechada" or not vals.get("venda_id")
                or not vals.get("movimento_id") or vals.get("orcamento_enviado") is not True):
            raise AccessError(_ACAO)
    elif (set(vals) not in ({"estoque_baixado"}, {"estoque_baixado", "equipamento_inativado"})
          or vals.get("estoque_baixado") is not True
          or ("equipamento_inativado" in vals and vals["equipamento_inativado"] is not True)):
        raise AccessError(_ACAO)
