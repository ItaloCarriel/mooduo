"""Modelo base do ORM Mooduo.

Padrões do Odoo 19 recriados aqui:

* ``create_batch(rows)`` é a API **primária** de criação (``@api.model_create_multi``);
  ``create(row)`` é só açúcar.
* ``_compute_display_name()`` preenche ``display_name`` (substitui ``name_get()``).
* Buscas recebem filtros tipados (``Filter``), nunca strings.
* Regras de registro por empresa (``ir.rule``) aplicadas pelo ORM **e** pelo
  PostgreSQL (RLS FORCE) — ver ``_rule_domain``.
* Recordsets: iterar devolve registros unitários; ``rec.campo`` lê valores.
"""

from __future__ import annotations

import uuid
from typing import Any, Iterable

from psycopg import sql
from psycopg.rows import dict_row

from .. import clock
from ..uuid7 import uuid7
from . import fields as F
from .domain import Filter, Node, Raw, compile_domain
from .env import AccessError, Environment
from .registry import post_write_hooks, registry

_SYNC_COLUMNS = ("origin_node_id", "version", "hlc", "sync_status", "local_created_at", "local_updated_at")


def computed(*depends: str):
    """Marca um método de cálculo (documentação/introspecção dos ``depends``)."""

    def deco(fn):
        fn._depends = depends
        return fn

    return deco


class Model:
    _name: str = ""
    _table: str = ""
    _description: str = ""
    _order: str = "id"
    _rec_name: str = "nome"
    # Transacional: company_id NOT NULL e sempre dentro de env.company_ids.
    _company_scoped: bool = False
    # Cadastro: company_id NULL = global (``shared``); compartilhamento seletivo.
    _company_shareable: bool = False
    # Possui colunas de sincronização (version, hlc, origin_node_id, ...).
    _sync_columns: bool = False
    # Escritas geram eventos na outbox (se mooduo_sync estiver instalado).
    _sync_publish: bool = False

    _fields: dict[str, F.Field] = {}

    id = F.UUID("ID", readonly=True)

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        flds: dict[str, F.Field] = {}
        for klass in reversed(cls.__mro__):
            for k, v in vars(klass).items():
                if isinstance(v, F.Field):
                    flds[k] = v
        cls._fields = flds
        if cls._name:
            if not cls._table:
                cls._table = cls._name.replace(".", "_")
            registry[cls._name] = cls

    # -- recordset ---------------------------------------------------------------
    def __init__(self, env: Environment, records: list[dict]):
        object.__setattr__(self, "env", env)
        object.__setattr__(self, "_records", records)

    def __iter__(self):
        for r in self._records:
            yield type(self)(self.env, [r])

    def __len__(self):
        return len(self._records)

    def __bool__(self):
        return bool(self._records)

    def __repr__(self):
        return f"{self._name}({', '.join(str(r['id']) for r in self._records)})"

    @property
    def ids(self) -> list[uuid.UUID]:
        return [r["id"] for r in self._records]

    def ensure_one(self) -> "Model":
        if len(self._records) != 1:
            raise ValueError(f"esperado 1 registro, obtidos {len(self._records)}")
        return self

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self._fields or name == "display_name":
            if not self._records:
                return None
            self.ensure_one()
            return self._records[0].get(name)
        raise AttributeError(f"{self._name} não tem o campo {name!r}")

    def __setattr__(self, name: str, value: Any) -> None:
        # Usado pelos métodos de cálculo: rec.display_name = "..."
        if name == "display_name" or name in self._fields:
            self.ensure_one()
            self._records[0][name] = value
        else:
            object.__setattr__(self, name, value)

    def read(self) -> list[dict]:
        return [dict(r) for r in self._records]

    # -- nome de exibição ----------------------------------------------------
    @computed("nome")
    def _compute_display_name(self) -> None:
        for rec in self:
            rec.display_name = str(rec._records[0].get(self._rec_name) or rec.id)

    # -- metadados -------------------------------------------------------------
    @classmethod
    def _column_types(cls) -> dict[str, str]:
        return {n: f.sql_type for n, f in cls._fields.items()}

    def _rule_domain(self) -> Node:
        """Regra de registro global por empresa (semântica de ``ir.rule``)."""
        env = self.env
        cids = list(env.company_ids)
        if self._company_scoped:
            return Filter.in_("company_id", cids)
        if self._company_shareable:
            return Filter.or_(
                Filter.is_null("company_id"),
                Filter.in_("company_id", cids),
                Raw(
                    "EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = %s"
                    " AND c.record_id = t.id AND c.company_id = ANY(%s::uuid[]))",
                    (self._name, cids),
                ),
            )
        return Filter.TRUE

    def _base_domain(self) -> Node:
        if "deleted_at" in self._fields:
            return Filter.is_null("deleted_at")
        return Filter.TRUE

    # -- leitura -----------------------------------------------------------------
    def _select(self, domain: Node, order: str | None, limit: int | None, offset: int | None, count=False):
        types = self._column_types()
        full = Filter.and_(self._rule_domain(), self._base_domain(), domain)
        where, params = compile_domain(full, types)
        if count:
            q = sql.SQL("SELECT count(*) AS n FROM {} t WHERE ").format(sql.Identifier(self._table))
        else:
            q = sql.SQL("SELECT t.* FROM {} t WHERE ").format(sql.Identifier(self._table))
        q = q + sql.SQL(where)
        if not count:
            q = q + sql.SQL(" ORDER BY ") + self._order_sql(order or self._order)
            if limit is not None:
                q = q + sql.SQL(" LIMIT {}").format(sql.Literal(int(limit)))
            if offset:
                q = q + sql.SQL(" OFFSET {}").format(sql.Literal(int(offset)))
        with self.env.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(q, params)
            return cur.fetchall()

    def _order_sql(self, order: str) -> sql.Composable:
        parts = []
        for chunk in order.split(","):
            bits = chunk.strip().split()
            name = bits[0]
            if name not in self._fields:
                raise ValueError(f"ordenação por campo desconhecido: {name}")
            direction = "DESC" if len(bits) > 1 and bits[1].lower() == "desc" else "ASC"
            parts.append(sql.SQL("t.{} " + direction).format(sql.Identifier(name)))
        return sql.SQL(", ").join(parts)

    def _wrap(self, rows: list[dict]) -> "Model":
        rs = type(self)(self.env, rows)
        rs._compute_display_name()
        return rs

    def search(self, domain: Node = Filter.TRUE, *, order: str | None = None, limit: int | None = None,
               offset: int | None = None) -> "Model":
        return self._wrap(self._select(domain, order, limit, offset))

    def search_count(self, domain: Node = Filter.TRUE) -> int:
        return self._select(domain, None, None, None, count=True)[0]["n"]

    def browse(self, ids: Iterable[uuid.UUID]) -> "Model":
        ids = [i if isinstance(i, uuid.UUID) else uuid.UUID(str(i)) for i in ids]
        if not ids:
            return self._wrap([])
        return self.search(Filter.in_("id", ids))

    # -- regras de empresa na escrita ----------------------------------------------
    def _check_company(self, row: dict) -> None:
        env = self.env
        cid = row.get("company_id")
        if self._company_scoped:
            if cid is None:
                raise AccessError(f"{self._name}: company_id é obrigatório em registros transacionais")
            if cid not in env.company_ids:
                raise AccessError(f"{self._name}: empresa {cid} fora das empresas permitidas")
        elif self._company_shareable and cid is not None and cid not in env.company_ids:
            raise AccessError(f"{self._name}: empresa {cid} fora das empresas permitidas")
        for fname, fld in self._fields.items():
            if isinstance(fld, F.Many2one) and fld.check_company and row.get(fname):
                target = env[fld.comodel].browse([row[fname]])
                if not target:
                    raise AccessError(f"{self._name}.{fname}: registro relacionado inacessível")
                tcid = target._records[0].get("company_id")
                if tcid is not None and cid is not None and tcid != cid:
                    raise AccessError(f"{self._name}.{fname}: registro de outra empresa")

    def _prepare_row(self, row: dict) -> dict:
        env = self.env
        row = dict(row)
        unknown = set(row) - set(self._fields) - {"shared"}
        if unknown:
            raise ValueError(f"{self._name}: campos desconhecidos {sorted(unknown)}")
        if self._company_shareable:
            shared = row.pop("shared", None)
            if shared:
                row["company_id"] = None
            elif "company_id" not in row:
                row["company_id"] = env.company_id
        elif self._company_scoped:
            row.setdefault("company_id", env.company_id)
        row.setdefault("id", uuid7())
        if self._sync_columns:
            ts = clock.now()
            row.setdefault("origin_node_id", env.node_id)
            row.setdefault("version", 1)
            row["hlc"] = clock.hlc(env.node_tag)
            row.setdefault("sync_status", "pending")
            row.setdefault("local_created_at", ts)
            row.setdefault("local_updated_at", ts)
        for fname, fld in self._fields.items():
            if fld.generated:
                if fname in row:
                    raise ValueError(f"{self._name}.{fname} é calculado pelo banco")
                continue
            if fname not in row and fld.default is not None:
                row[fname] = fld.get_default(env)
            if fld.required and row.get(fname) in (None, ""):
                raise ValueError(f"{self._name}: campo obrigatório {fname!r}")
        for k, v in list(row.items()):
            if isinstance(self._fields.get(k), F.Json) and v is not None:
                from psycopg.types.json import Jsonb

                row[k] = Jsonb(v)
        self._check_company(row)
        return row

    # -- criação em lote (API primária) ------------------------------------------
    def create_batch(self, rows: list[dict]) -> "Model":
        """Cria vários registros numa única instrução e dispara os ganchos (outbox).

        Tudo acontece na transação corrente: ou entram todos os registros **e**
        seus eventos, ou nada entra.
        """
        if isinstance(rows, dict):
            raise TypeError("create_batch recebe uma lista de dicionários")
        if not rows:
            return self._wrap([])
        for r in rows:
            bad = [k for k in r if k in self._fields and self._fields[k].readonly and k != "id"
                   and not (k == "shared" and self._company_shareable)]
            if bad:
                raise ValueError(f"{self._name}: campos somente leitura {sorted(bad)}")
        prepared = [self._prepare_row(r) for r in rows]
        cols = sorted({c for r in prepared for c in r})
        params: list = []
        tuples = []
        for r in prepared:
            items = []
            for c in cols:
                if c in r:
                    items.append(sql.Placeholder())
                    params.append(r[c])
                else:
                    items.append(sql.SQL("DEFAULT"))
            tuples.append(sql.SQL("(") + sql.SQL(", ").join(items) + sql.SQL(")"))
        q = sql.SQL("INSERT INTO {} ({}) VALUES {} RETURNING *").format(
            sql.Identifier(self._table),
            sql.SQL(", ").join(sql.Identifier(c) for c in cols),
            sql.SQL(", ").join(tuples),
        )
        with self.env.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(q, params)
            created = cur.fetchall()
        rs = self._wrap(created)
        for hook in post_write_hooks:
            hook(rs, "criado")
        return rs

    def create(self, row: dict) -> "Model":
        return self.create_batch([row])

    # -- alteração ---------------------------------------------------------------
    def write(self, vals: dict) -> "Model":
        if not self._records:
            return self
        vals = dict(vals)
        for k in vals:
            if k not in self._fields or self._fields[k].readonly or k == "id":
                raise ValueError(f"{self._name}: campo {k!r} não pode ser alterado")
        return self._do_write(vals, "alterado")

    def archive(self) -> "Model":
        """Arquivamento (*soft delete*): cadastros nunca são apagados fisicamente."""
        if "deleted_at" not in self._fields:
            raise ValueError(f"{self._name} não suporta arquivamento")
        return self._do_write({"deleted_at": clock.now()}, "arquivado")

    def _do_write(self, vals: dict, action: str) -> "Model":
        if not self._records:
            return self
        if "company_id" in vals:
            for rec in self:
                rec._check_company({**rec._records[0], "company_id": vals["company_id"]})
        sets = [sql.SQL("{} = %s").format(sql.Identifier(k)) for k in vals]
        params: list = list(vals.values())
        if self._sync_columns:
            sets += [
                sql.SQL("version = version + 1"),
                sql.SQL("hlc = %s"),
                sql.SQL("local_updated_at = %s"),
                sql.SQL("sync_status = 'pending'"),
            ]
            params += [clock.hlc(self.env.node_tag), clock.now()]
        rule_sql, rule_params = compile_domain(
            Filter.and_(self._rule_domain(), Filter.in_("id", self.ids)), self._column_types()
        )
        q = sql.SQL("UPDATE {} t SET {} WHERE ").format(
            sql.Identifier(self._table), sql.SQL(", ").join(sets)
        ) + sql.SQL(rule_sql) + sql.SQL(" RETURNING *")
        with self.env.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(q, params + rule_params)
            updated = cur.fetchall()
        if len(updated) != len(self._records):
            raise AccessError(f"{self._name}: registros inacessíveis para alteração")
        rs = self._wrap(updated)
        for hook in post_write_hooks:
            hook(rs, action)
        object.__setattr__(self, "_records", rs._records)
        return self

    # -- payload de sincronização ------------------------------------------------
    def _sync_payload(self) -> dict:
        self.ensure_one()
        r = self._records[0]
        return {k: r.get(k) for k in self._fields if k in r}
