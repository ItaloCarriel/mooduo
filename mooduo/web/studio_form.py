"""Formulário único do Studio (padrão Odoo): título, grupos em duas colunas e abas, descritos por uma especificação.

Tipos de campo: ``text``, ``number``, ``datetime``, ``select``, ``checkbox``, ``textarea``, ``code``, ``note``,
``checklist`` (marcar e ordenar, como as ações de uma regra) e ``domain`` (filtro em linhas campo/operador/valor).
Qualquer campo ou aba pode depender de outro com ``show_if=("campo", ["valor", ...])``; ``reload=True`` num
``select`` recarrega o formulário (ex.: trocar o modelo muda a lista de campos do filtro).
"""

from __future__ import annotations

from typing import Any, Iterator

from fastapi import Request

from .app import render

MAX_DOMAIN_ROWS = 8


class Ficha:
    def __init__(self, key: str, title: str, crumbs: list, action: str, spec: dict, *, buttons: list | None = None,
                 statusbar: list | None = None, alerts: list | None = None, new: bool = True):
        self.key, self.title, self.crumbs, self.action, self.spec = key, title, crumbs, action, spec
        self.buttons = buttons or []       # [(rótulo, url, confirmar_texto|None, perigo)]
        self.statusbar = statusbar or []   # [(rótulo, url)] botões ao lado da barra de estado
        self.alerts = alerts or []         # [(tipo, texto)]
        self.new = new

    # -- campos
    def fields(self) -> Iterator[dict]:
        t = self.spec["title"]
        yield {"name": t["name"], "label": t["label"], "type": "text", "required": True}
        for g in self.spec.get("groups", []):
            yield from g["fields"]
        for p in self.spec.get("pages", []):
            yield from p["fields"]

    def read(self, form, base: dict | None = None) -> dict:
        values = dict(base or {})
        for f in self.fields():
            n, t = f["name"], f["type"]
            if t == "note":
                continue
            if t == "checkbox":
                if f"__has_{n}" in form:
                    values[n] = bool(form.get(n))
            elif t == "checklist":
                if f"__has_{n}" in form:
                    picked = []
                    for key, _label in f["options"]:
                        if form.get(f"{n}__{key}"):
                            raw = (form.get(f"{n}__ord__{key}") or "").strip()
                            picked.append((int(raw) if raw.isdigit() else 999, len(picked), str(key)))
                    values[n] = [k for _o, _i, k in sorted(picked)]
            elif t == "domain":
                if f"__has_{n}" in form:
                    rows = []
                    for i in range(MAX_DOMAIN_ROWS):
                        campo = (form.get(f"{n}__{i}__campo") or "").strip()
                        if campo:
                            rows.append({"campo": campo, "op": (form.get(f"{n}__{i}__op") or "").strip(),
                                         "valor": form.get(f"{n}__{i}__valor") or ""})
                    values[n] = rows
            elif n in form:
                values[n] = form.get(n)
        return values

    def missing(self, values: dict) -> str | None:
        for f in self.fields():
            if f.get("required") and self.visible(f, values) and not str(values.get(f["name"]) or "").strip():
                return f"Preencha: {f['label']}."
        return None

    @staticmethod
    def visible(item: dict, values: dict) -> bool:
        cond = item.get("show_if")
        if not cond:
            return True
        name, allowed = cond
        v = values.get(name)
        return ("1" if v is True else "0" if v is False else str(v or "")) in allowed

    def page(self, request: Request, ctx: dict, values: dict, error: str | None = None, extra: dict | None = None):
        return render(request, "studio_form.html", ctx, F=self, values=values, error=error, extra=extra or {})


def domain_rows(domain: list) -> list[dict]:
    """Filtro guardado ([[campo, op, valor], ...]) → linhas do formulário."""
    import json

    rows = []
    for item in domain or []:
        if not (isinstance(item, list) and len(item) == 3):
            continue
        campo, op, valor = item
        rows.append({"campo": campo, "op": op, "valor": "" if valor is None else valor if isinstance(valor, str)
                     else json.dumps(valor, ensure_ascii=False)})
    return rows


def domain_tuples(rows: list[dict]) -> list[tuple]:
    return [(r["campo"], r["op"], r["valor"]) for r in rows or []]
