"""Fronteira experimental de pagamentos da comanda.

Recebimentos/estornos locais dependem da escrituração ainda em revisão.
Somente fontes nativas dos marketplaces podem registrar o pagamento já
confirmado pelo aplicativo ou conciliar seu cancelamento. Não concede ACL,
não chama provedor e não transforma pagamento online em dinheiro de gaveta.
"""
from contextvars import ContextVar
from decimal import Decimal

from .domain import Filter
from .env import AccessError
from .operacoes import modo_lab

MODELO = "rest.pagamento"
MENSAGEM = ("Pagamentos da comanda em revisão. Não cobre novamente; "
            "confira o pagamento com o responsável.")
_autorizacao = ContextVar("rest_pagamento_lab_autorizacao", default=None)


def _consumir(model, acao, valores):
    if model._name != MODELO or not modo_lab(model.env.conn):
        return
    esperado = _autorizacao.get()
    if (esperado is None or esperado[0] is not model.env or esperado[1] != acao
            or esperado[2] != tuple(model.ids) or esperado[3] is not valores):
        raise AccessError(MENSAGEM)
    _autorizacao.set(None)


def validar_criacao(model, rows):
    if model._name == MODELO:
        _consumir(model, "create", rows)


def validar_mutacao(model, acao, vals=None):
    if model._name == MODELO:
        _consumir(model, acao, vals)


def validar_grade_comanda(model, vals):
    """A grade não é um fluxo nativo de pagamento; recusar antes dos efeitos do pai."""
    if model._name == "rest.comanda" and vals.get("pagamento_ids") and modo_lab(model.env.conn):
        raise AccessError(MENSAGEM)


def _comanda_da_empresa(env, c):
    return (len(c.ids) == 1 and c.env is env and c.company_id == env.company_id
            and c.estado == "aberta")


def criar_online(env, comanda, vals):
    """Recibo já recebido da importação nativa; capacidade exata e descartável."""
    model = env[MODELO]
    if not modo_lab(env.conn):
        return model.create(vals)
    c = env["rest.comanda"].browse([comanda.id])
    chave = (c.client_request_id or "") if c else ""
    if chave.startswith("ifood-") and len(chave) > len("ifood-"):
        ref, pessoa = "ifood-pg-" + chave[len("ifood-"):], "iFood"
    elif chave.startswith("dmuch-") and len(chave) > len("dmuch-"):
        ref, pessoa = "dmuch-pg-" + chave[len("dmuch-"):], "Delivery Much"
    else:
        raise AccessError(MENSAGEM)
    if (not _comanda_da_empresa(env, c) or c.tipo not in ("delivery", "retirada")
            or set(vals) != {"comanda_id", "forma", "valor", "pessoa", "estado",
                             "criado_em", "pago_em", "client_request_id"}
            or vals["comanda_id"] != c.id or vals["forma"] != "online" or vals["estado"] != "pago"
            or vals["pessoa"] != pessoa or vals["client_request_id"] != ref
            or vals["criado_em"] != vals["pago_em"] or not vals["pago_em"]
            or not 0 < Decimal(str(vals["valor"])) <= Decimal(str(c.total))):
        raise AccessError(MENSAGEM)
    rows = [vals]
    token = _autorizacao.set((env, "create", tuple(model.ids), rows))
    try:
        return model.create_batch(rows)
    finally:
        _autorizacao.reset(token)


def _chave_pagamento(pedido):
    chave = pedido.ifood_id or ""
    if pedido.canal == "ifood" and chave and not chave.startswith("dm:"):
        return "ifood-pg-" + chave
    if pedido.canal == "dmuch" and chave.startswith("dm:") and len(chave) > 3:
        return "dmuch-pg-" + chave[3:]
    return None


def pagamentos_cancelamento(env, pedido):
    """Conciliação externa aceita apenas recibos originais online. Sem efeito local."""
    if not modo_lab(env.conn):
        return None
    if (len(pedido.ids) != 1 or pedido.env is not env or pedido.company_id != env.company_id
            or not _chave_pagamento(pedido)):
        raise AccessError(MENSAGEM)
    if not pedido.comanda_id:
        return []
    # Trava a comanda da empresa ativa e verifica as linhas visíveis. A
    # contagem interna com RLS impede confirmar um cancelamento parcial
    # quando regras de registro ocultam pagamentos do operador.
    c = env["rest.comanda"].browse([pedido.comanda_id])
    if not c or c.company_id != env.company_id:
        raise AccessError(MENSAGEM)
    row = env.conn.execute("SELECT estado FROM rest_comanda WHERE id=%s AND company_id=%s FOR UPDATE",
                           (c.id, env.company_id)).fetchone()
    if not row:
        raise AccessError(MENSAGEM)
    if row[0] != "aberta":
        return []
    pags = list(env[MODELO].search(Filter.and_(Filter.eq("company_id", env.company_id),
                                              Filter.eq("comanda_id", c.id),
                                              Filter.ne("estado", "cancelado")), limit=201))
    n = env.conn.execute("""SELECT count(*) FROM rest_pagamento
        WHERE company_id=%s AND comanda_id=%s AND estado<>'cancelado'""", (env.company_id, c.id)).fetchone()[0]
    if (len(pags) != n or len(pags) > 200 or any(
            pg.forma != "online" or pg.estado != "pago" or pg.client_request_id != _chave_pagamento(pedido)
            for pg in pags)):
        raise AccessError(MENSAGEM)
    return pags


def cancelar_online(env, pedido, pag):
    vals = {"estado": "cancelado"}
    if not modo_lab(env.conn):
        return pag.write(vals)
    if (len(pag.ids) != 1 or pag.env is not env or pag.company_id != env.company_id
            or pedido.env is not env or pedido.company_id != env.company_id
            or pedido.estado != "CANCELLED" or pag.comanda_id != pedido.comanda_id
            or pag.forma != "online" or pag.estado != "pago"
            or pag.client_request_id != _chave_pagamento(pedido)):
        raise AccessError(MENSAGEM)
    token = _autorizacao.set((env, "write", tuple(pag.ids), vals))
    try:
        return pag.write(vals)
    finally:
        _autorizacao.reset(token)
