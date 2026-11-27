"""Gera a tabela de casos de teste (docs/qa/<modulo>.md) a partir dos arquivos de teste.

Cada teste vira uma linha: caso, entrada (parâmetros do @pytest.mark.parametrize, quando há), resultado
esperado (a parte "deve_…" do nome ou a primeira linha do docstring) e arquivo::teste.

Uso: python scripts/qa_catalogo.py financeiro
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TESTES = RAIZ / "tests"
DOCS = RAIZ / "docs" / "qa"

# módulo -> (título, arquivos novos de QA, arquivos que já existiam e cobrem o módulo)
MODULOS = {
    "financeiro": (
        "Financeiro — lançamentos, faturas, parcelas, pagamentos, diários, contas e relatórios",
        ["test_qa_lancamentos.py", "test_qa_pagamentos.py", "test_qa_financeiro_web.py", "test_qa_relatorios_web.py",
         "test_qa_financeiro_cadastros_web.py"],
        ["test_fatura.py", "test_pagamentos.py", "test_dre.py", "test_relatorios_financeiros.py", "test_plano_contas.py",
         "test_contas_cliente.py", "test_sequencias_fatura.py"],
    ),
}


def humanizar(nome: str) -> str:
    return nome.removeprefix("test_").replace("_", " ").strip().capitalize()


def esperado(nome: str, doc: str | None) -> str:
    base = nome.removeprefix("test_")
    m = re.search(r"(?:^|_)((?:nao_)?(?:deve|devem|pode|podem)_.+)$", base)
    if m:
        return humanizar(m.group(1))
    return (doc or "").strip().splitlines()[0] if doc else humanizar(nome)


def entrada(fn: ast.FunctionDef, fonte: str) -> str:
    for dec in fn.decorator_list:
        if isinstance(dec, ast.Call) and getattr(dec.func, "attr", "") == "parametrize" and len(dec.args) >= 2:
            try:
                nomes = ast.literal_eval(dec.args[0])
                valores = ast.literal_eval(dec.args[1])
            except Exception:  # noqa: BLE001
                return "parametrizado"
            itens = valores[:6]
            txt = "; ".join(str(v) for v in itens) + (f" … (+{len(valores) - 6})" if len(valores) > 6 else "")
            return f"{nomes}: {txt}".replace("|", "\\|")
    return "—"


def linhas_de(arquivo: Path) -> list[tuple[str, str, str, str, str]]:
    fonte = arquivo.read_text(encoding="utf-8")
    arvore = ast.parse(fonte)
    secoes = [(i + 1, re.sub(r"^#\s*-+\s*|\s*-*$", "", ln).strip()) for i, ln in enumerate(fonte.splitlines())
              if re.match(r"^#\s*-{3,}", ln)]
    out = []
    for no in arvore.body:
        if isinstance(no, ast.FunctionDef) and no.name.startswith("test_"):
            sec = ""
            for lin, titulo in secoes:
                if lin < no.lineno:
                    sec = titulo
            doc = ast.get_docstring(no)
            caso = (doc or "").strip().splitlines()[0] if doc else humanizar(no.name)
            out.append((sec, caso.replace("|", "\\|"), entrada(no, fonte),
                        esperado(no.name, doc).replace("|", "\\|"), f"`{arquivo.name}::{no.name}`"))
    return out


def tabela(arquivos: list[str]) -> str:
    linhas = ["| Grupo | Caso | Entrada | Resultado esperado | Arquivo::teste |", "|---|---|---|---|---|"]
    n = 0
    for nome in arquivos:
        arq = TESTES / nome
        if not arq.exists():
            continue
        for sec, caso, ent, esp, ref in linhas_de(arq):
            linhas.append(f"| {sec or '—'} | {caso} | {ent} | {esp} | {ref} |")
            n += 1
    return f"{n} casos\n\n" + "\n".join(linhas)


def main() -> None:
    chave = sys.argv[1]
    titulo, novos, antigos = MODULOS[chave]
    DOCS.mkdir(parents=True, exist_ok=True)
    corpo = [f"# {titulo}\n", "Tabela gerada por `python scripts/qa_catalogo.py " + chave + "` a partir dos testes. "
             "Padrão dos testes: Arrange / Act / Assert comentado; nome `deve_<comportamento>_quando_<condição>`.\n",
             "## Casos novos de QA\n", tabela(novos), "\n## Casos que já existiam (mantidos)\n", tabela(antigos)]
    extra = DOCS / f"{chave}.extra.md"
    if extra.exists():
        corpo.append("\n" + extra.read_text(encoding="utf-8"))
    (DOCS / f"{chave}.md").write_text("\n".join(corpo) + "\n", encoding="utf-8")
    print("escrito", DOCS / f"{chave}.md")


if __name__ == "__main__":
    main()
