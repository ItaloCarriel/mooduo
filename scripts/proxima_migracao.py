"""Mostra o próximo número de migração de um módulo, conferido no origin/main e na branch atual.

Uso: python scripts/proxima_migracao.py mooduo_fatura
Também avisa números repetidos (dois arquivos NNNN_ no mesmo módulo).
"""
import re
import subprocess
import sys


def _arquivos(ref: str, pasta: str) -> list[str]:
    try:
        saida = subprocess.check_output(["git", "ls-tree", "--name-only", f"{ref}:{pasta}"],
                                        stderr=subprocess.DEVNULL, text=True)
    except subprocess.CalledProcessError:
        return []
    return [n for n in saida.split() if re.match(r"\d{4}_.*\.sql$", n)]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    modulo = sys.argv[1]
    pasta = f"mooduo/addons/{modulo}/migrations"
    subprocess.call(["git", "fetch", "-q", "origin", "main"])
    nomes = set(_arquivos("origin/main", pasta)) | set(_arquivos("HEAD", pasta))
    numeros = sorted(int(n[:4]) for n in nomes)
    vistos, repetidos = set(), set()
    for n in numeros:
        (repetidos if n in vistos else vistos).add(n)
    for n in sorted(repetidos):
        print(f"aviso: número {n:04d} repetido em {pasta}: "
              + ", ".join(sorted(x for x in nomes if int(x[:4]) == n)))
    proximo = (max(numeros) + 1) if numeros else 1
    print(f"{pasta}: próximo número {proximo:04d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
