"""Avaliador seguro de código (equivalente ao ``safe_eval`` do Odoo, mais estrito).

O código digitado no Studio (campos calculados, ações do servidor) **nunca** passa
por ``eval``/``exec`` do Python. Ele é lido com ``ast.parse`` e interpretado nó a
nó por este módulo, que só conhece:

* literais, operações aritméticas/lógicas, comparações, ``if``/``for``/``while``,
  compreensões de lista, f-strings, atribuições;
* funções de uma lista fechada (``len``, ``sum``, ``round``, ``hoje()``…);
* métodos de uma lista fechada por tipo (``str.upper``, ``list.append``…);
* objetos de acesso limitado: ``record``/``records``/``env`` (ver ``Safe*``).

Fica de fora tudo o que permite fugir: ``import``, nomes/atributos começando
com ``_`` (``__class__``, ``__globals__``…), ``lambda``/``def``/``class``,
``getattr``/``type``/``open``/``eval``, ``str.format`` (lê atributos), acesso à
conexão do banco. Há limite de passos, de tamanho de texto/lista e de potência,
então laços infinitos e "bombas" de memória param com uma mensagem clara.
"""

from __future__ import annotations

import ast
import datetime as dt
import operator
import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

MAX_CODE = 4000
MAX_STEPS = 50_000
MAX_SEQ = 100_000
MAX_POW = 128


class SandboxError(Exception):
    """Erro no código do usuário (mensagem em português simples)."""


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


# --------------------------------------------------------------------------- nós permitidos
_ALLOWED = {
    ast.Module, ast.Expression, ast.Expr, ast.Assign, ast.AugAssign, ast.If, ast.For, ast.While,
    ast.Break, ast.Continue, ast.Pass,
    ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare, ast.IfExp, ast.Call, ast.keyword,
    ast.Attribute, ast.Subscript, ast.Slice, ast.Name, ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Set,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.comprehension,
    ast.JoinedStr, ast.FormattedValue, ast.Load, ast.Store,
    ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd, ast.Invert,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot,
}
_FORBIDDEN_MSG = {
    ast.Import: "import não é permitido", ast.ImportFrom: "import não é permitido",
    ast.Lambda: "lambda não é permitido", ast.FunctionDef: "def não é permitido",
    ast.ClassDef: "class não é permitido", ast.AsyncFunctionDef: "def não é permitido",
    ast.Global: "global não é permitido", ast.Nonlocal: "nonlocal não é permitido",
    ast.With: "with não é permitido", ast.Try: "try não é permitido", ast.Raise: "raise não é permitido",
    ast.Delete: "del não é permitido", ast.Yield: "yield não é permitido", ast.Await: "await não é permitido",
    ast.Starred: "* e ** não são permitidos", ast.NamedExpr: ":= não é permitido",
    ast.Return: "return não é permitido (use a variável resultado)",
}

_BINOPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_CMPOPS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b, ast.Is: operator.is_, ast.IsNot: operator.is_not,
}

# Tipos de valor que o código pode manipular diretamente.
_PLAIN = (type(None), bool, int, float, Decimal, str, list, tuple, dict, set, dt.date, dt.datetime,
          dt.timedelta, uuid.UUID)

_DICT_VIEWS = (type({}.keys()), type({}.values()), type({}.items()))

# Métodos liberados por tipo. Nada de format/format_map (leem atributos), nada que receba função.
_METHODS: dict[type, set[str]] = {
    str: {"lower", "upper", "strip", "lstrip", "rstrip", "title", "capitalize", "replace", "split",
          "join", "startswith", "endswith", "zfill", "isdigit", "isalpha", "find", "count", "ljust",
          "rjust", "center", "splitlines"},
    list: {"append", "extend", "index", "count", "pop", "insert", "remove", "copy", "reverse"},
    tuple: {"index", "count"},
    dict: {"get", "keys", "values", "items", "update", "pop", "setdefault", "copy"},
    set: {"add", "discard", "union", "intersection", "difference", "copy"},
    dt.date: {"year", "month", "day", "weekday", "isoformat", "strftime", "replace"},
    dt.datetime: {"year", "month", "day", "hour", "minute", "second", "weekday", "isoformat", "strftime",
                  "date", "replace"},
    dt.timedelta: {"days", "seconds", "total_seconds"},
    Decimal: {"quantize"},
}


class SafeCallable:
    """Função liberada para o código do usuário."""

    def __init__(self, fn, name: str, owner: Any = None):
        self.fn, self.name, self.owner = fn, name, owner

    def __call__(self, *a, **kw):
        if self.owner is not None:
            _precheck(self.owner, self.name, a)
        out = self.fn(*a, **kw)
        if self.owner is not None:
            _check_seq(self.owner)  # list.extend(list) repetido não cresce sem limite
        return out

    def __repr__(self):
        return f"<função {self.name}>"


def _range(*a):
    r = range(*a)
    if len(r) > MAX_SEQ:
        raise SandboxError(f"range grande demais (máximo {MAX_SEQ} itens)")
    return list(r)


def _round(v, nd=0):
    if isinstance(v, Decimal):
        return v.quantize(Decimal(1).scaleb(-int(nd)), rounding=ROUND_HALF_UP)
    return round(v, int(nd))


def _dec(v) -> Decimal:
    try:
        return Decimal(str(v).replace(",", ".")) if not isinstance(v, Decimal) else v
    except InvalidOperation:
        raise SandboxError(f"{v!r} não é um número") from None


def _check_seq(v):
    if isinstance(v, (str, list, tuple, dict, set)) and len(v) > MAX_SEQ:
        raise SandboxError(f"texto ou lista grande demais (máximo {MAX_SEQ})")
    if isinstance(v, int) and not isinstance(v, bool) and v.bit_length() > 4096:
        raise SandboxError("número grande demais")
    return v


def _too_big():
    raise SandboxError(f"texto ou lista grande demais (máximo {MAX_SEQ})")


def _precheck(owner, name: str, args: tuple) -> None:
    """Barra antes de alocar: resultados que passariam do limite nem chegam a ser criados."""
    if isinstance(owner, str):
        if name in ("ljust", "rjust", "center", "zfill") and args and isinstance(args[0], int) and args[0] > MAX_SEQ:
            _too_big()
        if name == "replace" and len(args) >= 2 and isinstance(args[0], str) and isinstance(args[1], str):
            n = owner.count(args[0]) if args[0] else len(owner) + 1
            if len(owner) + n * max(len(args[1]) - len(args[0]), 0) > MAX_SEQ:
                _too_big()
        if name == "join" and args and isinstance(args[0], (list, tuple)):
            items = args[0]
            if len(owner) * len(items) + sum(len(x) for x in items if isinstance(x, str)) > MAX_SEQ:
                _too_big()
    if isinstance(owner, (list, set, dict)) and name in ("extend", "update", "union") and args:
        if hasattr(args[0], "__len__") and len(owner) + len(args[0]) > MAX_SEQ:
            _too_big()


def _safe_sorted(seq, reverse=False):
    return sorted(seq, reverse=bool(reverse))


BUILTINS: dict[str, Any] = {name: SafeCallable(fn, name) for name, fn in {
    "len": len, "abs": abs, "min": min, "max": max, "sum": lambda s, start=0: sum(s, start),
    "round": _round, "int": int, "float": float, "str": str, "bool": bool, "list": list, "dict": dict,
    "tuple": tuple, "set": set, "sorted": _safe_sorted, "range": _range, "enumerate": lambda s: list(enumerate(s)),
    "zip": lambda *s: list(zip(*s)), "any": any, "all": all, "decimal": _dec,
    "hoje": dt.date.today, "agora": lambda: dt.datetime.now(dt.timezone.utc),
    "dias": lambda n: dt.timedelta(days=n), "data": dt.date,
}.items()}
BUILTINS.update({"True": True, "False": False, "None": None})


def _coerce(a, b):
    """Decimal com float vira Decimal (preços são Decimal no banco)."""
    if isinstance(a, Decimal) and isinstance(b, float):
        return a, Decimal(str(b))
    if isinstance(b, Decimal) and isinstance(a, float):
        return Decimal(str(a)), b
    return a, b


class Proxy:
    """Base dos objetos de acesso limitado: só ``_safe_get``/``_safe_set`` são usados."""

    def _safe_get(self, name: str):  # pragma: no cover - sobrescrito
        raise SandboxError(f"atributo {name!r} não existe")

    def _safe_set(self, name: str, value) -> None:
        raise SandboxError(f"não dá para alterar {name!r} aqui")

    def _safe_item(self, key):
        raise SandboxError("este objeto não aceita [ ]")


class Interpreter:
    def __init__(self, names: dict[str, Any], max_steps: int = MAX_STEPS):
        for k, v in names.items():
            _assert_value(v, k)
        self.scope: dict[str, Any] = dict(names)
        self.steps = 0
        self.max_steps = max_steps

    # -- utilidades -------------------------------------------------------
    def tick(self, n: int = 1):
        self.steps += n
        if self.steps > self.max_steps:
            raise SandboxError("o código passou do limite de passos (laço sem fim?)")

    def lookup(self, name: str):
        if name in self.scope:
            return self.scope[name]
        if name in BUILTINS:
            return BUILTINS[name]
        raise SandboxError(f"nome desconhecido: {name}")

    # -- comandos ---------------------------------------------------------
    def run(self, body: list[ast.stmt]):
        for st in body:
            self.stmt(st)

    def stmt(self, n: ast.stmt):
        self.tick()
        if isinstance(n, ast.Expr):
            self.ev(n.value)
        elif isinstance(n, ast.Assign):
            v = self.ev(n.value)
            for t in n.targets:
                self.assign(t, v)
        elif isinstance(n, ast.AugAssign):
            cur = self.ev(_as_load(n.target))
            self.assign(n.target, self.binop(n.op, cur, self.ev(n.value)))
        elif isinstance(n, ast.If):
            self.run(n.body if self.ev(n.test) else n.orelse)
        elif isinstance(n, ast.For):
            it = self.iterable(self.ev(n.iter))
            broke = False
            for item in it:
                self.tick()
                self.assign(n.target, item)
                try:
                    self.run(n.body)
                except _Break:
                    broke = True
                    break
                except _Continue:
                    continue
            if not broke:
                self.run(n.orelse)
        elif isinstance(n, ast.While):
            while self.ev(n.test):
                self.tick()
                try:
                    self.run(n.body)
                except _Break:
                    break
                except _Continue:
                    continue
        elif isinstance(n, ast.Break):
            raise _Break
        elif isinstance(n, ast.Continue):
            raise _Continue
        elif isinstance(n, ast.Pass):
            pass
        else:  # pragma: no cover - barrado em validate()
            raise SandboxError(f"comando não permitido: {type(n).__name__}")

    def assign(self, t: ast.expr, v):
        if isinstance(t, ast.Name):
            if t.id in BUILTINS:
                raise SandboxError(f"não dá para redefinir {t.id}")
            self.scope[t.id] = v
        elif isinstance(t, (ast.Tuple, ast.List)):
            vals = list(self.iterable(v))
            if len(vals) != len(t.elts):
                raise SandboxError("quantidade de valores diferente na atribuição")
            for sub, x in zip(t.elts, vals):
                self.assign(sub, x)
        elif isinstance(t, ast.Subscript):
            obj = self.ev(t.value)
            key = self.ev(t.slice)
            if isinstance(obj, Proxy):
                obj._safe_set(key, v)
            elif isinstance(obj, (list, dict)):
                obj[key] = v
                _check_seq(obj)
            else:
                raise SandboxError("só listas, dicionários e registros aceitam x[...] = valor")
        elif isinstance(t, ast.Attribute):
            obj = self.ev(t.value)
            if not isinstance(obj, Proxy):
                raise SandboxError(f"não dá para alterar o atributo {t.attr}")
            obj._safe_set(t.attr, v)
        else:
            raise SandboxError("atribuição não permitida")

    # -- expressões -------------------------------------------------------
    def iterable(self, v):
        if isinstance(v, Proxy):
            return v._safe_iter() if hasattr(v, "_safe_iter") else self._no_iter()
        if isinstance(v, (list, tuple, set, str, dict)):
            return list(v)
        raise SandboxError("este valor não pode ser percorrido com for")

    def _no_iter(self):
        raise SandboxError("este objeto não pode ser percorrido com for")

    def binop(self, op, a, b):
        a, b = _coerce(a, b)
        if isinstance(op, ast.Pow):
            if isinstance(b, (int, float, Decimal)) and abs(b) > MAX_POW:
                raise SandboxError(f"potência grande demais (máximo {MAX_POW})")
        if isinstance(op, ast.Mult):
            for x, y in ((a, b), (b, a)):
                if isinstance(x, (str, list, tuple)) and isinstance(y, int) and len(x) * max(y, 0) > MAX_SEQ:
                    raise SandboxError(f"texto ou lista grande demais (máximo {MAX_SEQ})")
        if isinstance(a, Proxy) or isinstance(b, Proxy):
            raise SandboxError("operação não permitida com registros")
        if isinstance(a, Decimal) and isinstance(b, float) and not isinstance(b, bool):
            b = Decimal(repr(b))  # dinheiro (Decimal) com número quebrado: conta em Decimal
        elif isinstance(b, Decimal) and isinstance(a, float) and not isinstance(a, bool):
            a = Decimal(repr(a))
        try:
            return _check_seq(_BINOPS[type(op)](a, b))
        except ZeroDivisionError:
            raise SandboxError("divisão por zero") from None
        except (TypeError, InvalidOperation) as e:
            raise SandboxError(f"operação inválida: {e}") from None

    def ev(self, n: ast.expr):  # noqa: C901 - um despacho por tipo de nó
        self.tick()
        if isinstance(n, ast.Constant):
            if isinstance(n.value, (bytes, complex)) or n.value is Ellipsis:
                raise SandboxError("tipo de valor não permitido")
            return n.value
        if isinstance(n, ast.Name):
            return self.lookup(n.id)
        if isinstance(n, ast.BinOp):
            return self.binop(n.op, self.ev(n.left), self.ev(n.right))
        if isinstance(n, ast.UnaryOp):
            v = self.ev(n.operand)
            if isinstance(n.op, ast.Not):
                return not v
            if isinstance(v, Proxy):
                raise SandboxError("operação não permitida com registros")
            return {ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Invert: operator.invert}[type(n.op)](v)
        if isinstance(n, ast.BoolOp):
            if isinstance(n.op, ast.And):
                v = True
                for x in n.values:
                    v = self.ev(x)
                    if not v:
                        return v
                return v
            v = False
            for x in n.values:
                v = self.ev(x)
                if v:
                    return v
            return v
        if isinstance(n, ast.Compare):
            left = self.ev(n.left)
            for op, right_n in zip(n.ops, n.comparators):
                right = self.ev(right_n)
                a, b = _coerce(left, right)
                try:
                    if not _CMPOPS[type(op)](a, b):
                        return False
                except TypeError as e:
                    raise SandboxError(f"comparação inválida: {e}") from None
                left = right
            return True
        if isinstance(n, ast.IfExp):
            return self.ev(n.body) if self.ev(n.test) else self.ev(n.orelse)
        if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            vals = [self.ev(e) for e in n.elts]
            return {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(n)](vals)
        if isinstance(n, ast.Dict):
            if any(k is None for k in n.keys):
                raise SandboxError("** não é permitido")
            return {self.ev(k): self.ev(v) for k, v in zip(n.keys, n.values)}
        if isinstance(n, ast.Subscript):
            obj = self.ev(n.value)
            key = self.ev(n.slice)
            if isinstance(obj, Proxy):
                return _assert_value(obj._safe_item(key), "item")
            if not isinstance(obj, (list, tuple, str, dict)):
                raise SandboxError("este valor não aceita [ ]")
            try:
                return obj[key]
            except (KeyError, IndexError):
                raise SandboxError(f"item {key!r} não existe") from None
            except TypeError as e:
                raise SandboxError(str(e)) from None
        if isinstance(n, ast.Slice):
            return slice(*(self.ev(x) if x is not None else None for x in (n.lower, n.upper, n.step)))
        if isinstance(n, ast.Attribute):
            return self.attr(self.ev(n.value), n.attr)
        if isinstance(n, ast.Call):
            fn = self.ev(n.func)
            args = [self.ev(a) for a in n.args]
            kwargs = {k.arg: self.ev(k.value) for k in n.keywords}
            return self.call(fn, args, kwargs)
        if isinstance(n, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            return self.comp(n)
        if isinstance(n, ast.JoinedStr):
            out, size = [], 0
            for part in n.values:
                if isinstance(part, ast.Constant):
                    out.append(part.value)
                else:
                    v = self.ev(part.value)
                    spec = self.ev(part.format_spec) if part.format_spec else ""
                    if isinstance(v, Proxy):
                        v = str(v)
                    if part.conversion == ord("r"):
                        v = repr(v)
                    if isinstance(spec, str) and any(c.isdigit() for c in spec):
                        width = int("".join(c if c.isdigit() else " " for c in spec).split()[0])
                        if width > MAX_SEQ:
                            _too_big()
                    try:
                        out.append(format(v, spec))
                    except (ValueError, TypeError) as e:
                        raise SandboxError(f"formato inválido: {e}") from None
                size += len(out[-1])
                if size > MAX_SEQ:
                    _too_big()
            return _check_seq("".join(out))
        raise SandboxError(f"expressão não permitida: {type(n).__name__}")  # pragma: no cover

    def attr(self, obj, name: str):
        if name.startswith("_"):
            raise SandboxError("nomes começando com _ não são permitidos")
        if isinstance(obj, Proxy):
            return _assert_value(obj._safe_get(name), name)
        for t, allowed in _METHODS.items():
            if type(obj) is t and name in allowed:
                v = getattr(obj, name)
                return SafeCallable(v, name, owner=obj) if callable(v) else v
        raise SandboxError(f"atributo {name!r} não está disponível")

    def call(self, fn, args, kwargs):
        if not isinstance(fn, SafeCallable):
            raise SandboxError("isso não é uma função que possa ser chamada")
        for v in list(args) + list(kwargs.values()):
            _assert_value(v, "argumento")
        try:
            out = fn(*args, **kwargs)
            if isinstance(out, _DICT_VIEWS):          # d.keys()/values()/items() viram lista (visões não são valores)
                out = list(out)
            return _assert_value(_check_seq(out), fn.name)
        except SandboxError:
            raise
        except (TypeError, ValueError, KeyError, IndexError, AttributeError, InvalidOperation,
                ZeroDivisionError, OverflowError) as e:
            raise SandboxError(f"{fn.name}: {e}") from None

    def comp(self, n):
        saved = dict(self.scope)
        out: list = []
        try:
            def gen(i: int):
                if i == len(n.generators):
                    self.tick()
                    if isinstance(n, ast.DictComp):
                        out.append((self.ev(n.key), self.ev(n.value)))
                    else:
                        out.append(self.ev(n.elt))
                    if len(out) > MAX_SEQ:
                        raise SandboxError(f"lista grande demais (máximo {MAX_SEQ})")
                    return
                g = n.generators[i]
                if g.is_async:
                    raise SandboxError("async não é permitido")
                for item in self.iterable(self.ev(g.iter)):
                    self.assign(g.target, item)
                    if all(self.ev(c) for c in g.ifs):
                        gen(i + 1)
            gen(0)
        finally:
            self.scope = saved
        if isinstance(n, ast.DictComp):
            return dict(out)
        return set(out) if isinstance(n, ast.SetComp) else out


def _as_load(t):
    t2 = ast.parse(ast.unparse(t), mode="eval").body
    return t2


def _assert_value(v, where: str):
    if isinstance(v, (Proxy, SafeCallable, slice)) or isinstance(v, _PLAIN):
        if isinstance(v, (list, tuple, set)):
            for x in v:
                _assert_value(x, where)
        elif isinstance(v, dict):
            for k, x in v.items():
                _assert_value(k, where)
                _assert_value(x, where)
        return v
    raise SandboxError(f"{where}: tipo de valor não permitido ({type(v).__name__})")


def validate(code: str, mode: str = "exec") -> ast.AST:
    """Checa o código sem rodar. Erros em português, com a linha."""
    if not isinstance(code, str) or not code.strip():
        raise SandboxError("o código está vazio")
    if len(code) > MAX_CODE:
        raise SandboxError(f"código longo demais (máximo {MAX_CODE} caracteres)")
    try:
        tree = ast.parse(code, mode=mode)
    except SyntaxError as e:
        raise SandboxError(f"erro de sintaxe na linha {e.lineno}: {e.msg}") from None
    except (RecursionError, MemoryError, ValueError):
        raise SandboxError("código aninhado demais") from None
    for node in ast.walk(tree):
        line = getattr(node, "lineno", None)
        at = f" (linha {line})" if line else ""
        if type(node) in _FORBIDDEN_MSG:
            raise SandboxError(_FORBIDDEN_MSG[type(node)] + at)
        if type(node) not in _ALLOWED:
            raise SandboxError(f"{type(node).__name__} não é permitido{at}")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise SandboxError(f"nomes começando com _ não são permitidos{at}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise SandboxError(f"nomes começando com _ não são permitidos{at}")
        if isinstance(node, ast.keyword) and node.arg is None:
            raise SandboxError(f"** não é permitido{at}")
    return tree


def safe_eval(expr: str, names: dict[str, Any], *, max_steps: int = MAX_STEPS):
    """Avalia UMA expressão (campos calculados)."""
    tree = validate(expr, "eval")
    it = Interpreter(names, max_steps)
    try:
        return it.ev(tree.body)
    except RecursionError:
        raise SandboxError("código aninhado demais") from None


def safe_exec(code: str, names: dict[str, Any], *, max_steps: int = MAX_STEPS) -> dict[str, Any]:
    """Executa comandos (ações do servidor); devolve as variáveis ao final."""
    tree = validate(code, "exec")
    it = Interpreter(names, max_steps)
    try:
        it.run(tree.body)
    except (_Break, _Continue):
        raise SandboxError("break/continue fora de um laço") from None
    except RecursionError:
        raise SandboxError("código aninhado demais") from None
    return it.scope
