"""DANFE (NF-e) e DACTE (CT-e) em PDF a partir do XML, com a biblioteca ``brazilfiscalreport``.

O layout é normativo (posições e fontes definidas no manual) e muda com as versões do schema:
desenhar à mão seria semanas de trabalho para um resultado pior. O PDF fica guardado no documento
(``dfe.documento.pdf``) para aparecer anexado na ficha; o XML continua sendo a fonte da verdade.
"""

from __future__ import annotations

import logging

log = logging.getLogger("mooduo.dfe")

IMPRIMIVEIS = ("nfe", "cte")
_NOME = {"nfe": "DANFE", "cte": "DACTE"}


class ErroImpressao(Exception):
    """Não foi possível gerar o PDF."""


def nome_arquivo(tipo: str, chave: str) -> str:
    return f"{_NOME.get(tipo, 'documento')}-{chave}.pdf"


def gerar(tipo: str, xml: str | bytes) -> bytes:
    """XML → bytes de um PDF. Levanta ``ErroImpressao`` com um motivo legível."""
    if tipo not in IMPRIMIVEIS:
        raise ErroImpressao("só a NF-e e o CT-e completos têm layout de impressão; "
                            "um resumo não tem itens nem totais para imprimir")
    try:
        if tipo == "nfe":
            from brazilfiscalreport.danfe import Danfe as Relatorio
        else:
            from brazilfiscalreport.dacte import Dacte as Relatorio
    except ImportError as erro:
        raise ErroImpressao("falta a biblioteca de impressão (brazilfiscalreport) neste servidor") from erro
    texto = xml if isinstance(xml, str) else xml.decode("utf-8-sig", "replace")
    try:
        pdf = Relatorio(xml=texto).output()
    except Exception as erro:  # noqa: BLE001 — a biblioteca falha com mensagens internas em variações de XML que não cobre
        raise ErroImpressao(f"não consegui montar o {_NOME[tipo]}: {erro}") from erro
    if not pdf:
        raise ErroImpressao("a biblioteca devolveu um PDF vazio")
    return bytes(pdf)
