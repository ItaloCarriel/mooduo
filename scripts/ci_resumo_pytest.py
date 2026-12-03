"""Resumo do pytest para o CI (GITHUB_STEP_SUMMARY): totais e a lista de testes que falharam.

Uso: python scripts/ci_resumo_pytest.py pytest-junit.xml >> "$GITHUB_STEP_SUMMARY"
Só lê o relatório JUnit; não muda o resultado do job (quem decide verde/vermelho é o próprio pytest).
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def _linha(texto: str | None, limite: int = 220) -> str:
    t = " ".join((texto or "").split())
    t = t.replace("|", "\\|")
    return t if len(t) <= limite else t[: limite - 1] + "…"


def main(caminho: str) -> int:
    arq = Path(caminho)
    print("## Testes (pytest)\n")
    if not arq.exists():
        print("O pytest não gerou o relatório JUnit: a suíte nem chegou a rodar. Veja o log do passo **pytest**.")
        return 0
    raiz = ET.parse(arq).getroot()
    suites = [raiz] if raiz.tag == "testsuite" else list(raiz.iter("testsuite"))
    tot = {k: sum(int(s.get(k, 0) or 0) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
    tempo = sum(float(s.get("time", 0) or 0) for s in suites)
    passou = tot["tests"] - tot["failures"] - tot["errors"] - tot["skipped"]
    print(
        f"**{passou} passaram, {tot['failures']} falharam, {tot['errors']} com erro, "
        f"{tot['skipped']} pulados/xfail** em {tempo / 60:.1f} min.\n"
    )
    problemas = []
    for caso in raiz.iter("testcase"):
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
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "pytest-junit.xml"))
