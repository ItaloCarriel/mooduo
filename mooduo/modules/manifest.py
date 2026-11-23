"""Manifestos de módulo (``mooduo_module.yaml``) e resolução de dependências.

Recria o padrão de ``__manifest__.py`` + ``module_graph.py`` do Odoo 19:

* todo módulo depende implicitamente de ``mooduo_core`` (como ``base`` no Odoo);
* ordem topológica **determinística** (desempate por nome);
* ciclos e dependências ausentes são erros de validação;
* ``auto_install`` booleano ou lista de gatilhos (módulos-ponte);
* desinstalar propaga para os dependentes (``downstream``).
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import yaml

CORE = "mooduo_core"
MANIFEST_FILE = "mooduo_module.yaml"
REQUIRED_KEYS = ("name", "version", "license", "author", "runtime", "depends")
RUNTIMES = {"node_only", "cloud_only", "node_first", "both"}


class ManifestError(ValueError):
    pass


@dataclass
class Manifest:
    name: str
    version: str
    license: str
    author: str
    runtime: str
    depends: list[str]
    display_name: str = ""
    summary: str = ""
    category: str = ""
    application: bool = False
    installable: bool = True
    auto_install: bool | list[str] = False
    on_demand: bool = False   # só instala quando a pessoa clica em Instalar em Apps (como no Odoo)
    multi_company: dict = field(default_factory=dict)
    sync: dict = field(default_factory=dict)
    path: Path | None = None

    @classmethod
    def from_dict(cls, data: dict, path: Path | None = None) -> "Manifest":
        if not isinstance(data, dict):
            raise ManifestError(f"{path}: manifesto precisa ser um mapa YAML")
        missing = [k for k in REQUIRED_KEYS if k not in data]
        if missing:
            raise ManifestError(f"{path}: campos obrigatórios ausentes: {', '.join(missing)}")
        if data["runtime"] not in RUNTIMES:
            raise ManifestError(f"{path}: runtime inválido {data['runtime']!r}")
        depends = list(data.get("depends") or [])
        # Dependência implícita do núcleo (Odoo força 'base' quando depends vem vazio).
        if data["name"] != CORE and CORE not in depends:
            depends.insert(0, CORE)
        auto = data.get("auto_install", False)
        if isinstance(auto, list) and not set(auto) <= set(depends):
            raise ManifestError(f"{path}: gatilhos de auto_install precisam ser dependências")
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        extra = {k: v for k, v in data.items() if k in known and k not in ("depends", "path")}
        return cls(**{**extra, "depends": depends, "path": path})


def load_manifests(addons_path: Path) -> dict[str, Manifest]:
    out: dict[str, Manifest] = {}
    for mf in sorted(Path(addons_path).glob(f"*/{MANIFEST_FILE}")):
        data = yaml.safe_load(mf.read_text(encoding="utf-8"))
        m = Manifest.from_dict(data, mf.parent)
        if m.name != mf.parent.name:
            raise ManifestError(f"{mf}: name {m.name!r} difere da pasta {mf.parent.name!r}")
        out[m.name] = m
    return out


def resolve_order(manifests: dict[str, Manifest], targets: Iterable[str] | None = None) -> list[str]:
    """Ordem topológica (Kahn) com desempate alfabético; inclui dependências transitivas."""
    if targets is None:
        targets = manifests.keys()
    needed: set[str] = set()
    stack = list(targets)
    while stack:
        n = stack.pop()
        if n in needed:
            continue
        if n not in manifests:
            raise ManifestError(f"dependência ausente: {n!r}")
        needed.add(n)
        for d in manifests[n].depends:
            if d not in manifests:
                raise ManifestError(f"{n} depende de {d!r}, que não existe")
            stack.append(d)
    indeg = {n: 0 for n in needed}
    children: dict[str, list[str]] = {n: [] for n in needed}
    for n in needed:
        for d in manifests[n].depends:
            indeg[n] += 1
            children[d].append(n)
    heap = [n for n, k in indeg.items() if k == 0]
    heapq.heapify(heap)
    order: list[str] = []
    while heap:
        n = heapq.heappop(heap)
        order.append(n)
        for c in children[n]:
            indeg[c] -= 1
            if indeg[c] == 0:
                heapq.heappush(heap, c)
    if len(order) != len(needed):
        cyc = sorted(n for n, k in indeg.items() if k > 0)
        raise ManifestError(f"ciclo de dependências entre: {', '.join(cyc)}")
    return order


def depth(manifests: dict[str, Manifest], name: str, _memo: dict | None = None) -> int:
    memo = _memo if _memo is not None else {}
    if name not in memo:
        deps = manifests[name].depends
        memo[name] = 0 if not deps else 1 + max(depth(manifests, d, memo) for d in deps)
    return memo[name]


def downstream(manifests: dict[str, Manifest], name: str) -> list[str]:
    """Módulos que precisam sair junto quando ``name`` é desinstalado."""
    out: set[str] = set()
    frontier = [name]
    while frontier:
        cur = frontier.pop()
        for m in manifests.values():
            if cur in m.depends and m.name not in out:
                out.add(m.name)
                frontier.append(m.name)
    return [n for n in resolve_order(manifests) if n in out]


def auto_install_candidates(manifests: dict[str, Manifest], installed: set[str]) -> list[str]:
    out = []
    for m in manifests.values():
        if m.name in installed or not m.installable or not m.auto_install:
            continue
        triggers = m.depends if m.auto_install is True else m.auto_install
        if set(triggers) <= installed and set(m.depends) <= installed:
            out.append(m.name)
    return sorted(out)
