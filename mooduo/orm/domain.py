"""Filtros tipados (equivalente à classe ``Domain`` do Odoo 19).

No Odoo 19 os domínios deixaram de ser strings e passaram a ser estruturas
(listas/``Domain``). No Mooduo eles são objetos imutáveis, validados contra os
campos do modelo e compilados para SQL parametrizado — nunca concatenados.

    Filter.and_(Filter.eq("ativo", True), Filter.ilike("nome", "café"))
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Union

_OPS = {
    "eq": "=",
    "ne": "<>",
    "lt": "<",
    "le": "<=",
    "gt": ">",
    "ge": ">=",
    "ilike": "ILIKE",
    "in": "= ANY",
    "not_in": "<> ALL",
    "is_null": "IS NULL",
    "not_null": "IS NOT NULL",
}


class DomainError(ValueError):
    pass


@dataclass(frozen=True)
class Cond:
    field: str
    op: str
    value: Any = None

    def __post_init__(self):
        if self.op not in _OPS:
            raise DomainError(f"operador desconhecido: {self.op!r}")
        if not isinstance(self.field, str) or not self.field.isidentifier():
            raise DomainError(f"nome de campo inválido: {self.field!r}")


@dataclass(frozen=True)
class And:
    items: tuple["Node", ...]


@dataclass(frozen=True)
class Or:
    items: tuple["Node", ...]


@dataclass(frozen=True)
class Not:
    item: "Node"


@dataclass(frozen=True)
class TrueNode:
    pass


@dataclass(frozen=True)
class Raw:
    """Fragmento SQL fixo, de uso **interno** do ORM (regras de registro).

    Nunca é construído a partir de entrada do usuário.
    """

    sql: str
    params: tuple = ()


Node = Union[Cond, And, Or, Not, TrueNode, Raw]


class Filter:
    """Construtores de filtros tipados."""

    TRUE = TrueNode()

    @staticmethod
    def eq(f: str, v: Any) -> Cond:
        return Cond(f, "eq", v)

    @staticmethod
    def ne(f: str, v: Any) -> Cond:
        return Cond(f, "ne", v)

    @staticmethod
    def lt(f: str, v: Any) -> Cond:
        return Cond(f, "lt", v)

    @staticmethod
    def le(f: str, v: Any) -> Cond:
        return Cond(f, "le", v)

    @staticmethod
    def gt(f: str, v: Any) -> Cond:
        return Cond(f, "gt", v)

    @staticmethod
    def ge(f: str, v: Any) -> Cond:
        return Cond(f, "ge", v)

    @staticmethod
    def ilike(f: str, v: str) -> Cond:
        return Cond(f, "ilike", v)

    @staticmethod
    def in_(f: str, values: Iterable[Any]) -> Cond:
        return Cond(f, "in", tuple(values))

    @staticmethod
    def not_in(f: str, values: Iterable[Any]) -> Cond:
        return Cond(f, "not_in", tuple(values))

    @staticmethod
    def is_null(f: str) -> Cond:
        return Cond(f, "is_null")

    @staticmethod
    def not_null(f: str) -> Cond:
        return Cond(f, "not_null")

    @staticmethod
    def and_(*items: Node) -> Node:
        items = tuple(i for i in items if not isinstance(i, TrueNode))
        if not items:
            return TrueNode()
        return items[0] if len(items) == 1 else And(items)

    @staticmethod
    def or_(*items: Node) -> Node:
        if not items:
            raise DomainError("or_ precisa de pelo menos um filtro")
        return items[0] if len(items) == 1 else Or(tuple(items))

    @staticmethod
    def not_(item: Node) -> Node:
        return Not(item)


def compile_domain(node: Node, allowed_fields: dict[str, str], alias: str = "t") -> tuple[str, list]:
    """Compila o filtro para ``(sql, params)``.

    ``allowed_fields`` mapeia nome do campo → tipo SQL. Rejeita strings e campos
    desconhecidos (o que também impede injeção de SQL pelo nome do campo).
    """
    if isinstance(node, (str, bytes, list)):
        raise DomainError(
            "domínios são estruturas tipadas (Filter.*), não strings/listas soltas"
        )
    params: list = []

    def walk(n: Node) -> str:
        if isinstance(n, TrueNode):
            return "TRUE"
        if isinstance(n, Raw):
            params.extend(n.params)
            return f"({n.sql})"
        if isinstance(n, Cond):
            if n.field not in allowed_fields:
                raise DomainError(f"campo {n.field!r} não existe no modelo")
            col = f'{alias}."{n.field}"'
            op = _OPS[n.op]
            if n.op in ("is_null", "not_null"):
                return f"{col} {op}"
            if n.op in ("in", "not_in"):
                params.append(list(n.value))
                return f"{col} {op}(%s::{allowed_fields[n.field]}[])"
            if n.op == "ilike":
                params.append(f"%{n.value}%")
                return f"{col}::text ILIKE %s"
            params.append(n.value)
            return f"{col} {op} %s"
        if isinstance(n, And):
            return "(" + " AND ".join(walk(i) for i in n.items) + ")"
        if isinstance(n, Or):
            return "(" + " OR ".join(walk(i) for i in n.items) + ")"
        if isinstance(n, Not):
            return f"(NOT {walk(n.item)})"
        raise DomainError(f"nó de filtro inválido: {n!r}")

    return walk(node), params
