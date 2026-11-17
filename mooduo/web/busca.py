"""Busca das listas do Técnico/Studio, no padrão do Odoo: texto livre, filtros e "agrupar por".

* ``textos(linha)`` devolve o texto em que a busca livre procura;
* ``filtros``: ``(chave, grupo, rótulo, predicado)``. Filtros do mesmo grupo se somam (OU); grupos diferentes
  se combinam (E), como no Odoo;
* ``grupos``: ``(chave, rótulo, função)``; a função devolve o valor de agrupamento da linha.

Estado na URL: ``q`` (texto), ``f`` (filtros, repetido) e ``g`` (agrupar por), o mesmo das listas de cadastro.
"""

from __future__ import annotations

from typing import Callable, Iterable

from fastapi import Request

from .app import url_with


class Busca:
    def __init__(self, request: Request, rows: Iterable, *, textos: Callable, filtros: Iterable[tuple] = (),
                 grupos: Iterable[tuple] = ()):
        qp = request.query_params
        self.q = (qp.get("q") or "").strip()
        self.filtros, self.grupos = list(filtros), list(grupos)
        known = {f[0] for f in self.filtros}
        self.f = [x for x in qp.getlist("f") if x in known]
        self.g = qp.get("g") or ""
        if self.g not in {g[0] for g in self.grupos}:
            self.g = ""

        rows = list(rows)
        if self.q:
            words = self.q.lower().split()
            rows = [r for r in rows if all(w in textos(r).lower() for w in words)]
        por_grupo: dict[str, list[Callable]] = {}
        for key, grupo, _rotulo, pred in self.filtros:
            if key in self.f:
                por_grupo.setdefault(grupo, []).append(pred)
        for preds in por_grupo.values():
            rows = [r for r in rows if any(p(r) for p in preds)]
        self.rows = rows

        self.groups: list[tuple[str, list]] | None = None
        if self.g:
            fn = next(g[2] for g in self.grupos if g[0] == self.g)
            ordem: dict[str, list] = {}
            for r in rows:
                ordem.setdefault(str(fn(r) or "Sem valor"), []).append(r)
            self.groups = sorted(ordem.items(), key=lambda kv: kv[0].lower())

        self.facets = []
        if self.q:
            self.facets.append({"label": self.q, "kind": "text", "remove": url_with(request, q=None)})
        for key, _grupo, rotulo, _pred in self.filtros:
            if key in self.f:
                self.facets.append({"label": rotulo, "kind": "filter",
                                    "remove": url_with(request, f=[x for x in self.f if x != key])})
        if self.g:
            rot = next(g[1] for g in self.grupos if g[0] == self.g)
            self.facets.append({"label": rot, "kind": "group", "remove": url_with(request, g=None)})
        self.filter_options = [(k, grupo, rotulo) for k, grupo, rotulo, _p in self.filtros]
        self.group_options = [(k, rotulo) for k, rotulo, _fn in self.grupos]
        self.hidden = {"f": self.f, "g": self.g}

    @property
    def total(self) -> int:
        return len(self.rows)
