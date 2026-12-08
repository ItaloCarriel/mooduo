"""Resumo do pytest para o CI (GITHUB_STEP_SUMMARY): totais e a lista de testes que falharam.

Uso: python scripts/ci_resumo_pytest.py pytest-junit.xml [outro.xml ...] >> "$GITHUB_STEP_SUMMARY"
Com vários relatórios (um por grupo do CI) soma os totais e junta as falhas.
Só lê os relatórios JUnit; não decide verde/vermelho (no CI quem decide é o resultado dos jobs "testes N/M").
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def _linha(texto: str | None, limite: int = 220) -> str:
    t = " ".join((texto or "").split())
    t = t.replace("|", "\\|")
    return t if len(t) <= limite else t[: limite - 1] + "…"


def main(*caminhos: str) -> int:
    print("## Testes (pytest)\n")
    arquivos = [Path(c) for c in caminhos]
    faltando = [a for a in arquivos if not a.exists()]
    arquivos = [a for a in arquivos if a.exists()]
    if not arquivos:
        print("O pytest não gerou o relatório JUnit: a suíte nem chegou a rodar. Veja o log dos jobs **testes N/M**.")
        return 0
    if faltando:
        print(f"Relatório ausente ({', '.join(a.as_posix() for a in faltando)}): esse grupo não chegou a rodar.\n")
    raizes = [ET.parse(a).getroot() for a in arquivos]
    suites = [s for r in raizes for s in ([r] if r.tag == "testsuite" else r.iter("testsuite"))]
    tot = {k: sum(int(s.get(k, 0) or 0) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
    tempo = sum(float(s.get("time", 0) or 0) for s in suites)
    passou = tot["tests"] - tot["failures"] - tot["errors"] - tot["skipped"]
    grupos = f" (somando {len(arquivos)} grupos; o tempo é a soma, os grupos rodam em paralelo)" if len(arquivos) > 1 else ""
    print(
        f"**{passou} passaram, {tot['failures']} falharam, {tot['errors']} com erro, "
        f"{tot['skipped']} pulados/xfail** em {tempo / 60:.1f} min{grupos}.\n"
    )
    problemas = []
    for caso in (c for r in raizes for c in r.iter("testcase")):
        for tipo, rotulo in (("failure", "falhou"), ("error", "erro")):
            for el in caso.findall(tipo):
                nome = f"{caso.get('classname', '')}::{caso.get('name', '')}"
                problemas.append((rotulo, nome, el.get("message") or el.text))
    if not problemas:
        print("Nenhuma falha.")
        return 0
    print("| Resultado | Teste | Mensagem |\n|---|---|---|")
    for rotulo, nome, msg in problemas:
        print(f"| {rotulo} | `{nome}` | {_linha(msg)} |")
    return 0


if __name__ == "__main__":
    sys.exit(main(*(sys.argv[1:] or ["pytest-junit.xml"])))
