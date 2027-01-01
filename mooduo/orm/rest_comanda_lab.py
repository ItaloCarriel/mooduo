"""Estado e vínculos fiscais da comanda: fronteira nativa somente de laboratório."""

from contextvars import ContextVar
from decimal import Decimal

from .env import AccessError
from .operacoes import modo_lab

CAMPOS = frozenset({"estado", "fechada_em", "motivo_cancelamento", "venda_id", "movimento_id"})
MENSAGEM = "Situação e vínculos da comanda em revisão. Use as ações nativas da comanda."
_cap = ContextVar("rest_comanda_lab_autorizacao", default=None)


def validar_criacao(model, vals):
    if modo_lab(model.env.conn) and (vals.get("estado", "aberta") != "aberta"
                                     or any(vals.get(k) is not None for k in CAMPOS - {"estado"})):
        raise AccessError(MENSAGEM)


def validar_mutacao(model, vals, fase):
    if not modo_lab(model.env.conn):
        return
    cap = _cap.get()
    vinculado = cap is not None and cap[0] is model.env and cap[1] == tuple(model.ids)
    if not CAMPOS.intersection(vals) and not vinculado:
        return
    if not vinculado or cap[2] != vals or cap[3] != fase:
        raise AccessError(MENSAGEM)
    _cap.set((*cap[:3], fase + 1))


def travar(env, comanda):
    """ACL/record rule sob trava; uma comanda aberta da empresa ativa."""
    if not modo_lab(env.conn):
        return comanda
    if len(comanda.ids) != 1 or comanda.env is not env:
        raise AccessError(MENSAGEM)
    env.acesso.exigir("rest.comanda", "write")
    comanda._travar_regra_mutacao_lab("write")
    atual = env["rest.comanda"].browse(comanda.ids)
    if (not atual or atual.company_id != env.company_id or atual.estado != "aberta"
            or atual.venda_id or atual.movimento_id):
        raise AccessError(MENSAGEM)
    # Após travar o pai, estabilize as linhas existentes antes de o fluxo
    # nativo consultar ou alterar seus estados. Novas linhas que precisam
    # da FK esperam pela trava do pai.
    for tabela in ("rest_pagamento", "rest_comanda_item"):
        env.conn.execute(f"""SELECT id FROM {tabela} WHERE company_id=%s AND comanda_id=%s
            ORDER BY id FOR UPDATE""", (env.company_id, atual.id)).fetchall()
    return atual


def sem_pagamento_ativo(env, comanda):
    if not modo_lab(env.conn):
        return
    if env.conn.execute("""SELECT 1 FROM rest_pagamento WHERE company_id=%s AND comanda_id=%s
            AND estado<>'cancelado' ORDER BY id LIMIT 1 FOR UPDATE""", (env.company_id, comanda.id)).fetchone():
        raise AccessError("Pagamento da comanda em revisão. Não cobre novamente; confira o pagamento com o responsável.")


def encerrar(env, comanda, vals):
    """Capacidade exata, descartável; somente cancelamento sem recebimentos ou fechamento zero."""
    if not modo_lab(env.conn):
        return comanda.write(vals)
    with env.conn.transaction():
        c = travar(env, comanda)
        sem_pagamento_ativo(env, c)
        itens = env.conn.execute("""SELECT estado,subtotal FROM rest_comanda_item
            WHERE company_id=%s AND comanda_id=%s AND estado<>'cancelado' ORDER BY id FOR UPDATE""",
                                  (env.company_id, c.id)).fetchall()
        if vals.get("estado") == "cancelada":
            if (set(vals) != {"estado", "motivo_cancelamento", "total"}
                    or not str(vals["motivo_cancelamento"] or "").strip()
                    or Decimal(str(vals["total"])) != 0 or itens):
                raise AccessError(MENSAGEM)
        elif vals.get("estado") == "fechada":
            if (set(vals) != {"estado", "fechada_em"} or not vals["fechada_em"]
                    or not itens or Decimal(str(c.total)) != 0
                    or any(estado != "entregue" or Decimal(str(subtotal)) != 0 for estado, subtotal in itens)):
                raise AccessError(MENSAGEM)
        else:
            raise AccessError(MENSAGEM)
        marker = _cap.set((env, tuple(c.ids), dict(vals), 0))
        try:
            c.write(vals)
            if _cap.get()[3] != 4:
                raise AccessError(MENSAGEM)
        finally:
            _cap.reset(marker)
        return c
