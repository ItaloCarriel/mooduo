"""Campos declarativos do ORM Mooduo (equivalente a ``odoo.fields``)."""

from __future__ import annotations

from typing import Any, Callable


class Field:
    sql_type = "text"

    def __init__(
        self,
        string: str | None = None,
        *,
        required: bool = False,
        default: Any | Callable[[Any], Any] = None,
        readonly: bool = False,
        generated: bool = False,
        index: bool = False,
    ):
        self.string = string
        self.required = required
        self.default = default
        self.readonly = readonly or generated
        self.generated = generated  # coluna GENERATED no banco: nunca é escrita
        self.index = index
        self.name: str = ""

    def __set_name__(self, owner, name):
        self.name = name
        if self.string is None:
            self.string = name.replace("_", " ").capitalize()

    def __get__(self, inst, owner=None):
        if inst is None:
            return self
        recs = inst._records
        if not recs:
            return None
        inst.ensure_one()
        return recs[0].get(self.name)

    def __set__(self, inst, value):
        inst.ensure_one()
        inst._records[0][self.name] = value

    def get_default(self, env):
        d = self.default
        return d(env) if callable(d) else d

    def __repr__(self):
        return f"<{type(self).__name__} {self.name}>"


class UUID(Field):
    sql_type = "uuid"


class Char(Field):
    sql_type = "text"


class Text(Field):
    sql_type = "text"


class Boolean(Field):
    sql_type = "boolean"


class Integer(Field):
    sql_type = "bigint"


class Numeric(Field):
    sql_type = "numeric"


class Datetime(Field):
    sql_type = "timestamptz"


class Json(Field):
    sql_type = "jsonb"


class Many2one(Field):
    sql_type = "uuid"

    def __init__(self, comodel: str, string: str | None = None, *, check_company: bool = False, **kw):
        super().__init__(string, **kw)
        self.comodel = comodel
        self.check_company = check_company
