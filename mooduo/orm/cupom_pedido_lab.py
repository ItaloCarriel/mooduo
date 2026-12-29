"""Snapshot de cupom: somente o serviço nativo pode modificar, em laboratório."""
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation

from .env import AccessError

CAMPOS = frozenset({"cupom_codigo", "cupom_desconto_valor"})
_ORIGEM = ContextVar("cupom_pedido_lab_origem", default=None)
_NEGADO = "Você não tem permissão para gravar o desconto de cupom diretamente. Use o serviço de cupom."


def _canonico(campo, valor):
    if campo == "cupom_codigo":
        if valor is None or valor == "":
            return None
        if not isinstance(valor, str):
            raise ValueError("Código de cupom inválido.")
        return valor
    if valor is None or valor == "":
        return None
    if isinstance(valor, bool):
        raise ValueError("Valor de cupom inválido.")
    try:
        v = Decimal(str(valor))
    except (InvalidOperation, ValueError) as e:
        raise ValueError("Valor de cupom inválido.") from e
    if not v.is_finite() or v < 0:
        raise ValueError("Valor de cupom inválido.")
    return v


def _chave(vals):
    return {k: _canonico(k, v) for k, v in vals.items() if k in CAMPOS}


def validar_criacao(vals):
    # Nenhum snapshot de cupom existe antes do pedido e dos itens. Nulos
    # e zero explícito sem código continuam compatíveis com formulários.
    norm = _chave(vals)
    if norm.get("cupom_codigo") is not None or norm.get("cupom_desconto_valor") not in (None, Decimal(0)):
        raise AccessError(_NEGADO)


def validar_mutacao(model, vals, antes, perm, action):
    origem = _ORIGEM.get()
    mudam = {k for k in CAMPOS & vals.keys() if _canonico(k, vals[k]) != _canonico(k, antes.get(k))}
    if "company_id" in vals and vals["company_id"] != antes["company_id"]:
        if any(_canonico(k, antes.get(k)) not in (None, Decimal(0)) for k in CAMPOS) or mudam:
            raise AccessError(_NEGADO)
    if origem is None:
        if mudam:
            raise AccessError(_NEGADO)
        return
    env, ids, permitido = origem
    if (model.env is not env or tuple(model.ids) != ids or len(ids) != 1
            or perm != "write" or action != "alterado"
            or antes["company_id"] != env.company_id or antes["estado"] != "rascunho"
            or set(vals) != set(permitido) or _chave(vals) != permitido):
        raise AccessError(_NEGADO)


@contextmanager
def origem_servico(pedido, vals):
    """Escopo privado exato de uma chamada validada pelo serviço de cupom.

    Não aceita CRUD externo, campo adicional, outra empresa, outro
    pedido, contexto aninhado ou valor diferente do calculado.
    """
    if (_ORIGEM.get() is not None or pedido._name != "venda.pedido" or len(pedido.ids) != 1
            or pedido.company_id != pedido.env.company_id or not vals or set(vals) - CAMPOS):
        raise AccessError(_NEGADO)
    token = _ORIGEM.set((pedido.env, tuple(pedido.ids), _chave(vals)))
    try:
        yield
    finally:
        _ORIGEM.reset(token)
