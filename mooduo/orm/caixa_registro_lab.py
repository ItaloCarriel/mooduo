"""Fronteira de gravação do caixa no laboratório.

Só o fluxo nativo de abertura/fechamento sem valores já foi validado.
A ACL, as regras de registro, a empresa e o RLS permanecem exigidos pelo ORM.
Não autoriza venda, recebimento, sincronia ou lançamento contábil.
"""
from contextvars import ContextVar
from decimal import Decimal

from .env import AccessError
from .operacoes import modo_lab

MODELOS = frozenset({"fin.sessao_caixa", "fin.movimento_caixa", "fin.sessao_forma"})
MENSAGEM = "Registros de caixa: use o fluxo de abertura ou fechamento validado neste laboratório."
# Uma única chamada exata. Consumida ANTES de executar qualquer gancho.
_autorizacao = ContextVar("caixa_gravacao_zero_lab", default=None)


def _consumir(model, acao, vals):
    if model._name not in MODELOS or not modo_lab(model.env.conn):
        return
    esperado = _autorizacao.get()
    if (esperado is None or esperado[0] is not model.env or esperado[1] != model._name
            or esperado[2] != acao or esperado[3] != tuple(model.ids) or esperado[4] is not vals):
        raise AccessError(MENSAGEM)
    _autorizacao.set(None)


def validar_criacao(model, rows):
    if model._name in MODELOS:
        _consumir(model, "create", rows)


def validar_mutacao(model, acao, vals=None):
    if model._name in MODELOS:
        _consumir(model, acao, vals)


def _zero(valor):
    return Decimal(str(valor if valor not in (None, "") else 0)) == 0


def criar_zero(env, nome, vals):
    """Uso interno do serviço após as validações e travas de caixa."""
    model = env[nome]
    if not modo_lab(env.conn):
        return model.create(vals)
    if nome == "fin.sessao_caixa":
        ok = set(vals) == {"caixa_id", "fundo_troco", "aberta_por"} and _zero(vals["fundo_troco"])
    elif nome == "fin.movimento_caixa":
        ok = (set(vals) == {"sessao_id", "tipo", "valor", "usuario_id"}
              and vals["tipo"] in {"abertura", "fechamento"} and _zero(vals["valor"]))
    elif nome == "fin.sessao_forma":
        ok = (set(vals) == {"sessao_id", "forma_id", "valor_sistema", "valor_contado"}
              and _zero(vals["valor_sistema"]) and _zero(vals["valor_contado"]))
    else:
        ok = False
    if not ok:
        raise AccessError(MENSAGEM)
    rows = [vals]
    token = _autorizacao.set((env, nome, "create", tuple(model.ids), rows))
    try:
        return model.create_batch(rows)
    finally:
        _autorizacao.reset(token)


def encerrar_zero(sessao, usuario_id):
    """Uso interno do fechamento após conferir o saldo sob lock."""
    vals = {"estado": "fechada", "fechada_por": usuario_id}
    if not modo_lab(sessao.env.conn):
        return sessao.write(vals)
    if sessao._name != "fin.sessao_caixa" or len(sessao.ids) != 1:
        raise AccessError(MENSAGEM)
    token = _autorizacao.set((sessao.env, sessao._name, "write", tuple(sessao.ids), vals))
    try:
        return sessao.write(vals)
    finally:
        _autorizacao.reset(token)
