"""Busca das listas do Técnico/Studio, no padrão do Odoo: texto livre, filtros e "agrupar por".

* ``textos(linha)`` devolve o texto em que a busca livre procura;
* ``filtros``: ``(chave, grupo, rótulo, predicado)``. Filtros do mesmo grupo se somam (OU); grupos diferentes
  se combinam (E), como no Odoo;
* ``grupos``: ``(chave, rótulo, função)``; a função devolve o valor de agrupamento da linha.

Estado na URL: ``q`` (texto), ``f`` (filtros, repetido) e ``g`` (agrupar por), o mesmo das listas de cadastro.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Callable, Iterable

from fastapi import Request

from .app import url_with
from . import busca_avancada as BA


class Busca:
    def __init__(self, request: Request, rows: Iterable, *, textos: Callable, filtros: Iterable[tuple] = (),
                 grupos: Iterable[tuple] = (), padroes: Iterable[str] = (), extrator: Callable | None = None,
                 livre: bool = False, reservados: Iterable[str] = ()):
        """``livre``: a tela já trata ``q``/``f``/``g`` por conta própria; aqui só entram o filtro (``c``) e o grupo
        personalizados (``g`` fora de ``reservados``). ``extrator(linha)`` devolve os campos da linha como dicionário."""
        self._ext = extrator
        qp = request.query_params
        self.q = (qp.get("q") or "").strip()
        self.filtros, self.grupos = list(filtros), list(grupos)
        rows = list(rows)
        self.campos = _campos(rows, extrator)                       # campos oferecidos ao filtro e ao grupo personalizados
        known = {f[0] for f in self.filtros}
        self.f = [x for x in qp.getlist("f") if x in known]
        self.pd = qp.get("pd") == "1"
        if not any(k in qp for k in ("f", "q", "c", "g", "pd")) and padroes:    # filtro padrão: ligado ao abrir a tela
            self.f = [x for x in padroes if x in known]
            self.pd = True
        self.g = qp.get("g") or ""
        if livre and self.g in set(reservados):
            self.g = ""
        self.g_custom = self.g in self.campos and self.g not in {g[0] for g in self.grupos}
        if self.g not in {g[0] for g in self.grupos} and not self.g_custom:
            self.g = ""
        self.conds = _parse_c(qp.getlist("c"), self.campos)
        for c in self.conds:
            rows = [r for r in rows if _confere(r, c, extrator)]
        if self.q and not livre:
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
            fn = (lambda r, k=self.g: _valor(r, k, extrator)) if self.g_custom else next(g[2] for g in self.grupos if g[0] == self.g)
            ordem: dict[str, list] = {}
            for r in rows:
                ordem.setdefault(str(fn(r) or "Sem valor"), []).append(r)
            self.groups = sorted(ordem.items(), key=lambda kv: kv[0].lower())

        self.facets = []
        if self.q and not livre:
            self.facets.append({"label": self.q, "kind": "text", "remove": url_with(request, q=None)})
        for key, _grupo, rotulo, _pred in self.filtros:
            if key in self.f:
                resto = {"f": [x for x in self.f if x != key]}
                if self.pd:
                    resto["pd"] = "1"                      # tirou o filtro padrão: não volta sozinho
                self.facets.append({"label": rotulo, "kind": "filter", "remove": url_with(request, **resto)})
        for c in self.conds:
            self.facets.append({"label": BA.rotulo_condicao(c), "kind": "filter",
                                "remove": url_with(request, c=[x for x in qp.getlist("c") if x != c["bruto"]])})
        if self.g:
            rot = self.campos[self.g]["l"] if self.g_custom else next(g[1] for g in self.grupos if g[0] == self.g)
            self.facets.append({"label": rot, "kind": "group", "remove": url_with(request, g=None)})
        self.filter_options = [(k, grupo, rotulo) for k, grupo, rotulo, _p in self.filtros]
        self.group_options = [(k, rotulo) for k, rotulo, _fn in self.grupos]
        self.hidden = {"f": self.f, "g": self.g, "c": [c["bruto"] for c in self.conds]}
        if self.pd:
            self.hidden["pd"] = "1"
        self.livre = livre
        self.hidden_c = self.hidden["c"]
        # alimentam "Adicionar filtro personalizado" e "Adicionar grupo personalizado" da busca
        self.filtro_dados = json.dumps({"campos": sorted(self.campos.values(), key=lambda c: c["l"].lower()),
                                        "ops": {k: [list(o) for o in v] for k, v in BA.OPERADORES.items()}},
                                       ensure_ascii=False) if self.campos else ""
        self.grupo_campos = [{"n": n, "l": c["l"]} for n, c in sorted(self.campos.items(), key=lambda kv: kv[1]["l"].lower())
                             if n not in {g[0] for g in self.grupos}]

    @property
    def total(self) -> int:
        return len(self.rows)


def _campos(rows: list, extrator=None) -> dict[str, dict]:
    """Campos de valor simples das linhas (dicionários): chave -> {n, l, t}."""
    out: dict[str, dict] = {}
    for r in rows[:50]:
        for k, v in _item(r, extrator).items():
            if k in out or k.startswith("_") or isinstance(v, (dict, list, tuple, set, bytes)):
                continue
            tipo = "booleano" if isinstance(v, bool) else "numero" if isinstance(v, (int, float)) else "texto" if isinstance(v, str) else None
            if tipo:
                out[k] = {"n": k, "l": k.replace("_", " ").capitalize(), "t": tipo}
    return out


def _item(r, extrator=None) -> dict:
    """A linha como dicionário: aceita dicionários, dataclasses e objetos simples."""
    if extrator is not None:
        return extrator(r)
    if isinstance(r, dict):
        return r
    if dataclasses.is_dataclass(r) and not isinstance(r, type):
        return {f.name: getattr(r, f.name, None) for f in dataclasses.fields(r)}
    return dict(vars(r)) if hasattr(r, "__dict__") else {}


def _valor(r, k, extrator=None):
    v = _item(r, extrator).get(k)
    return "Sim" if v is True else "Não" if v is False else v


def _parse_c(valores: list[str], campos: dict) -> list[dict]:
    out = []
    for bruto in valores:
        partes = (bruto or "").split("|", 2)
        if len(partes) < 2 or partes[0] not in campos:
            continue
        item = campos[partes[0]]
        op, texto = partes[1], partes[2] if len(partes) > 2 else ""
        if op not in {o for o, _l in BA.OPERADORES[item["t"]]}:
            continue
        cond = {"campo": item["n"], "op": op, "tipo": item["t"], "bruto": bruto, "rotulo": item["l"], "texto": texto, "item": item}
        if op not in BA.SEM_VALOR:
            try:
                cond["valor"] = float(texto.replace(",", ".")) if item["t"] == "numero" else texto
            except ValueError:
                continue
        out.append(cond)
    return out


def _confere(r, c: dict, extrator=None) -> bool:
    v, op = _item(r, extrator).get(c["campo"]), c["op"]
    vazio = v is None or v == ""
    if op == "definido":
        return not vazio
    if op == "nao_definido":
        return vazio
    if op == "verdadeiro":
        return v is True
    if op == "falso":
        return v is not True
    if vazio:
        return False
    alvo = c["valor"]
    if c["tipo"] == "texto":
        a, b = str(v).lower(), str(alvo).lower()
        return {"contem": b in a, "nao_contem": b not in a, "igual": a == b, "diferente": a != b}.get(op, True)
    return {"igual": v == alvo, "diferente": v != alvo, "maior": v > alvo, "menor": v < alvo,
            "maior_igual": v >= alvo, "menor_igual": v <= alvo}.get(op, True)
