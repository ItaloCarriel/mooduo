"""Renderizador genérico das visões (form, list, kanban, search) e leitura do POST.

A arquitetura vem de ``mooduo.views.resolve`` (base + herança). Os templates
``_arch.html`` percorrem os elementos; aqui ficam os ajudantes que eles chamam:
metadados dos campos, valores formatados, opções de many2one e as expressões
``invisible``/``readonly``/``required`` (avaliadas no avaliador seguro).
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from typing import Any

from ..orm import Filter, fields as F
from ..orm.safe_api import parse_domain
from ..orm.safe_eval import _PLAIN, SandboxError, safe_eval

SYNC_FIELDS = {"sync_status", "version", "local_updated_at", "cloud_synced_at", "hlc", "local_created_at"}


def brl(v) -> str:
    try:
        d = Decimal(str(v or 0)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return str(v)
    s = f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def parse_money(s) -> Decimal | None:
    s = (s or "").strip().replace("R$", "").replace(" ", "")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError("Valor inválido: use números, como 12,50.") from None
    if d < 0:
        raise ValueError("O valor não pode ser negativo.")
    return d.quantize(Decimal("0.01"))


def _plain_names(values: dict) -> dict:
    out = {}
    for k, v in values.items():
        if isinstance(k, str) and not k.startswith("_") and isinstance(v, _PLAIN):
            out[k] = v
    out.setdefault("id", values.get("id"))
    return out


def eval_attr(el: ET.Element, attr: str, values: dict) -> bool:
    v = el.get(attr)
    if v is None or v in ("0", "False", ""):
        return False
    if v in ("1", "True"):
        return True
    try:
        return bool(safe_eval(v, _plain_names(values), max_steps=2000))
    except SandboxError:
        return False


class FieldMeta(dict):
    __getattr__ = dict.get


def field_meta(cls, name: str) -> FieldMeta:
    f = cls._fields.get(name)
    if f is None:
        return FieldMeta(name=name, string=name, ttype="char", missing=True)
    return FieldMeta(name=name, string=f.string, ttype=f.ttype, readonly=f.readonly, required=f.required,
                     help=f.help, selection=getattr(f, "selection", None), comodel=getattr(f, "comodel", None),
                     company_dependent=f.company_dependent, computed=f.compute is not None, column=f.column)


class ViewHelper:
    """Base comum de form/list/kanban."""

    def __init__(self, env, cls, *, names: dict, active_company: str):
        self.env, self.cls, self.names, self.active_company = env, cls, names, active_company
        self._opts: dict[str, list] = {}
        self._labels: dict[tuple, str] = {}

    def f(self, name: str) -> FieldMeta:
        return field_meta(self.cls, name)

    def company_label(self, row: dict | None) -> str:
        if not row or not row.get("id"):
            return self.active_company
        if row.get("shared") or ("shared" in self.cls._fields and row.get("company_id") is None):
            return "Todas as empresas"
        return self.names.get(row.get("company_id"), "Compartilhado com você")

    def options(self, name: str) -> list[tuple]:
        if name not in self._opts:
            f = self.cls._fields[name]
            recs = self.env[f.comodel].search(limit=300)
            self._opts[name] = [(r.id, r.display_name) for r in recs]
        return self._opts[name]

    def ref_label(self, comodel: str, rid) -> str:
        if not rid:
            return ""
        key = (comodel, rid)
        if key not in self._labels:
            rec = self.env[comodel].browse([rid])
            self._labels[key] = rec.display_name if rec else "(sem acesso)"
        return self._labels[key]

    def display(self, row: dict, name: str, widget: str | None = None) -> str:
        """Texto para leitura (lista, kanban, campo somente leitura)."""
        f = self.cls._fields.get(name)
        v = (row or {}).get(name)
        if f is None:
            return ""
        if widget == "company_label" or widget == "company_tag":
            return self.company_label(row)
        if widget == "document" and v:
            from ..addons.mooduo_core.models import format_doc

            return format_doc(v)
        if v is None or v == "" or v == []:
            return ""
        if isinstance(f, F.Boolean):
            return "Sim" if v else "Não"
        if isinstance(f, F.Monetary) or (isinstance(f, F.Numeric) and name.startswith("preco")):
            return brl(v)
        if isinstance(f, F.Float):
            return f"{v:.2f}".replace(".", ",")
        if isinstance(f, F.Selection):
            return dict(f.selection).get(v, v)
        if isinstance(f, F.Many2one):
            return self.ref_label(f.comodel, v)
        if isinstance(f, (F.One2many, F.Many2many)):
            return ", ".join(self.ref_label(f.comodel, x) for x in v[:20])
        if isinstance(f, F.Datetime) and isinstance(v, dt.datetime):
            from .app import fmt_dt

            return fmt_dt(v)
        if isinstance(f, F.Date) and isinstance(v, dt.date):
            return v.strftime("%d/%m/%Y")
        if isinstance(f, F.Binary):
            return f"arquivo ({len(bytes(v)) // 1024 + 1} KB)"
        return str(v)


class FormHelper(ViewHelper):
    def __init__(self, env, cls, root: ET.Element, *, row: dict | None, submitted: dict | None, names: dict,
                 active_company: str, tab: str | None = None, error: str | None = None):
        super().__init__(env, cls, names=names, active_company=active_company)
        self.root, self.row, self.submitted = root, row or {}, submitted
        self.is_new = not self.row.get("id")
        self.tab, self.error = tab, error
        self.values = dict(self.row)
        self.multipart = any(isinstance(cls._fields.get(el.get("name")), F.Binary) for el in root.iter("field"))

    # expressões
    def hidden(self, el) -> bool:
        return eval_attr(el, "invisible", self.values)

    def readonly(self, el) -> bool:
        if el.get("widget") == "share_toggle":
            return eval_attr(el, "readonly", self.values)
        f = self.cls._fields.get(el.get("name"))
        if f is None or f.readonly or el.get("widget") in ("company_label", "cloud_state"):
            return True
        if isinstance(f, F.One2many) or el.get("name") in SYNC_FIELDS:
            return True
        return eval_attr(el, "readonly", self.values)

    def required(self, el) -> bool:
        f = self.cls._fields.get(el.get("name"))
        return bool(f and f.required and not f.readonly) or eval_attr(el, "required", self.values)

    def subgroups(self, el) -> bool:
        return any(c.tag == "group" for c in el)

    def pages(self, nb) -> list:
        return [p for p in nb if p.tag == "page" and not self.hidden(p)]

    def active_page(self, nb) -> str:
        pages = self.pages(nb)
        keys = [p.get("name") or f"p{i}" for i, p in enumerate(pages)]
        return self.tab if self.tab in keys else (keys[0] if keys else "")

    def page_key(self, nb, page) -> str:
        pages = self.pages(nb)
        return page.get("name") or f"p{pages.index(page)}"

    def raw(self, name: str):
        return self.values.get(name)

    def input(self, name: str) -> str:
        """Valor para o atributo value do campo editável."""
        if self.submitted is not None and name in self.submitted:
            v = self.submitted[name]
            return v if isinstance(v, str) else ""
        f = self.cls._fields.get(name)
        v = self.values.get(name)
        if v is None:
            return ""
        if isinstance(f, F.Monetary) or (isinstance(f, F.Numeric) and name.startswith("preco")):
            return brl(v)[3:]
        if isinstance(f, F.Datetime) and isinstance(v, dt.datetime):
            return v.strftime("%Y-%m-%dT%H:%M")
        if isinstance(f, F.Date) and isinstance(v, dt.date):
            return v.isoformat()
        if isinstance(f, F.Float):
            return f"{v:g}".replace(".", ",")
        return str(v)

    def checked(self, name: str) -> bool:
        if self.submitted is not None:
            return bool(self.submitted.get(name))
        return bool(self.values.get(name))

    def selected(self, name: str, value) -> bool:
        if self.submitted is not None and name in self.submitted:
            s = self.submitted[name]
            return str(value) in (s if isinstance(s, list) else [s])
        v = self.values.get(name)
        if isinstance(v, list):
            return value in v
        return v is not None and str(v) == str(value)

    # POST
    def editable_fields(self) -> list[ET.Element]:
        out, seen = [], set()

        def walk(el, hidden=False):
            for c in el:
                h = hidden or self.hidden(c)
                if c.tag == "field" and not h and not self.readonly(c) and c.get("name") not in seen:
                    seen.add(c.get("name"))
                    out.append(c)
                walk(c, h)
        walk(self.root)
        return out

    def parse(self, form, files: dict | None = None) -> dict:
        vals: dict[str, Any] = {}
        for el in self.editable_fields():
            name = el.get("name")
            f = self.cls._fields[name]
            widget = el.get("widget")
            if widget == "share_toggle":
                vals["shared"] = bool(form.get("shared"))
                continue
            if isinstance(f, F.Boolean):
                vals[name] = bool(form.get(name))
            elif isinstance(f, F.Many2many):
                vals[name] = [uuid.UUID(x) for x in form.getlist(name) if x]
            elif isinstance(f, F.Binary):
                up = (files or {}).get(name)
                if up:
                    vals[name] = up
            else:
                raw = form.get(name)
                raw = raw.strip() if isinstance(raw, str) else raw
                if raw in (None, ""):
                    vals[name] = None
                elif isinstance(f, F.Monetary) or (isinstance(f, F.Numeric) and name.startswith("preco")):
                    vals[name] = parse_money(raw)
                elif isinstance(f, F.Many2one):
                    try:
                        vals[name] = uuid.UUID(raw)
                    except ValueError:
                        raise ValueError(f"{f.string}: escolha uma opção da lista.") from None
                elif isinstance(f, (F.Integer, F.Float, F.Numeric, F.Date, F.Datetime, F.Selection)):
                    vals[name] = f.convert(raw.replace(",", ".") if isinstance(f, (F.Float, F.Numeric)) else raw)
                else:
                    vals[name] = raw
        return vals


class ListHelper(ViewHelper):
    def columns(self, root: ET.Element) -> list[ET.Element]:
        return [c for c in root if c.tag == "field" and c.get("invisible") not in ("1", "True")]

    def label(self, el) -> str:
        return el.get("string") or self.f(el.get("name")).string

    def is_num(self, el) -> bool:
        f = self.cls._fields.get(el.get("name"))
        return isinstance(f, (F.Integer, F.Float, F.Numeric)) or el.get("widget") == "price_uom"

    def card(self, root: ET.Element) -> list[ET.Element]:
        t = root.find("./templates/t")
        base = t if t is not None else root
        return [c for c in base]

    def has_avatar(self, root) -> bool:
        return any(c.get("widget") == "avatar" for c in self.card(root))


# --------------------------------------------------------------------------- busca
class SearchSpec:
    """Filtros e agrupamentos declarados na visão <search>."""

    def __init__(self, root: ET.Element, cls):
        self.cls = cls
        self.placeholder = root.get("string") or "Buscar…"
        self.text_fields: list[tuple[str, bool]] = []
        self.filters: dict[str, tuple[str, str, Any]] = {}
        self.groups: dict[str, str] = {}
        gi = 0
        for el in root:
            if el.tag == "field" and el.get("name") in cls._fields and cls._fields[el.get("name")].column:
                self.text_fields.append((el.get("name"), el.get("digits") == "1"))
            elif el.tag == "separator":
                gi += 1
            elif el.tag == "filter" and el.get("name"):
                if el.get("group_by"):
                    self.groups[el.get("group_by")] = el.get("string") or el.get("name")
                else:
                    self.filters[el.get("name")] = (f"g{gi}", el.get("string") or el.get("name"),
                                                    json.loads(el.get("domain") or "[]"))
            elif el.tag == "group":
                for g in el:
                    if g.tag == "filter" and g.get("group_by"):
                        self.groups[g.get("group_by")] = g.get("string") or g.get("group_by")

    def text_domain(self, q: str):
        if not q or not self.text_fields:
            return None
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = [Filter.ilike(n, (digits or q) if dig else q) for n, dig in self.text_fields]
        return Filter.or_(*conds) if len(conds) > 1 else conds[0]

    def filter_domain(self, env, selected: list[str]):
        groups: dict[str, list] = {}
        for key in selected:
            if key in self.filters:
                g, _label, dom = self.filters[key]
                groups.setdefault(g, []).append(parse_domain(dom, env, self.cls))
        nodes = [Filter.or_(*items) if len(items) > 1 else items[0] for items in groups.values()]
        return Filter.and_(*nodes) if nodes else Filter.TRUE
