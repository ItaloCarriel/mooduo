"""Integração privada da cota preparada para uma venda em andamento.

Não disponibiliza rota nem autoriza cobrar. A venda e a sessão permanecem
intactas; somente o ledger comercial da promoção é reservado.
"""
from ..mooduo_catalogo import promocoes_offline as O
from . import promocoes as P
from . import servico as S


def preparar(env, venda_id, *, uuid_local, forma_id, total_esperado):
    S._travar(env, "pos_venda", venda_id)
    venda = env["pos.venda"].browse(venda_id)
    if (not venda or venda.company_id != env.company_id or venda.estado != "rascunho"
            or venda.cliente_id or venda.cliente_documento):
        raise ValueError("Informe uma venda anônima em andamento nesta loja.")
    caixa = env["fin.caixa"].browse(venda.caixa_id)
    sessao = env["fin.sessao_caixa"].browse(venda.sessao_id)
    if caixa and sessao and caixa.company_id == sessao.company_id == env.company_id:
        # NOWAIT: não inverte a ordem de travas de fechamento de sessão.
        env.conn.execute("SELECT 1 FROM fin_sessao_caixa WHERE company_id=%s AND id=%s FOR SHARE NOWAIT",
                         (env.company_id, sessao.id))
        env.conn.execute("SELECT 1 FROM fin_caixa WHERE company_id=%s AND id=%s FOR SHARE NOWAIT",
                         (env.company_id, caixa.id))
        caixa = env["fin.caixa"].browse(venda.caixa_id)
        sessao = env["fin.sessao_caixa"].browse(venda.sessao_id)
    if (not caixa or not sessao or caixa.company_id != env.company_id
            or sessao.company_id != env.company_id or not caixa.ativo
            or sessao.caixa_id != caixa.id or sessao.estado != "aberta"):
        raise ValueError("Abra uma sessão válida neste caixa antes de preparar a cota.")
    motivo = S.motivo_bloqueio_pagamento(env, venda, S.totais(env, venda.id))
    if motivo:
        raise ValueError(motivo)
    cotacao = P.cotar(env, venda, formas=[forma_id])
    if not cotacao:
        raise ValueError("Confira o desconto e o total da venda antes de preparar a cota.")
    return O._preparar(env, cotacao["entrada"], cotacao["ctx"], caixa_id=caixa.id,
                       sessao_id=sessao.id, venda_id=venda.id, uuid_local=uuid_local,
                       total_esperado=total_esperado)
