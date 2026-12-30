"""Guarda parcial de entrada no faturamento/recebimento da OS em laboratório."""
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
