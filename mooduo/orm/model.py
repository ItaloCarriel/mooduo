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
from .registry import post_write_hooks, pre_write_hooks, registry

# Tipos em que '' (campo vazio da tela) não é valor válido no banco: grava NULL em vez de estourar
# "invalid input syntax for type numeric/integer/uuid/date".
# Precisão real das colunas numéricas/inteiras, por tabela (lida do banco uma vez por processo).
_COLUNAS_NUMERICAS: dict[str, dict[str, tuple[int, int] | int]] = {}
_BITS_INTEIRO = {"smallint": 16, "integer": 32, "bigint": 64}

_VAZIO_E_NULO = frozenset({"integer", "float", "numeric", "monetary", "date", "datetime", "many2one", "uuid"})
_SYNC_COLUMNS = ("origin_node_id", "version", "hlc", "sync_status", "local_created_at", "local_updated_at")
_CONFIG_CONTABIL_LAB = frozenset({"fin.conta", "fin.grupo_conta", "fin.diario", "fin.regra_contabil"})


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
    # Campos que são segredo (senha, token): nunca entram no payload do evento de sync (ver mooduo/segredos.py).
    _sync_segredos: tuple = ()
    # Linhas de grade (one2many editável): apagadas de verdade e enviadas dentro do
    # evento do registro pai (não têm evento próprio).
    _embedded: bool = False
    # Ganchos fn(model, vals, rec) -> vals, chamados antes de gravar (rec=None na criação).
    _vals_hooks: list = []
    # Modelos sem deleted_at arquivam desligando este campo booleano.
    _active_field: str = "ativo"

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
        if "_vals_hooks" not in vars(cls):
            cls._vals_hooks = list(getattr(cls, "_vals_hooks", []))
        cls._setup_fields()
        if cls._name:
            if not cls._table:
                cls._table = cls._name.replace(".", "_")
            registry[cls._name] = cls

    @classmethod
    def _setup_fields(cls) -> None:
        """Listas por tipo de recurso (recalculadas quando o Studio muda campos)."""
        fl = cls._fields.values()
        cls._f_computed = [f for f in fl if f.compute is not None and not f.store]
        cls._f_stored_computed = [f for f in fl if f.compute is not None and f.store]
        cls._f_company_dep = [f for f in fl if f.company_dependent]
        cls._f_m2m = [f for f in fl if isinstance(f, F.Many2many)]
        cls._f_o2m = [f for f in fl if isinstance(f, F.One2many)]
        cls._f_custom_typed = [f for f in fl if f.custom or isinstance(f, F.Selection)]

    @classmethod
    def _add_field(cls, name: str, fld: F.Field) -> None:
        fld.__set_name__(cls, name)
        setattr(cls, name, fld)
        cls._fields = {**cls._fields, name: fld}
        cls._setup_fields()

    @classmethod
    def _remove_field(cls, name: str) -> None:
        if name in vars(cls):
            delattr(cls, name)
        cls._fields = {k: v for k, v in cls._fields.items() if k != name}
        cls._setup_fields()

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
        if self._custo_consulta_no_lab():
            from .custo_consulta_lab import projetar_leitura

            return projetar_leitura(self)
        from . import custo_compras_lab, custo_entrada_lab, custo_estoque_lab
        if custo_estoque_lab.ativo(self):
            return custo_estoque_lab.projetar(self)
        if custo_compras_lab.ativo(self):
            return custo_compras_lab.projetar(self)
        if custo_entrada_lab.ativo(self):
            return custo_entrada_lab.projetar(self)
        return [dict(r) for r in self._records]

    def _custo_consulta_no_lab(self) -> bool:
        if self._name != "core.produto":
            return False
        from .operacoes import modo_lab

        return modo_lab(self.env.conn)

    # -- nome de exibição ----------------------------------------------------
    @computed("nome")
    def _compute_display_name(self) -> None:
        for rec in self:
            rec.display_name = str(rec._records[0].get(self._rec_name) or rec.id)

    # -- metadados -------------------------------------------------------------
    @classmethod
    def _column_types(cls) -> dict[str, str]:
        return {n: f.column_sql_type for n, f in cls._fields.items() if f.column}

    def _regra_final(self, perm: str = "read") -> Node:
        """Regras de registro de verdade: a de empresa (``_rule_domain``) e as do controle de acesso por grupos (``ir.rule``).

        Antes de tudo confere a permissão do modelo (ver, alterar, criar ou arquivar)."""
        self.env.acesso.exigir(self._name, perm)
        if self._name == "svc.evento" and perm in ("write", "unlink"):
            from .tecnico_servico_lab import conferir_evento

            conferir_evento(self)
        regra = Filter.and_(self._rule_domain(), self.env.acesso.dominio(self, perm))
        if perm == "read" or (self._name in ("svc.ordem", "svc.anexo", "svc.apontamento", "svc.ordem_check") and perm in ("write", "unlink")):
            from .tecnico_servico_lab import MODELOS, dominio_leitura

            if self._name in MODELOS:
                regra = Filter.and_(regra, dominio_leitura(self))
        return regra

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
        if self._custo_consulta_no_lab():
            from .custo_consulta_lab import escopar_consulta

            domain = escopar_consulta(self, domain, order=None if count else (order or self._order))
        from . import custo_compras_lab, custo_entrada_lab, custo_estoque_lab
        if custo_estoque_lab.ativo(self):
            domain = custo_estoque_lab.escopar(self, domain, order=None if count else (order or self._order))
        if custo_compras_lab.ativo(self):
            domain = custo_compras_lab.escopar(self, domain, order=None if count else (order or self._order))
        if custo_entrada_lab.ativo(self):
            if self._name in custo_entrada_lab.MODELOS_FINANCEIROS_RESTRITOS and order is None:
                # O nome da fatura/boletos pode conter texto de origem não revisado.
                order = "id"
            domain = custo_entrada_lab.escopar(self, domain, order=None if count else (order or self._order))
        full = Filter.and_(self._regra_final("read"), self._base_domain(), domain)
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
        if rows:
            self._load_extras(rows)
        rs._compute_display_name()
        return rs

    # -- campos especiais: por empresa, relações N, calculados ------------------
    def _load_extras(self, rows: list[dict]) -> None:
        """Carrega grades e relações do registro: fazem parte dele, então não pedem a permissão de leitura dos cadastros ligados."""
        with self.env.acesso.interno():
            self._load_extras_de_verdade(rows)

    def _load_extras_de_verdade(self, rows: list[dict]) -> None:
        cls, env = type(self), self.env
        for f in cls._f_company_dep:
            key = str(env.company_id) if env.company_id else None
            for r in rows:
                raw = r.get(f.name)
                if isinstance(raw, dict):
                    r.setdefault("__raw__", {})[f.name] = raw
                    val = raw.get(key) if key else None
                    if val is None:
                        val = f.get_default(env)
                    try:
                        r[f.name] = f.convert(val)
                    except ValueError:
                        r[f.name] = None
        ids = [r["id"] for r in rows if r.get("id")]
        for f in cls._f_m2m:
            with env.conn.cursor() as cur:
                cur.execute(sql.SQL("SELECT {a}, {b} FROM {t} WHERE {a} = ANY(%s)").format(
                    a=sql.Identifier(f.column1), b=sql.Identifier(f.column2), t=sql.Identifier(f.relation)), (ids,))
                pairs = cur.fetchall()
            # só os ids visíveis: sem carregar os extras do outro lado (N:N nos dois lados não pode recursar)
            visible = ({r["id"] for r in env[f.comodel]._select(Filter.in_("id", list({b for _a, b in pairs})), None, None, None)}
                       if pairs else set())
            by: dict = {}
            for a, b in pairs:
                if b in visible:
                    by.setdefault(a, []).append(b)
            for r in rows:
                r[f.name] = by.get(r.get("id"), [])
        for f in cls._f_o2m:
            by = {}
            for child in env[f.comodel].search(Filter.in_(f.inverse, ids), limit=5000) if ids else []:
                by.setdefault(child._records[0].get(f.inverse), []).append(child.id)
            for r in rows:
                r[f.name] = by.get(r.get("id"), [])
        for f in cls._f_computed:
            for r in rows:
                if f.name not in r:
                    try:
                        r[f.name] = self._compute_value(f, r)
                    except ValueError:
                        r[f.name] = None

    def _compute_value(self, fld: F.Field, row: dict):
        """Calcula um campo para uma linha (expressão segura ou função Python)."""
        busy = row.setdefault("__computing__", set())
        if fld.name in busy:
            raise ValueError(f"{fld.string}: o cálculo depende dele mesmo")
        busy.add(fld.name)
        try:
            one = type(self)(self.env, [row])
            if callable(fld.compute):
                v = fld.compute(one)
            else:
                from .safe_api import SafeRecords, names_for
                from .safe_eval import SandboxError, safe_eval

                try:
                    v = safe_eval(fld.compute, names_for(self.env, one, writable=False))
                except SandboxError as e:
                    raise ValueError(f"{fld.string}: o cálculo falhou ({e}).") from None
                if isinstance(v, SafeRecords):
                    ids = [r.get("id") for r in v._rows]
                    v = ids if isinstance(fld, F.Many2many) else (ids[0] if ids else None)
            return fld.convert(v)
        finally:
            busy.discard(fld.name)
            if not busy:
                row.pop("__computing__", None)

    def _store_computed(self, flds: list, rows: list[dict]) -> None:
        """Recalcula campos calculados guardados e grava só o que mudou (sem novo evento)."""
        for r in rows:
            changes = {}
            for f in flds:
                v = self._compute_value(f, r)
                if v != r.get(f.name):
                    changes[f.name] = v
            if changes:
                sets = sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(k)) for k in changes)
                self.env.conn.execute(sql.SQL("UPDATE {} SET {} WHERE id = %s").format(
                    sql.Identifier(self._table), sets), [*changes.values(), r["id"]])
                r.update(changes)

    def _recompute_dependents(self, ids: list, _depth: int = 0) -> None:
        """Campos guardados de OUTROS modelos que dependem deste via many2one (``parceiro_id.nome``)."""
        if _depth > 3 or not ids:
            return
        for cls in list(registry.values()):
            for f in cls._f_stored_computed:
                for dep in f.depends:
                    head, _, rest = dep.partition(".")
                    m2o = cls._fields.get(head)
                    if rest and isinstance(m2o, F.Many2one) and m2o.comodel == self._name:
                        recs = self.env[cls._name].search(Filter.in_(head, ids), limit=5000)
                        if recs:
                            recs._store_computed([f], recs._records)
                            recs._recompute_dependents(recs.ids, _depth + 1)

    def _json_value(self, v):
        import datetime as _dt
        from decimal import Decimal as _D

        if isinstance(v, (_D, uuid.UUID)):
            return str(v)
        if isinstance(v, (_dt.date, _dt.datetime)):
            return v.isoformat()
        return v

    def _set_m2m(self, fld: F.Many2many, rid, ids: list) -> None:
        ids = fld.convert(ids)
        if ids and len(self.env[fld.comodel].browse(ids)) != len(set(ids)):
            raise AccessError(f"{self._name}.{fld.name}: registro relacionado inacessível")
        conn = self.env.conn
        t, a, b_ = sql.Identifier(fld.relation), sql.Identifier(fld.column1), sql.Identifier(fld.column2)
        conn.execute(sql.SQL("DELETE FROM {} WHERE {} = %s").format(t, a), (rid,))
        for b in dict.fromkeys(ids):
            conn.execute(sql.SQL("INSERT INTO {} ({}, {}) VALUES (%s, %s)").format(t, a, b_), (rid, b))

    def search(self, domain: Node = Filter.TRUE, *, order: str | None = None, limit: int | None = None,
               offset: int | None = None) -> "Model":
        return self._wrap(self._select(domain, order, limit, offset))

    def sum_of(self, field: str, domain: Node = Filter.TRUE):
        """Soma de um campo numérico no banco, respeitando as regras de empresa (sem carregar os registros)."""
        if field not in self._fields or not self._fields[field].column:
            raise ValueError(f"somar por campo desconhecido: {field}")
        if self._custo_consulta_no_lab():
            from .custo_consulta_lab import escopar_consulta

            domain = escopar_consulta(self, domain, soma=field)
        from . import custo_compras_lab, custo_entrada_lab, custo_estoque_lab
        if custo_estoque_lab.ativo(self):
            domain = custo_estoque_lab.escopar(self, domain, soma=field)
        if custo_compras_lab.ativo(self):
            domain = custo_compras_lab.escopar(self, domain, soma=field)
        if custo_entrada_lab.ativo(self):
            domain = custo_entrada_lab.escopar(self, domain, soma=field)
        full = Filter.and_(self._regra_final("read"), self._base_domain(), domain)
        where, params = compile_domain(full, self._column_types())
        q = sql.SQL("SELECT coalesce(sum(t.{}), 0) FROM {} t WHERE ").format(
            sql.Identifier(field), sql.Identifier(self._table)) + sql.SQL(where)
        return self.env.conn.execute(q, params).fetchone()[0]

    def search_count(self, domain: Node = Filter.TRUE) -> int:
        return self._select(domain, None, None, None, count=True)[0]["n"]

    def browse(self, ids: "Iterable[uuid.UUID] | uuid.UUID | str | None") -> "Model":
        """Registros pelos ids. Aceita uma lista de ids ou um id só (``uuid.UUID`` ou texto) — rota que recebe
        ``{id}: uuid.UUID`` e chama ``browse(id)`` não pode virar 500 (bug #234)."""
        if ids is None:
            ids = []
        elif isinstance(ids, (uuid.UUID, str, bytes)):
            ids = [ids]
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
            if not fld.column:
                if fname in row:
                    raise ValueError(f"{self._name}.{fname} não é gravado diretamente")
                continue
            if fname not in row and fld.default is not None and fld.compute is None:
                row[fname] = fld.get_default(env)
            if fname in row and fld in self._f_custom_typed:
                row[fname] = fld.convert(row[fname])
            elif fname in row and row[fname] == "" and fld.ttype in _VAZIO_E_NULO:
                row[fname] = None
        if self._f_stored_computed:
            typed = dict(row)  # o cálculo enxerga os valores já convertidos (ex.: "10,00" → Decimal)
            for fname, v in row.items():
                fld = self._fields.get(fname)
                if (fld is not None and fld.column and fld not in self._f_custom_typed and isinstance(v, str)
                        and fld.ttype in ("integer", "float", "numeric", "monetary", "date", "datetime")):
                    try:
                        typed[fname] = fld.convert(v)
                    except (ValueError, ArithmeticError, TypeError):
                        pass
            for fld in self._f_stored_computed:
                row[fld.name] = typed[fld.name] = self._compute_value(fld, typed)
        for fname, fld in self._fields.items():
            if fld.column and not fld.generated and fld.required and fld.compute is None and row.get(fname) in (None, ""):
                raise ValueError(f"{self._name}: campo obrigatório {fname!r}" if not fld.custom
                                 else f"Preencha o campo {fld.string}.")
        row.pop("__computing__", None)
        self._check_ranges(row)
        for fld in self._f_company_dep:
            if fld.name in row:
                if env.company_id is None:
                    raise AccessError(f"{fld.string}: escolha uma empresa ativa para gravar este valor")
                from psycopg.types.json import Jsonb

                row[fld.name] = Jsonb({str(env.company_id): self._json_value(row[fld.name])})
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
        self.env.acesso.exigir(self._name, "create")
        from .caixa_registro_lab import validar_criacao

        validar_criacao(self, rows)
        if self._name == "rest.pagamento":
            from .rest_pagamento_lab import validar_criacao as validar_pagamento

            validar_pagamento(self, rows)
        if self._name == "rest.comanda_item":
            from .operacoes import modo_lab
            from .rest_comanda_lab import validar_itens_criacao

            if modo_lab(self.env.conn):
                with self.env.conn.transaction():
                    validar_itens_criacao(self, rows)
                    return self._create_batch_vals(rows)
        if self._name == "rest.comanda":
            from .operacoes import modo_lab
            from .rest_pagamento_lab import validar_grade_comanda
            from .rest_comanda_lab import validar_criacao as validar_estado_comanda

            if modo_lab(self.env.conn):
                with self.env.conn.transaction():
                    for row in rows:
                        validar_grade_comanda(self, row)
                        validar_estado_comanda(self, row)
                    return self._create_batch_vals(rows)
        if self._name in ("svc.anexo", "svc.apontamento", "svc.ordem_check"):
            from .tecnico_servico_lab import linha_execucao_ativa, conferir_pais_execucao

            if linha_execucao_ativa(self):
                with self.env.conn.transaction():
                    conferir_pais_execucao(self, rows)
                    return self._create_batch_vals(rows)
        if self._name == "svc.ordem_tecnico":
            from .operacoes import modo_lab
            from .tecnico_servico_lab import conferir_vinculo

            if modo_lab(self.env.conn):
                with self.env.conn.transaction():
                    for row in rows:
                        conferir_vinculo(self, row, criacao=True)
                    return self._create_batch_vals(rows)
        if self._name == "svc.papel":
            from .operacoes import modo_lab
            from .papel_servico_lab import validar_criacao

            if modo_lab(self.env.conn):
                with self.env.conn.transaction():
                    validar_criacao(self, rows)
                    return self._create_batch_vals(rows)
        if self._name == "fin.regra_contabil":
            from .regra_contabil_lab import validar_criacao

            validar_criacao(self, rows)
        if self._name == "core.parceiro":
            from .credito_cliente_lab import ativo, validar_criacao

            if ativo(self):
                with self.env.conn.transaction():
                    validar_criacao(self, rows)
                    return self._create_batch_vals(rows)
        if self._name == "venda.pedido":
            from .desconto_pedido_lab import ativo, validar_criacao

            if ativo(self):
                with self.env.conn.transaction():
                    validar_criacao(self, rows)
                    return self._create_batch_vals(rows)
        if self._name == "venda.item":
            from .desconto_item_lab import ativo, validar_criacao

            if ativo(self):
                with self.env.conn.transaction():
                    validar_criacao(self, rows)
                    return self._create_batch_vals(rows)
        if self._name in ("svc.ordem", "svc.item"):
            from .desconto_servico_lab import ativo, validar_criacao

            if ativo(self):
                with self.env.conn.transaction():
                    validar_criacao(self, rows)
                    return self._create_batch_vals(rows)
        if self._custo_consulta_no_lab():
            from .custo_escrita_lab import validar_entrada

            with self.env.conn.transaction():
                for row in rows:
                    validar_entrada(self, row)
                return self._create_batch_vals(rows, custo_lab=True)
        return self._create_batch_vals(rows)

    def _create_batch_vals(self, rows, *, custo_lab=False, evento_nativo=False):
        if self._name == "svc.evento":
            from .tecnico_servico_lab import conferir_evento

            conferir_evento(self, nativo=evento_nativo)
        if self._name == "rest.comanda_item":
            from .rest_comanda_lab import validar_itens_criacao

            validar_itens_criacao(self, rows)
        if self._name == "rest.comanda":
            from .rest_pagamento_lab import validar_grade_comanda
            from .rest_comanda_lab import validar_criacao as validar_estado_comanda

            for row in rows:
                validar_grade_comanda(self, row)
                validar_estado_comanda(self, row)
        for r in rows:
            bad = [k for k in r if k in self._fields and self._fields[k].readonly and k != "id"
                   and not (k == "shared" and self._company_shareable)]
            if bad:
                raise ValueError(f"{self._name}: campos somente leitura {sorted(bad)}")
        if self._vals_hooks:
            rows = [self._run_vals_hooks(dict(r), None) for r in rows]
        if self._name == "rest.comanda_item":
            from .rest_comanda_lab import validar_itens_criacao

            validar_itens_criacao(self, rows)
        if self._name == "rest.comanda":
            from .rest_pagamento_lab import validar_grade_comanda
            from .rest_comanda_lab import validar_criacao as validar_estado_comanda

            for row in rows:
                validar_grade_comanda(self, row)
                validar_estado_comanda(self, row)
        if custo_lab:
            from .custo_escrita_lab import validar_resultado_cost_inputs

            for row in rows:
                validar_resultado_cost_inputs(self, row)
        m2m_names = {f.name for f in self._f_m2m} | {f.name for f in self._f_o2m}
        m2m_vals = [{k: v for k, v in r.items() if k in m2m_names} for r in rows]
        rows = [{k: v for k, v in r.items() if k not in m2m_names} for r in rows]
        prepared = [self._prepare_row(r) for r in rows]
        if self._name == "rest.comanda_item":
            from .rest_comanda_lab import validar_itens_criacao

            validar_itens_criacao(self, prepared)
        if self._name == "rest.comanda":
            from .rest_comanda_lab import validar_criacao as validar_estado_comanda

            for row in prepared:
                validar_estado_comanda(self, row)
        if self._name in ("svc.anexo", "svc.apontamento", "svc.ordem_check"):
            from .tecnico_servico_lab import conferir_pais_execucao

            conferir_pais_execucao(self, prepared)
        if self._name == "core.parceiro":
            from .credito_cliente_lab import validar_criacao

            validar_criacao(self, prepared)
        if self._name == "venda.pedido":
            from .desconto_pedido_lab import validar_criacao

            validar_criacao(self, prepared)
        if self._name == "venda.item":
            from .desconto_item_lab import validar_criacao

            validar_criacao(self, prepared)
        if self._name in ("svc.ordem", "svc.item"):
            from .desconto_servico_lab import validar_criacao

            validar_criacao(self, prepared, preparado=True)
        if self._name == "svc.papel":
            from .papel_servico_lab import validar_criacao

            validar_criacao(self, prepared)
        if self._name == "svc.ordem_tecnico":
            from .tecnico_servico_lab import conferir_vinculo

            for row in prepared:
                conferir_vinculo(self, row, criacao=True)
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
        for row, extra in zip(created, m2m_vals):
            for k, v in extra.items():
                if isinstance(self._fields[k], F.One2many):
                    self._apply_o2m(self._fields[k], row["id"], v)
                else:
                    self._set_m2m(self._fields[k], row["id"], v)
        rs = self._wrap(created)
        with self.env.acesso.sistema():          # efeitos automáticos rodam como o sistema
            for hook in post_write_hooks:
                hook(rs, "criado")
        rs._recompute_dependents([r.get('id') for r in rs._records if r.get('id')])
        return rs

    def create(self, row: dict) -> "Model":
        return self.create_batch([row])

    # -- alteração ---------------------------------------------------------------
    def write(self, vals: dict) -> "Model":
        if not self._records:
            return self
        if self._custo_consulta_no_lab():
            from .custo_escrita_lab import travar_reler, validar_entrada

            with self.env.conn.transaction():
                self.env.acesso.exigir(self._name, "write")
                validar_entrada(self, vals)
                atual = travar_reler(self)
                atual._write_vals(vals, custo_lab=True)
                object.__setattr__(self, "_records", atual._records)
                return self
        return self._write_vals(vals)

    def _write_vals(self, vals, *, custo_lab=False):
        from .operacoes import modo_lab

        # No laboratório, validar a ACL do modelo antes dos ganchos de
        # valores, que podem executar como sistema. A regra de registro
        # e o RLS continuam a ser aplicados ao UPDATE em _do_write.
        if modo_lab(self.env.conn):
            self.env.acesso.exigir(self._name, "write")
            from .caixa_registro_lab import validar_mutacao

            validar_mutacao(self, "write", vals)
            if self._name == "rest.pagamento":
                from .rest_pagamento_lab import validar_mutacao as validar_pagamento

                validar_pagamento(self, "write", vals)
            if self._name == "rest.comanda_item":
                from .rest_comanda_lab import validar_itens_mutacao

                with self.env.conn.transaction():
                    validar_itens_mutacao(self, vals, "write", 0)
                    return self._write_vals_impl(vals, custo_lab=custo_lab)
            if self._name == "rest.comanda":
                from .rest_pagamento_lab import validar_grade_comanda
                from .rest_comanda_lab import validar_mutacao as validar_estado_comanda

                with self.env.conn.transaction():
                    validar_grade_comanda(self, vals)
                    validar_estado_comanda(self, vals, 0)
                    return self._write_vals_impl(vals, custo_lab=custo_lab)
            if self._name == "svc.evento":
                from .tecnico_servico_lab import conferir_evento

                conferir_evento(self)
            if self._name in ("svc.anexo", "svc.apontamento", "svc.ordem_check"):
                from .tecnico_servico_lab import linha_execucao_ativa, conferir_mutacao_execucao

                if linha_execucao_ativa(self):
                    with self.env.conn.transaction():
                        conferir_mutacao_execucao(self, vals, "write")
                        return self._write_vals_impl(vals, custo_lab=custo_lab)
            if self._name in ("svc.ordem", "svc.ordem_tecnico"):
                from .tecnico_servico_lab import conferir_vinculo

                conferir_vinculo(self, vals)
                if self._name == "svc.ordem_tecnico":
                    with self.env.conn.transaction():
                        self._travar_regra_mutacao_lab("write")
                        return self._write_vals_impl(vals, custo_lab=custo_lab)
            if self._name == "svc.papel":
                from .papel_servico_lab import validar_mutacao

                with self.env.conn.transaction():
                    atual = validar_mutacao(self, vals, "write")
                    atual._write_vals_impl(vals, custo_lab=custo_lab)
                    object.__setattr__(self, "_records", atual._records)
                    return self
            if self._name == "core.parceiro":
                from .credito_cliente_lab import ativo, validar_mutacao

                if ativo(self):
                    with self.env.conn.transaction():
                        validar_mutacao(self, vals)
                        return self._write_vals_impl(vals, custo_lab=custo_lab)
            if self._name == "venda.pedido":
                from .desconto_pedido_lab import ativo, validar_mutacao

                if ativo(self):
                    with self.env.conn.transaction():
                        validar_mutacao(self, vals)
                        return self._write_vals_impl(vals, custo_lab=custo_lab)
            if self._name == "venda.item":
                from .desconto_item_lab import ativo, validar_mutacao

                if ativo(self):
                    with self.env.conn.transaction():
                        validar_mutacao(self, vals)
                        return self._write_vals_impl(vals, custo_lab=custo_lab)
            if self._name in ("svc.ordem", "svc.item"):
                from .desconto_servico_lab import ativo, validar_mutacao

                if ativo(self):
                    with self.env.conn.transaction():
                        if self._name == "svc.ordem" and self.env.user_id is not None:
                            self._travar_regra_mutacao_lab("write")
                        atual = validar_mutacao(self, vals)
                        atual._write_vals_impl(vals, custo_lab=custo_lab)
                        object.__setattr__(self, "_records", atual._records)
                        return self
            if self._name in _CONFIG_CONTABIL_LAB:
                with self.env.conn.transaction():
                    self._travar_regra_mutacao_lab("write")
                    if self._name == "fin.regra_contabil":
                        from .regra_contabil_lab import validar_mutacao

                        validar_mutacao(self, vals, "write")
                    elif self._name == "fin.diario":
                        from .diario_lab import validar_mutacao

                        validar_mutacao(self, vals, "write", "alterado")
                    elif self._name == "fin.conta":
                        from .conta_nota_lab import editar, precisa_proteger

                        if precisa_proteger(vals):
                            # O hook da conta deriva valores da linha. Releia sob
                            # o lock nativo, sem usar uma versão antiga do registro.
                            atual = self.browse(self.ids)
                            if set(atual.ids) != set(self.ids):
                                raise AccessError("Você não tem permissão para editar esta nota da conta.")
                            with editar(atual, vals):
                                atual._write_vals_impl(vals, custo_lab=custo_lab)
                            object.__setattr__(self, "_records", atual._records)
                            return self
                    return self._write_vals_impl(vals, custo_lab=custo_lab)
        return self._write_vals_impl(vals, custo_lab=custo_lab)

    def _write_vals_impl(self, vals, *, custo_lab=False):
        if self._name == "svc.evento":
            from .tecnico_servico_lab import conferir_evento

            conferir_evento(self)
        vals = dict(vals)
        for k in vals:
            if k not in self._fields or self._fields[k].readonly or k == "id":
                raise ValueError(f"{self._name}: campo {k!r} não pode ser alterado")
            fld = self._fields[k]
            if vals[k] == "" and fld.ttype in _VAZIO_E_NULO and fld not in self._f_custom_typed:
                vals[k] = None
            if fld in self._f_custom_typed:
                vals[k] = fld.convert(vals[k])
                if fld.required and vals[k] in (None, "") and not isinstance(fld, F.Boolean):
                    raise ValueError(f"Preencha o campo {fld.string}.")
        if self._vals_hooks:
            if len(self._records) > 1:
                for rec in self:
                    if custo_lab:
                        rec._write_vals(vals, custo_lab=True)
                    else:
                        rec.write(vals)
                object.__setattr__(self, "_records", self.browse(self.ids)._records)
                return self
            vals = self._run_vals_hooks(vals, self)
        if custo_lab:
            from .custo_escrita_lab import validar_resultado_cost_inputs

            validar_resultado_cost_inputs(self, vals, self._records[0])
        refs = [k for k in vals if isinstance(self._fields.get(k), F.Many2one) and self._fields[k].check_company]
        if refs and "company_id" not in vals:
            for rec in self:  # a busca só escolhe registros que existem e que esta empresa enxerga
                rec._check_company({**rec._records[0], **{k: vals[k] for k in refs}})
        return self._do_write(vals, "alterado")

    def _run_vals_hooks(self, vals: dict, rec) -> dict:
        with self.env.acesso.sistema():          # efeitos automáticos rodam como o sistema
            for hook in self._vals_hooks:
                vals = hook(self, vals, rec)
        return vals

    # -- grades (one2many editável) ----------------------------------------------
    def _apply_o2m(self, fld: F.One2many, parent_id, cmds) -> None:
        """Comandos: dict ou ("create", vals), ("update", id, vals), ("delete", id)."""
        child = self.env[fld.comodel]
        for cmd in cmds or []:
            if isinstance(cmd, dict):
                cmd = ("create", cmd)
            op = cmd[0]
            if op == "create":
                vals = dict(cmd[1])
                vals[fld.inverse] = parent_id
                child.create(vals)
                continue
            if op == "link":                       # liga um registro que já existe (ex.: um CEST) a este pai
                outro = child.search(Filter.eq("id", uuid.UUID(str(cmd[1]))))
                if not outro:
                    raise AccessError(f"{fld.string}: registro inexistente ou de outra empresa")
                outro.write({fld.inverse: parent_id})
                continue
            line = child.search(Filter.and_(Filter.eq("id", uuid.UUID(str(cmd[1]))), Filter.eq(fld.inverse, parent_id)))
            if not line:
                raise AccessError(f"{fld.string}: linha inexistente ou de outro registro")
            if op == "update":
                vals = {k: v for k, v in dict(cmd[2]).items() if k != fld.inverse}
                if vals:
                    line.write(vals)
            elif op == "delete":
                line.unlink()
            else:
                raise ValueError(f"{fld.string}: comando desconhecido {op!r}")

    def unlink(self) -> None:
        """Só linhas de grade são apagadas fisicamente; cadastros são arquivados."""
        if not self._embedded:
            raise ValueError(f"{self._name}: cadastros não são apagados; use arquivar")
        if not self._records:
            return
        from .caixa_registro_lab import validar_mutacao

        validar_mutacao(self, "unlink")
        if self._name == "rest.pagamento":
            from .rest_pagamento_lab import validar_mutacao as validar_pagamento

            validar_pagamento(self, "unlink")
        if self._name == "rest.comanda_item":
            from .operacoes import modo_lab
            from .rest_comanda_lab import validar_itens_mutacao

            if modo_lab(self.env.conn):
                with self.env.conn.transaction():
                    validar_itens_mutacao(self, {}, "unlink")
                    return self._unlink_embedded()

        if self._name == "svc.ordem_tecnico":
            from .tecnico_servico_lab import conferir_vinculo

            self.env.acesso.exigir(self._name, "unlink")
            conferir_vinculo(self, {})
        if self._name in ("svc.anexo", "svc.apontamento", "svc.ordem_check"):
            from .tecnico_servico_lab import linha_execucao_ativa, conferir_mutacao_execucao

            if linha_execucao_ativa(self):
                with self.env.conn.transaction():
                    conferir_mutacao_execucao(self, {}, "unlink")
                    return self._unlink_embedded()
        return self._unlink_embedded()

    def _unlink_embedded(self):
        # O restaurante cancela itens e comandas, nunca apaga o histórico.
        # O guarda fica também no executor privado para impedir exclusão
        # em cascata da comanda, inclusive por chamadas internas.
        if self._records and self._name in ("rest.comanda_item", "rest.comanda"):
            from .operacoes import modo_lab

            if modo_lab(self.env.conn):
                raise AccessError("Não é permitido apagar itens ou comandas. Use o cancelamento nativo.")
        rule_sql, rule_params = compile_domain(
            Filter.and_(self._regra_final("unlink"), Filter.in_("id", self.ids)), self._column_types())
        q = sql.SQL("DELETE FROM {} t WHERE ").format(sql.Identifier(self._table)) + sql.SQL(rule_sql)
        cur = self.env.conn.execute(q, rule_params)
        if cur.rowcount != len(self._records):
            raise AccessError(f"{self._name}: linhas inacessíveis para exclusão")

    def archive(self) -> "Model":
        """Arquivamento (*soft delete*): cadastros nunca são apagados fisicamente."""
        from .caixa_registro_lab import validar_mutacao

        if self._records:
            validar_mutacao(self, "archive")
            if self._name == "rest.pagamento":
                from .rest_pagamento_lab import validar_mutacao as validar_pagamento

                validar_pagamento(self, "archive")
        if self._name == "svc.papel":
            from .operacoes import modo_lab
            from .papel_servico_lab import validar_mutacao

            if modo_lab(self.env.conn) and self._records:
                with self.env.conn.transaction():
                    self.env.acesso.exigir(self._name, "unlink")
                    atual = validar_mutacao(self, {"ativo": False}, "unlink")
                    with self.env.acesso.arquivando():
                        for rec in atual:
                            rec.write({"ativo": False})
                    object.__setattr__(self, "_records", self.browse(self.ids)._records)
                    return self
        if "deleted_at" not in self._fields and isinstance(self._fields.get(self._active_field), F.Boolean):
            self.env.acesso.exigir(self._name, "unlink")
            with self.env.acesso.arquivando():
                for rec in self:  # empresas e usuários: "ativo" desligado, passando pelas regras do modelo
                    rec.write({self._active_field: False})
            object.__setattr__(self, "_records", self.browse(self.ids)._records)
            return self
        if "deleted_at" not in self._fields:
            raise ValueError(f"{self._name} não suporta arquivamento")
        return self._do_write({"deleted_at": clock.now()}, "arquivado")

    def _check_ranges(self, vals: dict) -> None:
        """Número que não cabe na coluna (ex.: margem 99999999 num numeric(9,4)) vira ValueError com o nome do
        campo, em vez de NumericValueOutOfRange do banco ("erro inesperado ao salvar")."""
        cols = None
        for k, v in vals.items():
            fld = self._fields.get(k)
            if fld is not None and v is not None and fld.column and not fld.company_dependent:
                if cols is None and isinstance(fld, (F.Numeric, F.Integer)):
                    cols = self._colunas_numericas()
                fld.check_range(v, (cols or {}).get(k))

    def _colunas_numericas(self) -> dict:
        """{coluna: (dígitos, casas) | bits} como o banco declara (a migração manda; o campo Python pode divergir,
        ex.: core.produto.preco_base é Numeric sem precisão no modelo e numeric(14,2) no banco)."""
        t = self._table
        if t not in _COLUNAS_NUMERICAS:
            with self.env.conn.cursor() as cur:
                cur.execute("SELECT column_name, data_type, numeric_precision, numeric_scale "
                            "FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = %s "
                            "AND data_type IN ('numeric', 'smallint', 'integer', 'bigint')", (t,))
                linhas = cur.fetchall()
            _COLUNAS_NUMERICAS[t] = {
                c: (_BITS_INTEIRO[tipo] if tipo in _BITS_INTEIRO else (int(p), int(s)))
                for c, tipo, p, s in linhas if tipo in _BITS_INTEIRO or p is not None}
        return _COLUNAS_NUMERICAS[t]

    def _do_write(self, vals: dict, action: str) -> "Model":
        if not self._records:
            return self
        from .operacoes import modo_lab

        # Também cobre archive e chamadas internas diretas: não tocar
        # ganchos, filhos ou relações antes da ACL nativa de mutação.
        if modo_lab(self.env.conn):
            perm = "unlink" if action == "arquivado" else "write"
            self.env.acesso.exigir(self._name, perm)
            if self._name == "rest.comanda_item":
                from .rest_comanda_lab import validar_itens_mutacao

                with self.env.conn.transaction():
                    validar_itens_mutacao(self, vals, perm, 1)
                    return self._do_write_impl(dict(vals), action)
            if self._name == "rest.comanda":
                from .rest_pagamento_lab import validar_grade_comanda
                from .rest_comanda_lab import validar_mutacao as validar_estado_comanda

                with self.env.conn.transaction():
                    validar_grade_comanda(self, vals)
                    validar_estado_comanda(self, vals, 1)
                    return self._do_write_impl(dict(vals), action)
            if self._name in ("svc.anexo", "svc.apontamento", "svc.ordem_check"):
                from .tecnico_servico_lab import linha_execucao_ativa, conferir_mutacao_execucao

                if linha_execucao_ativa(self):
                    with self.env.conn.transaction():
                        conferir_mutacao_execucao(self, vals, perm)
                        return self._do_write_impl(dict(vals), action)
            if self._name in ("svc.ordem", "svc.ordem_tecnico"):
                from .tecnico_servico_lab import conferir_vinculo

                conferir_vinculo(self, vals)
                if self._name == "svc.ordem_tecnico":
                    with self.env.conn.transaction():
                        self._travar_regra_mutacao_lab(perm)
                        return self._do_write_impl(dict(vals), action)
            if self._name == "svc.papel":
                from .papel_servico_lab import validar_mutacao

                with self.env.conn.transaction():
                    atual = validar_mutacao(self, vals, perm)
                    atual._do_write_impl(dict(vals), action)
                    object.__setattr__(self, "_records", atual._records)
                    return self
            if self._name == "core.parceiro":
                from .credito_cliente_lab import ativo, validar_mutacao

                if ativo(self):
                    with self.env.conn.transaction():
                        validar_mutacao(self, vals, perm, action)
                        return self._do_write_impl(dict(vals), action)
            if self._name == "venda.pedido":
                from .desconto_pedido_lab import ativo, validar_mutacao

                if ativo(self):
                    with self.env.conn.transaction():
                        validar_mutacao(self, vals, perm, action)
                        return self._do_write_impl(dict(vals), action)
            if self._name == "venda.item":
                from .desconto_item_lab import ativo, validar_mutacao

                if ativo(self):
                    with self.env.conn.transaction():
                        validar_mutacao(self, vals, perm, action)
                        return self._do_write_impl(dict(vals), action)
            if self._name in ("svc.ordem", "svc.item"):
                from .desconto_servico_lab import ativo, validar_mutacao

                if ativo(self):
                    with self.env.conn.transaction():
                        if self._name == "svc.ordem" and self.env.user_id is not None:
                            self._travar_regra_mutacao_lab(perm)
                        atual = validar_mutacao(self, vals, perm, action)
                        atual._do_write_impl(dict(vals), action)
                        object.__setattr__(self, "_records", atual._records)
                        return self
            if self._name in _CONFIG_CONTABIL_LAB:
                with self.env.conn.transaction():
                    self._travar_regra_mutacao_lab(perm)
                    if self._name == "fin.regra_contabil":
                        from .regra_contabil_lab import validar_mutacao

                        validar_mutacao(self, vals, perm)
                    elif self._name == "fin.diario":
                        from .diario_lab import validar_mutacao

                        validar_mutacao(self, vals, perm, action)
                    elif self._name == "fin.conta":
                        from .conta_nota_lab import validar_saida

                        validar_saida(self, vals, perm, action)
                    return self._do_write_impl(dict(vals), action)
        return self._do_write_impl(vals, action)

    def _travar_regra_mutacao_lab(self, perm):
        """Recorte contábil: trave apenas os IDs autorizados pela regra nativa e RLS.

        O chamador mantém a transação até concluir os efeitos e UPDATE final.
        Não substitui a checagem final nem autoriza registros compartilhados
        além das regras existentes.
        """
        ids = self.ids
        where, params = compile_domain(
            Filter.and_(self._regra_final(perm), Filter.in_("id", ids)), self._column_types())
        q = sql.SQL("SELECT t.id FROM {} t WHERE ").format(sql.Identifier(self._table)) + sql.SQL(where)
        q += sql.SQL(" ORDER BY t.id FOR UPDATE OF t")
        with self.env.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(q, params)
            autorizados = {row["id"] for row in cur.fetchall()}
        if autorizados != set(ids):
            verbo = "arquivamento" if perm == "unlink" else "alteração"
            raise AccessError(f"{self._name}: registros inacessíveis para {verbo}")

    def _do_write_impl(self, vals: dict, action: str) -> "Model":
        if self._name == "svc.evento":
            from .tecnico_servico_lab import conferir_evento

            conferir_evento(self)
        if self._name == "rest.comanda_item":
            from .rest_comanda_lab import validar_itens_mutacao

            validar_itens_mutacao(self, vals, "unlink" if action == "arquivado" else "write", 2)
        if self._name == "rest.comanda":
            from .rest_pagamento_lab import validar_grade_comanda
            from .rest_comanda_lab import validar_mutacao as validar_estado_comanda

            validar_grade_comanda(self, vals)
            validar_estado_comanda(self, vals, 2)
        if "company_id" in vals:
            for rec in self:
                rec._check_company({**rec._records[0], "company_id": vals["company_id"]})
        if action == "alterado":
            with self.env.acesso.sistema():          # efeitos automáticos rodam como o sistema
                for hook in pre_write_hooks:
                    hook(self, vals)
        if self._name == "fin.diario":
            from .operacoes import modo_lab

            if modo_lab(self.env.conn):
                from .diario_lab import validar_mutacao

                validar_mutacao(self, vals, "unlink" if action == "arquivado" else "write", action)
        elif self._name == "fin.conta":
            from .operacoes import modo_lab

            if modo_lab(self.env.conn):
                from .conta_nota_lab import validar_saida

                validar_saida(self, vals, "unlink" if action == "arquivado" else "write", action)
        elif self._name == "svc.papel":
            from .papel_servico_lab import validar_mutacao

            validar_mutacao(self, vals, "unlink" if action == "arquivado" else "write")
        elif self._name == "core.parceiro":
            from .credito_cliente_lab import validar_mutacao

            validar_mutacao(self, vals, "unlink" if action == "arquivado" else "write", action)
        elif self._name == "venda.pedido":
            from .desconto_pedido_lab import validar_mutacao

            validar_mutacao(self, vals, "unlink" if action == "arquivado" else "write", action)
        elif self._name == "venda.item":
            from .desconto_item_lab import validar_mutacao

            validar_mutacao(self, vals, "unlink" if action == "arquivado" else "write", action)
        elif self._name in ("svc.ordem", "svc.item"):
            from .desconto_servico_lab import ativo, conferir_subtotal, validar_mutacao

            atual = validar_mutacao(self, vals, "unlink" if action == "arquivado" else "write", action)
            if self._name == "svc.item" and ativo(self):
                for item in atual:
                    conferir_subtotal(vals, item)
        if self._name in ("svc.ordem", "svc.ordem_tecnico"):
            from .tecnico_servico_lab import conferir_vinculo

            conferir_vinculo(self, vals)
        if self._name in ("svc.anexo", "svc.apontamento", "svc.ordem_check"):
            from .tecnico_servico_lab import conferir_mutacao_execucao

            conferir_mutacao_execucao(self, vals, "unlink" if action == "arquivado" else "write")
        if self._name == "rest.comanda_item":
            from .rest_comanda_lab import validar_itens_mutacao

            validar_itens_mutacao(self, vals, "unlink" if action == "arquivado" else "write", 3)
        if self._name == "rest.comanda":
            from .rest_pagamento_lab import validar_grade_comanda
            from .rest_comanda_lab import validar_mutacao as validar_estado_comanda

            validar_grade_comanda(self, vals)
            validar_estado_comanda(self, vals, 3)
        m2m = {k: vals.pop(k) for k in list(vals) if isinstance(self._fields.get(k), F.Many2many)}
        o2m = {k: vals.pop(k) for k in list(vals) if isinstance(self._fields.get(k), F.One2many)}
        for k, cmds in o2m.items():
            for rec in self:
                self._apply_o2m(self._fields[k], rec.id, cmds)
        if self._name == "svc.ordem" and o2m:
            from .desconto_servico_lab import validar_mutacao

            # Os comandos de grade rodam antes do UPDATE do cabeçalho.
            # Confirme os tetos novamente com as linhas efetivamente gravadas.
            validar_mutacao(self, vals, "unlink" if action == "arquivado" else "write", action)
        self._check_ranges(vals)
        sets, params = [], []
        for k, v in vals.items():
            fld = self._fields.get(k)
            if fld is not None and fld.company_dependent:
                if self.env.company_id is None:
                    raise AccessError(f"{fld.string}: escolha uma empresa ativa para gravar este valor")
                from psycopg.types.json import Jsonb

                sets.append(sql.SQL("{0} = coalesce({0}, '{{}}'::jsonb) || jsonb_build_object(%s::text, %s::jsonb)")
                            .format(sql.Identifier(k)))
                params += [str(self.env.company_id), Jsonb(self._json_value(v))]
            else:
                if isinstance(fld, F.Json) and v is not None:
                    from psycopg.types.json import Jsonb

                    v = Jsonb(v)
                sets.append(sql.SQL("{} = %s").format(sql.Identifier(k)))
                params.append(v)
        if self._sync_columns:
            sets += [
                sql.SQL("version = version + 1"),
                sql.SQL("hlc = %s"),
                sql.SQL("local_updated_at = %s"),
                sql.SQL("sync_status = 'pending'"),
            ]
            params += [clock.hlc(self.env.node_tag), clock.now()]
        if not sets:
            sets = [sql.SQL("id = id")]
        rule_sql, rule_params = compile_domain(
            Filter.and_(self._regra_final("unlink" if action == "arquivado" else "write"), Filter.in_("id", self.ids)),
            self._column_types()
        )
        q = sql.SQL("UPDATE {} t SET {} WHERE ").format(
            sql.Identifier(self._table), sql.SQL(", ").join(sets)
        ) + sql.SQL(rule_sql) + sql.SQL(" RETURNING *")
        with self.env.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(q, params + rule_params)
            updated = cur.fetchall()
        if len(updated) != len(self._records):
            raise AccessError(f"{self._name}: registros inacessíveis para alteração")
        for k, v in m2m.items():
            for r in updated:
                self._set_m2m(self._fields[k], r["id"], v)
        rs = self._wrap(updated)
        touched = set(vals) | set(m2m) | set(o2m)
        todo = [f for f in self._f_stored_computed
                if not f.depends or any(d.partition(".")[0] in touched for d in f.depends)]
        if todo and touched:
            rs._store_computed(todo, rs._records)
            rs._compute_display_name()
        object.__setattr__(rs, "_touched", touched)
        with self.env.acesso.sistema():          # efeitos automáticos rodam como o sistema
            for hook in post_write_hooks:
                hook(rs, action)
        object.__setattr__(self, "_records", rs._records)
        rs._recompute_dependents([r.get('id') for r in rs._records if r.get('id')])
        return self

    # -- payload de sincronização ------------------------------------------------
    def _sync_payload(self) -> dict:
        self.ensure_one()
        r = self._records[0]
        raw = r.get("__raw__", {})
        out = {}
        for k, f in self._fields.items():
            if isinstance(f, F.One2many):
                child = registry.get(f.comodel)
                if child is not None and child._embedded and r.get("id"):
                    lines = self.env[f.comodel].search(Filter.eq(f.inverse, r["id"]), order="id")
                    out[k] = [{kk: vv for kk, vv in ln._sync_payload().items() if kk != f.inverse} for ln in lines]
                continue
            if k in self._sync_segredos:
                continue  # segredo não viaja no evento
            if k not in r or (f.compute is not None and not f.store) or isinstance(f, F.Binary):
                continue  # arquivo/foto não viaja no evento: sem chave, o outro lado não apaga o que tem
            v = raw.get(k, r.get(k))
            out[k] = None if isinstance(v, (bytes, memoryview)) else v
        return out
