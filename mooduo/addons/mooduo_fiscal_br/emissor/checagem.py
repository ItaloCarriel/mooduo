"""Checagem do emissor fiscal para o build e o deploy: matriz de versões carrega e todos os XSD que ela pede existem.

Quem deve falhar com uma matriz quebrada é o DEPLOY, não o caixa:

* ``Dockerfile`` roda ``python -m mooduo.addons.mooduo_fiscal_br.emissor.checagem`` no build (matriz do repositório
  e XSD da imagem): erro aqui para o build e o container antigo segue no ar.
* Antes do ``up -d``, ``python -m mooduo checar-fiscal`` num container avulso confere o ambiente real (inclusive
  ``MOODUO_FISCAL_MATRIZ``, se definido). Ver docs/fiscal/ETAPA1_PL010I.md.
* Na partida (``serve``) o mesmo resultado só vai para o log: o servidor sobe e os outros documentos seguem.

Sem banco, sem rede, sem certificado.
"""

from __future__ import annotations

import datetime as dt
import sys

from .nucleo import matriz, xsd
from .nucleo.erros import ErroFiscal

DIAS_A_FRENTE = 30      # todo dia de hoje até hoje+30 precisa de um pacote vigente em nfe/nfce


def checar(hoje: dt.date | None = None) -> tuple[list[str], list[str]]:
    """(problemas, resumo). ``problemas`` vazio = pode fazer o deploy."""
    problemas: list[str] = []
    resumo = [f"matriz: {matriz.caminho_matriz()}"]
    try:
        docs = matriz.documentos()
    except Exception as exc:  # noqa: BLE001 — arquivo ausente/malformado: tudo o que importa é a mensagem
        return [f"matriz de versões não carrega: {exc}"], resumo
    for doc, msg in sorted(matriz.erros_de_carga().items()):
        problemas.append(f"{doc}: {msg}")
    hoje = hoje or matriz.agora().date()
    for doc in docs:
        if doc in matriz.erros_de_carga():
            continue
        try:
            resumo.append(f"{doc}: {matriz.pacote_vigente(doc, hoje).id} vigente em {hoje:%d/%m/%Y}")
            if doc in matriz.DOCUMENTOS_RTC:
                for n in range(1, DIAS_A_FRENTE + 1):
                    matriz.pacote_vigente(doc, hoje + dt.timedelta(days=n))
        except ErroFiscal as exc:
            problemas.append(f"{doc}: {exc}")
    falta: list[str] = []
    for doc in docs:
        if doc in matriz.erros_de_carga():
            continue                            # já está em problemas; os outros documentos são conferidos
        try:
            falta += xsd.faltando(doc)
        except ErroFiscal as exc:
            problemas.append(f"{doc}: XSD não conferidos: {exc}")
    problemas += [f"XSD oficial ausente: {f}" for f in sorted(set(falta))]
    return problemas, resumo


def main(argv: list[str] | None = None) -> int:
    problemas, resumo = checar()
    for linha in resumo:
        print(linha)
    if problemas:
        print("FISCAL: a matriz de versões ou os XSD têm problema; NÃO faça o deploy:", file=sys.stderr)
        for p in problemas:
            print(f"  - {p}", file=sys.stderr)
        return 1
    print("fiscal ok: matriz carregada e XSD completos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
