"""Lista os arquivos com mais linhas sem cobertura (a partir do JSON do pytest-cov).

Uso: python scripts/cobertura_arquivos.py logs/cov.json [N] [--md]
"""
from __future__ import annotations

import json
import sys


def main() -> None:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    n = int(next((a for a in sys.argv[2:] if a.isdigit()), 40))
    md = "--md" in sys.argv
    rows = sorted(((v["summary"]["missing_lines"], f.replace(chr(92), "/"), v["summary"]["num_statements"],
                    v["summary"]["percent_covered"]) for f, v in d["files"].items()), reverse=True)
    if md:
        print("| Arquivo | Linhas | Sem cobertura | Cobertura |\n|---|---:|---:|---:|")
    for faltam, f, total, pct in rows[:n]:
        print(f"| `{f}` | {total} | {faltam} | {pct:.0f}% |" if md else f"{faltam:5d} {total:5d} {pct:5.1f}% {f}")


if __name__ == "__main__":
    main()
