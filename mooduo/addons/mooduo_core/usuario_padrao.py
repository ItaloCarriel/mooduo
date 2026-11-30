"""Vendedor, comprador ou técnico que nasce com o usuário logado.

O usuário fica ligado a uma pessoa (``core_user.parceiro_id``), a mesma que os filtros
"Minhas vendas" e "Minhas OS" usam. Num registro novo, o campo de vendedor (ou comprador,
ou funcionário) vem com essa pessoa quando ela pode ocupar o papel:

* ativa, com a marca de funcionário e, conforme o papel, a de vendedor ou de comprador;
* visível na empresa ativa (da própria empresa ou compartilhada).

Sem pessoa ligada, ou sem a marca, o campo fica vazio e nada dá erro. Valor já informado
(inclusive vazio de propósito, como a fatura que herda o vendedor da venda) nunca é trocado,
e registros que já existem não mudam: só vale na criação.
"""

from __future__ import annotations

import uuid

_MARCA = {"vendedor": "eh_vendedor", "comprador": "eh_comprador", "funcionario": None}


def parceiro_do_usuario(env, papel: str = "vendedor"):
    """Id da pessoa ligada ao usuário logado que pode ser ``papel`` na empresa ativa, ou ``None``."""
    uid = getattr(env, "user_id", None)
    if not uid:
        return None
    cache = env.__dict__.setdefault("_parceiro_usuario", {})
    if papel in cache:
        return cache[papel]
    row = env.conn.execute(
        "SELECT to_jsonb(p) FROM core_user u JOIN core_parceiro p ON p.id = u.parceiro_id WHERE u.id = %s",
        (uid,)).fetchone()
    p = row[0] if row and row[0] else None
    ok = bool(p) and p.get("ativo", True) is not False and p.get("eh_funcionario") is True
    marca = _MARCA.get(papel)
    if ok and marca:
        ok = p.get(marca) is True
    if ok and p.get("company_id") and env.company_id and str(p["company_id"]) != str(env.company_id):
        ok = p.get("shared") is True
    cache[papel] = (uuid.UUID(str(p["id"])) if ok else None)
    return cache[papel]


def usar_usuario_logado(cls, campo: str, papel: str = "vendedor", quando=None) -> None:
    """Liga o padrão em ``cls.campo``.

    ``quando(vals)`` limita a quais registros vale (ex.: só fatura de cliente). Sem ``quando``,
    o campo também ganha o valor padrão, então o formulário novo já abre preenchido.
    """
    def _hook(model, vals, rec):
        if rec is None and campo not in vals and (quando is None or quando(vals)):
            pid = parceiro_do_usuario(model.env, papel)
            if pid:
                vals = {**vals, campo: pid}
        return vals

    _hook.__name__ = f"_padrao_usuario_{campo}"
    cls._vals_hooks.insert(0, _hook)                  # antes das validações, que já enxergam o valor
    regras = list(getattr(cls, "_padrao_usuario", ()))
    regras.append((campo, papel, quando))
    cls._padrao_usuario = tuple(regras)
    if quando is None:
        cls._fields[campo].default = lambda env: parceiro_do_usuario(env, papel)


def padroes_do_formulario(env, model_cls, defaults: dict) -> dict:
    """Formulário novo: aplica as regras com ``quando`` (dependem de outro campo, como o tipo da fatura)."""
    for campo, papel, quando in getattr(model_cls, "_padrao_usuario", ()):
        if quando is not None and not defaults.get(campo) and quando(defaults):
            pid = parceiro_do_usuario(env, papel)
            if pid:
                defaults[campo] = pid
    return defaults
