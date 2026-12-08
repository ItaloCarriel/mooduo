"""Resume o JSON do pytest-cov por módulo (addons/*, web, orm, raiz).

Uso: python scripts/cobertura_modulos.py logs/cov.json [--md]
"""
from __future__ import annotations

import collections
import json
import sys


def modulo(caminho: str) -> str:
    p = caminho.replace("\\", "/").split("/")
    if "addons" in p:
        return p[p.index("addons") + 1]
    if len(p) > 2 and p[0] == "mooduo":
        return "web" if p[1] == "web" else ("orm" if p[1] == "orm" else "mooduo (núcleo)")
    return p[0]


def main() -> None:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    tot = collections.defaultdict(lambda: [0, 0])
    for f, v in d["files"].items():
        s = v["summary"]
        m = modulo(f)
        tot[m][0] += s["num_statements"]
        tot[m][1] += s["covered_lines"]
    md = "--md" in sys.argv
    if md:
        print("| Módulo | Linhas | Cobertas | Cobertura |\n|---|---:|---:|---:|")
    for k, (n, c) in sorted(tot.items()):
        pct = 100 * c / max(n, 1)
        print(f"| {k} | {n} | {c} | {pct:.1f}% |" if md else f"{k:28s} {n:6d} {c:6d} {pct:5.1f}%")
    n = sum(v[0] for v in tot.values()); c = sum(v[1] for v in tot.values())
    print(f"| **Total** | {n} | {c} | {100*c/n:.1f}% |" if md else f"TOTAL {n} {c} {100*c/n:.1f}%")


if __name__ == "__main__":
    main()
