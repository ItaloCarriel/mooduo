"""Campos declarativos do ORM Mooduo (equivalente a ``odoo.fields``).

Além dos campos simples, há os recursos que o Studio usa (``ir.model.fields``):

* ``compute`` — expressão (texto, roda no avaliador seguro) ou função Python;
  ``depends`` lista o que dispara o recálculo; ``store`` decide se vira coluna;
* ``related`` — caminho com pontos (``parceiro_id.nome``), um ``compute`` pronto;
* ``company_dependent`` — um valor por empresa, guardado em jsonb ``{empresa: valor}``;
* ``One2many``/``Many2many`` — relações sem coluna na tabela do modelo.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

TYPES: dict[str, type] = {}


class Field:
    sql_type = "text"
    ttype = "char"

    def __init__(
        self,
        string: str | None = None,
        *,
        required: bool = False,
        default: Any | Callable[[Any], Any] = None,
        readonly: bool = False,
        generated: bool = False,
        index: bool = False,
        help: str = "",
        compute: str | Callable | None = None,
        depends: tuple | list = (),
        store: bool | None = None,
        related: str | None = None,
        company_dependent: bool = False,
        custom: bool = False,
    ):
        self.string = string
        self.required = required
        self.default = default
        self.generated = generated  # coluna GENERATED no banco: nunca é escrita
        self.index = index
        self.help = help
        self.related = related
        self.compute = compute
        if related and not compute:
            self.compute = "record." + related  # caminho com pontos vira a expressão record.a.b
        self.depends = tuple(depends) or ((related,) if related else ())
        self.store = (self.compute is None) if store is None else bool(store)
        self.company_dependent = company_dependent
        self.custom = custom
        self.readonly = readonly or generated or bool(self.compute)
        self.name: str = ""

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        TYPES.setdefault(cls.ttype, cls)

    # -- coluna -------------------------------------------------------------
    @property
    def column(self) -> bool:
        """Tem coluna própria na tabela do modelo."""
        return self.store

    @property
    def column_sql_type(self) -> str:
        return "jsonb" if self.company_dependent else self.sql_type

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

    def convert(self, v):
        """Valor vindo de cálculo/tela → tipo do campo (erro claro se não der)."""
        return v

    def check_range(self, v, coluna=None) -> None:
        """Recusa, com mensagem clara, valor que não cabe na coluna (sem isso o banco dá erro inesperado).
        ``coluna``: o que o banco diz da coluna — (dígitos, casas) para numeric, bits para inteiro."""

    def __repr__(self):
        return f"<{type(self).__name__} {self.name}>"


class UUID(Field):
    sql_type = "uuid"
    ttype = "uuid"


class Char(Field):
    sql_type = "text"
    ttype = "char"

    def convert(self, v):
        return None if v is None else str(v)


class Text(Char):
    ttype = "text"


class Html(Char):
    ttype = "html"


class Selection(Char):
    ttype = "selection"

    def __init__(self, selection: list | tuple = (), string: str | None = None, **kw):
        super().__init__(string, **kw)
        self.selection = [tuple(x) for x in selection]

    def convert(self, v):
        if v in (None, ""):
            return None
        keys = [k for k, _ in self.selection]
        if v not in keys:
            raise ValueError(f"{self.string}: escolha uma das opções ({', '.join(keys)}).")
        return v


class Boolean(Field):
    sql_type = "boolean"
    ttype = "boolean"

    def convert(self, v):
        return bool(v)


class Integer(Field):
    sql_type = "bigint"
    ttype = "integer"

    def convert(self, v):
        if v in (None, ""):
            return None
        try:
            return int(Decimal(str(v)))
        except (InvalidOperation, ValueError):
            raise ValueError(f"{self.string}: use um número inteiro.") from None

    def check_range(self, v, coluna=None) -> None:
        if v is None or v == "" or isinstance(v, bool):
            return
        try:
            n = int(Decimal(str(v)))
        except (InvalidOperation, ValueError, OverflowError):
            return
        bits = coluna if isinstance(coluna, int) else 64
        if not -(2 ** (bits - 1)) <= n < 2 ** (bits - 1):
            raise ValueError(f"{self.string}: número grande demais.")


class Float(Field):
    sql_type = "double precision"
    ttype = "float"

    def convert(self, v):
        if v in (None, ""):
            return None
        try:
            return float(str(v).replace(",", "."))
        except ValueError:
            raise ValueError(f"{self.string}: use um número.") from None


class Numeric(Field):
    sql_type = "numeric"
    ttype = "numeric"

    def __init__(self, string: str | None = None, *, digits: tuple[int, int] | None = None, **kw):
        super().__init__(string, **kw)
        self.digits = digits
        if digits:
            self.sql_type = f"numeric({digits[0]},{digits[1]})"

    def convert(self, v):
        if v in (None, ""):
            return None
        try:
            return Decimal(str(v))
        except InvalidOperation:
            raise ValueError(f"{self.string}: use um número.") from None

    @property
    def precisao(self) -> tuple[int, int] | None:
        """(dígitos, casas decimais) da coluna; ``None`` quando é ``numeric`` sem limite."""
        if self.digits:
            return int(self.digits[0]), int(self.digits[1])
        m = re.fullmatch(r"numeric\((\d+),\s*(\d+)\)", self.sql_type)
        return (int(m.group(1)), int(m.group(2))) if m else None

    def check_range(self, v, coluna=None) -> None:
        """numeric(p, s) só guarda valor absoluto menor que 10^(p-s), depois de arredondar para s casas.
        Ex.: percentual numeric(9,4) vai até 99.999,9999; dinheiro numeric(14,2) até 999.999.999.999,99.
        ``coluna`` (dígitos, casas) vem do banco e vale mais que a declaração do campo (podem divergir)."""
        p = coluna if isinstance(coluna, tuple) else self.precisao
        if p is None or v is None or v == "" or isinstance(v, bool):
            return
        try:
            d = v if isinstance(v, Decimal) else Decimal(str(v))
        except (InvalidOperation, ValueError, TypeError):
            return  # formato inválido: o convert/o banco explicam
        if not d.is_finite():
            return
        total, casas = p
        limite = Decimal(10) ** (total - casas)
        if abs(d) >= limite - Decimal(5).scaleb(-(casas + 1)):   # o banco arredonda meio para cima
            maximo = limite - Decimal(1).scaleb(-casas)
            raise ValueError(f"{self.string}: valor grande demais (máximo {_numero_br(maximo)}).")


def _numero_br(d: Decimal) -> str:
    inteiro, _, frac = f"{d:f}".partition(".")
    inteiro = f"{int(inteiro):,}".replace(",", ".")
    return inteiro + ("," + frac if frac else "")


class Monetary(Numeric):
    sql_type = "numeric(14,2)"
    ttype = "monetary"

    def convert(self, v):
        d = super().convert(v)
        return None if d is None else d.quantize(Decimal("0.01"))


class Date(Field):
    sql_type = "date"
    ttype = "date"

    def convert(self, v):
        if v in (None, ""):
            return None
        if isinstance(v, dt.datetime):
            return v.date()
        if isinstance(v, dt.date):
            return v
        try:
            return dt.date.fromisoformat(str(v))
        except ValueError:
            raise ValueError(f"{self.string}: use uma data válida.") from None


class Datetime(Field):
    sql_type = "timestamptz"
    ttype = "datetime"

    def convert(self, v):
        if v in (None, ""):
            return None
        if isinstance(v, dt.datetime):
            return v
        try:
            return dt.datetime.fromisoformat(str(v))
        except ValueError:
            raise ValueError(f"{self.string}: use data e hora válidas.") from None


class Json(Field):
    sql_type = "jsonb"
    ttype = "json"


class Binary(Field):
    sql_type = "bytea"
    ttype = "binary"


class Many2one(Field):
    sql_type = "uuid"
    ttype = "many2one"

    def __init__(self, comodel: str, string: str | None = None, *, check_company: bool = False,
                 domain=None, **kw):
        super().__init__(string, **kw)
        self.comodel = comodel
        self.check_company = check_company
        # Filtro da lista de escolha: [["campo", "op", valor], ...] (mesmo formato dos filtros da tela).
        self.domain = domain

    def convert(self, v):
        import uuid as _u

        if v in (None, ""):
            return None
        if hasattr(v, "ids"):
            return v.ids[0] if v.ids else None
        return v if isinstance(v, _u.UUID) else _u.UUID(str(v))


class One2many(Field):
    """Lista dos registros de ``comodel`` cujo ``inverse`` aponta para este. Sem coluna."""

    sql_type = ""
    ttype = "one2many"

    def __init__(self, comodel: str, inverse: str, string: str | None = None, *, editable: bool = False, **kw):
        kw.setdefault("store", False)
        super().__init__(string, **kw)
        self.comodel, self.inverse = comodel, inverse
        # editable=True: grade editável no formulário (comandos create/update/delete na escrita)
        self.editable = editable
        self.readonly = not editable

    @property
    def column(self) -> bool:
        return False


class Many2many(Field):
    """Relação N:N numa tabela própria (``relation``: col1 → este, col2 → comodel)."""

    sql_type = ""
    ttype = "many2many"

    def __init__(self, comodel: str, relation: str, string: str | None = None, *, column1: str = "a",
                 column2: str = "b", **kw):
        kw.setdefault("store", False)
        super().__init__(string, **kw)
        self.comodel, self.relation = comodel, relation
        self.column1, self.column2 = column1, column2  # colunas da tabela de relação (este, comodel)
        self.readonly = kw.get("readonly", False)

    @property
    def column(self) -> bool:
        return False

    def convert(self, v):
        import uuid as _u

        if v in (None, ""):
            return []
        if hasattr(v, "ids"):
            return list(v.ids)
        return [x if isinstance(x, _u.UUID) else _u.UUID(str(x)) for x in v]
