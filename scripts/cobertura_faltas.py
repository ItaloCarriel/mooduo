"""Mostra as linhas sem cobertura de um arquivo (JSON do pytest-cov), agrupadas em faixas.

Uso: python scripts/cobertura_faltas.py logs/cov.json mooduo/addons/mooduo_fatura/servico.py
"""
from __future__ import annotations

import json
import sys


def faixas(nums: list[int]) -> list[str]:
    out, ini, ant = [], None, None
    for n in nums:
        if ini is None:
            ini = ant = n
        elif n == ant + 1:
            ant = n
        else:
            out.append(f"{ini}-{ant}" if ant != ini else str(ini))
            ini = ant = n
    if ini is not None:
        out.append(f"{ini}-{ant}" if ant != ini else str(ini))
    return out


def main() -> None:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    alvo = sys.argv[2].replace("\\", "/")
    for f, v in d["files"].items():
        if f.replace(chr(92), "/").endswith(alvo):
            print(f, v["summary"]["percent_covered"])
            print(", ".join(faixas(v["missing_lines"])))


if __name__ == "__main__":
    main()
