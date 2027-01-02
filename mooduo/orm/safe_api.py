"""API limitada que o código do usuário enxerga: ``record``, ``records``, ``env``.

Tudo passa pelo ORM com o ``Environment`` de quem executa, então as regras de
empresa (ORM + RLS) valem igual: o código não vê nem altera o que o usuário
não veria. Não há caminho até a conexão, ao SQL ou a atributos internos.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import psycopg

from . import fields as F
from . import custo_studio_lab as CUSTO_STUDIO
from .domain import DomainError, Filter, Node
from .safe_eval import Proxy, SafeCallable, SandboxError

# Modelos internos que o código do usuário não acessa.
DENIED_MODELS = ("core.user", "core.node", "core.user_company", "sync.", "studio.", "settings.")
DENIED_FIELDS = {"password_hash"}
MAX_SEARCH = 1000


def _erro_banco(e: psycopg.Error) -> str:
    """Erro do PostgreSQL (campo obrigatório, valor fora do formato…) em uma frase para quem escreveu o código."""
    msg = (getattr(getattr(e, "diag", None), "message_primary", None) or str(e)).splitlines()[0]
    return f"não foi possível gravar: {msg}"


def _denied(model: str) -> bool:
    return any(model == d or (d.endswith(".") and model.startswith(d)) for d in DENIED_MODELS)


# --------------------------------------------------------------------------- domínio tipado
_OPS = {
    "=": Filter.eq, "!=": Filter.ne, ">": Filter.gt, ">=": Filter.ge, "<": Filter.lt, "<=": Filter.le,
    "in": Filter.in_, "not in": Filter.not_in, "ilike": Filter.ilike, "contém": Filter.ilike,
}
OP_LABELS = {"=": "é igual a", "!=": "é diferente de", ">": "maior que", ">=": "maior ou igual a",
             "<": "menor que", "<=": "menor ou igual a", "contém": "contém", "in": "é um de",
             "vazio": "está vazio", "preenchido": "está preenchido"}


_NINGUEM = uuid.UUID(int=0)  # id que nunca existe: "meus" sem usuário/parceiro ligado não traz registros


def _placeholder(v, env):
    if v == "$empresa":
        return env.company_id
    if v == "$hoje":
        return dt.date.today()
    if v == "$amanha":
        return dt.date.today() + dt.timedelta(days=1)
    if v == "$inicio_mes":
        return dt.date.today().replace(day=1)
    if v == "$inicio_mes_passado":
        return (dt.date.today().replace(day=1) - dt.timedelta(days=1)).replace(day=1)
    if v == "$inicio_ano":
        return dt.date.today().replace(month=1, day=1)
    if v == "$usuario":
        return env.user_id or _NINGUEM
    if v == "$meu_parceiro":
        # Parceiro ligado ao usuário (vendedor, comprador, técnico...). Sem ligação, o filtro não traz nada.
        row = env.conn.execute("SELECT parceiro_id FROM core_user WHERE id = %s", (env.user_id,)).fetchone() \
            if env.user_id else None
        return (row[0] if row and row[0] else None) or _NINGUEM
    if v in ("$uf_empresa", "$regime_grupo"):
        from mooduo.addons.mooduo_catalogo.models import contexto_fiscal

        uf, reg = contexto_fiscal(env)
        return uf if v == "$uf_empresa" else reg
    return v


def parse_domain(struct, env, model_cls=None) -> Node:
    """Estrutura tipada (JSON) → ``Filter``. Nada de texto avaliado.

    ``[["campo", "op", valor], ...]`` (todas valem) · ``{"ou": [...]}`` · ``{"nao": cond}``.
    Operadores: = != > >= < <= in "not in" contém vazio preenchido. ``"$empresa"`` = empresa ativa.
    Datas: ``"$hoje"``, ``"$amanha"``, ``"$inicio_mes"``, ``"$inicio_mes_passado"``, ``"$inicio_ano"``. Pessoa: ``"$usuario"`` (usuário
    logado) e ``"$meu_parceiro"`` (parceiro ligado ao usuário: vendedor, comprador, técnico).
    """
    if struct in (None, "", [], {}):
        return Filter.TRUE
    if isinstance(struct, dict):
        if "ou" in struct or "or" in struct:
            return Filter.or_(*[parse_domain(x, env, model_cls) for x in (struct.get("ou") or struct.get("or"))])
        if "nao" in struct or "not" in struct:
            return Filter.not_(parse_domain(struct.get("nao") or struct.get("not"), env, model_cls))
        raise DomainError("filtro inválido: use uma lista de condições, {'ou': [...]} ou {'nao': ...}")
    if not isinstance(struct, (list, tuple)):
        raise DomainError("filtro inválido")
    if len(struct) == 3 and isinstance(struct[0], str) and struct[1] in (*_OPS, "vazio", "preenchido"):
        f, op, v = struct
        if model_cls is not None:
            fld = model_cls._fields.get(f)
            if fld is None or not fld.column:
                raise DomainError(f"o filtro usa um campo que não existe ou não é guardado: {f}")
        v = _placeholder(v, env)
        if op == "vazio":
            return Filter.is_null(f)
        if op == "preenchido":
            return Filter.not_null(f)
        if op not in _OPS:
            raise DomainError(f"operador desconhecido no filtro: {op}")
        if op in ("in", "not in"):
            v = [_placeholder(x, env) for x in (v or [])]
        return _OPS[op](f, v)
    return Filter.and_(*[parse_domain(x, env, model_cls) for x in struct])


# --------------------------------------------------------------------------- proxies
class SafeRecords(Proxy):
    """Recordset visto pelo código do usuário (0, 1 ou vários registros)."""

    def __init__(self, recs, *, writable: bool, rows: list[dict] | None = None):
        self._recs = recs  # Model (recordset do ORM)
        self._rows = rows if rows is not None else recs._records
        self._writable = writable

    # leitura
    def _one(self, what: str) -> dict | None:
        if not self._rows:
            return None
        if len(self._rows) > 1:
            raise SandboxError(f"{what}: há {len(self._rows)} registros; percorra com for")
        return self._rows[0]

    def _wrap(self, model: str, ids) -> "SafeRecords":
        env = self._recs.env
        if _denied(model):
            raise SandboxError(f"o modelo {model} não está disponível no código")
        return SafeRecords(env[model].browse([i for i in ids if i]), writable=self._writable)

    def _safe_get(self, name: str):
        cls = type(self._recs)
        methods = {"write": self._write, "archive": self._archive, "mapped": self._mapped,
                   "ensure_one": self._ensure_one}
        if name in methods:
            return SafeCallable(methods[name], name)
        if name == "ids":
            return [r.get("id") for r in self._rows]
        if name in DENIED_FIELDS:
            raise SandboxError(f"o campo {name} não está disponível")
        if name not in cls._fields and name not in ("id", "display_name"):
            raise SandboxError(f"{cls._name} não tem o campo {name!r}")
        CUSTO_STUDIO.validar_campos(self._recs, [name], leitura=True)
        row = self._one(name)
        fld = cls._fields.get(name)
        if row is None:
            return self._wrap(fld.comodel, []) if isinstance(fld, (F.Many2one, F.One2many, F.Many2many)) else None
        if CUSTO_STUDIO.ativo(self._recs) and name == "display_name":
            if cls._name != "core.produto":
                return str(row.get("id"))
            return str(f"[{row.get('sku') or ''}] {row.get('nome') or ''}")
        if name == "display_name" and name not in row:
            return str(row.get(cls._rec_name) or row.get("id"))
        if name not in row and fld is not None and fld.compute is not None:
            row[name] = self._recs._compute_value(fld, row)
        v = row.get(name)
        if isinstance(fld, F.Many2one):
            return self._wrap(fld.comodel, [v] if v else [])
        if isinstance(fld, (F.One2many, F.Many2many)):
            return self._wrap(fld.comodel, v or [])
        if CUSTO_STUDIO.ativo(self._recs):
            from decimal import Decimal
            if type(v) not in (type(None), bool, str, int, float, Decimal, uuid.UUID):
                raise SandboxError("Valor de produto não revisado no Studio.")
        if isinstance(v, (bytes, memoryview)):
            return None
        return v

    def _safe_item(self, key):
        if isinstance(key, int):
            if not -len(self._rows) <= key < len(self._rows):
                raise SandboxError("posição fora da lista")
            return SafeRecords(self._recs, writable=self._writable, rows=[self._rows[key]])
        if isinstance(key, str):
            return self._safe_get(key)
        raise SandboxError("use registros[0] ou registro['campo']")

    def _safe_iter(self):
        return [SafeRecords(self._recs, writable=self._writable, rows=[r]) for r in self._rows]

    def _safe_set(self, name, value):
        self._write({name: value})

    def __len__(self):
        return len(self._rows)

    def __bool__(self):
        return bool(self._rows)

    def __eq__(self, other):
        return isinstance(other, SafeRecords) and self.ids_set() == other.ids_set() and \
            type(self._recs)._name == type(other._recs)._name

    def __hash__(self):
        return hash(tuple(sorted(map(str, self.ids_set()))))

    def ids_set(self):
        return {r.get("id") for r in self._rows}

    def __str__(self):
        cls = type(self._recs)
        if len(self._rows) == 1:
            r = self._rows[0]
            if CUSTO_STUDIO.ativo(self._recs):
                return self._safe_get("display_name")
            return str(r.get("display_name") or r.get(cls._rec_name) or r.get("id"))
        return f"{cls._name}({len(self._rows)})"

    __repr__ = __str__

    # escrita (só em ações do servidor)
    def _need_write(self):
        CUSTO_STUDIO.negar_mutacao_entrada(self._recs)
        if not self._writable:
            raise SandboxError("campos calculados só leem dados; para alterar, use uma ação do servidor")

    def _real(self):
        return self._recs.browse([r["id"] for r in self._rows])

    def _write(self, vals: dict):
        self._need_write()
        if not isinstance(vals, dict):
            raise SandboxError("write espera um dicionário {campo: valor}")
        CUSTO_STUDIO.validar_campos(self._recs, vals)
        clean = {k: (v._rows[0]["id"] if isinstance(v, SafeRecords) and len(v) == 1 else
                     (None if isinstance(v, SafeRecords) else v)) for k, v in vals.items()}
        try:
            with self._recs.env.conn.transaction():      # savepoint: erro do banco não derruba a transação inteira
                real = self._real().write(clean)
        except (ValueError, PermissionError) as e:
            raise SandboxError(str(e)) from None
        except psycopg.Error as e:
            raise SandboxError(_erro_banco(e)) from None
        # O create() que disparou a regra ainda segura a linha antiga: atualiza ela também.
        origem = {r.get("id"): r for r in self._recs._records}
        for new in real._records:
            src = origem.get(new.get("id"))
            if src is not None and src is not new:
                src.update(new)
        for r, new in zip(self._rows, real._records):
            r.update(new)
        return True

    def _archive(self):
        self._need_write()
        self._real().archive()
        return True

    def _mapped(self, name: str):
        out = []
        for r in self._safe_iter():
            out.append(r._safe_get(name))
        return out

    def _ensure_one(self):
        self._one("ensure_one")
        if not self._rows:
            raise SandboxError("nenhum registro")
        return self


class SafeModel(Proxy):
    def __init__(self, env, model: str, *, writable: bool):
        if _denied(model):
            raise SandboxError(f"o modelo {model} não está disponível no código")
        try:
            self._m = env[model]
        except KeyError:
            raise SandboxError(f"modelo desconhecido: {model}") from None
        self._env, self._writable = env, writable

    def _safe_get(self, name: str):
        fns = {"search": self._search, "search_count": self._count, "browse": self._browse, "create": self._create}
        if name in fns:
            return SafeCallable(fns[name], name)
        raise SandboxError(f"atributo {name!r} não existe em env[...]")

    def _search(self, domain=None, limit: int = 80, order: str | None = None):
        dom = parse_domain(domain, self._env, type(self._m))
        CUSTO_STUDIO.validar_consulta(self._m, dom, order)
        limit = max(1, min(int(limit or 80), MAX_SEARCH))
        try:
            return SafeRecords(self._m.search(dom, limit=limit, order=order), writable=self._writable)
        except (DomainError, ValueError) as e:
            raise SandboxError(str(e)) from None

    def _count(self, domain=None):
        dom = parse_domain(domain, self._env, type(self._m))
        CUSTO_STUDIO.validar_consulta(self._m, dom)
        return self._m.search_count(dom)

    def _browse(self, ids):
        ids = ids if isinstance(ids, list) else [ids]
        try:
            return SafeRecords(self._m.browse([uuid.UUID(str(i)) for i in ids]), writable=self._writable)
        except ValueError:
            raise SandboxError("id inválido") from None

    def _create(self, vals: dict):
        CUSTO_STUDIO.negar_mutacao_entrada(self._m)
        if not self._writable:
            raise SandboxError("campos calculados não criam registros")
        if not isinstance(vals, dict):
            raise SandboxError("create espera um dicionário {campo: valor}")
        CUSTO_STUDIO.validar_campos(self._m, vals)
        clean = {k: (v._rows[0]["id"] if isinstance(v, SafeRecords) and len(v) == 1 else v) for k, v in vals.items()}
        try:
            with self._env.conn.transaction():
                return SafeRecords(self._m.create(clean), writable=True)
        except (ValueError, PermissionError) as e:
            raise SandboxError(str(e)) from None
        except psycopg.Error as e:
            raise SandboxError(_erro_banco(e)) from None


class SafeEnv(Proxy):
    def __init__(self, env, *, writable: bool):
        self._env, self._writable = env, writable

    def _safe_item(self, model):
        if not isinstance(model, str):
            raise SandboxError("use env['modelo']")
        return SafeModel(self._env, model, writable=self._writable)

    def _safe_get(self, name: str):
        if name == "company":
            return SafeRecords(self._env.company, writable=False)
        if name == "company_id":
            return self._env.company_id
        raise SandboxError(f"env.{name} não existe (use env['modelo'], env.company)")


def names_for(env, records, *, writable: bool, log: list | None = None) -> dict[str, Any]:
    """Variáveis disponíveis para o código: record, records, env, log()."""
    recs = SafeRecords(records, writable=writable)
    out: dict[str, Any] = {"records": recs, "env": SafeEnv(env, writable=writable)}
    if len(records) == 1:
        out["record"] = recs
    if log is not None:
        def _log(*parts):
            if len(log) < 50:
                log.append(" ".join(str(p) for p in parts)[:500])
            return None
        out["log"] = SafeCallable(_log, "log")
    return out
