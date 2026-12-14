"""Busca e paginação das listas montadas à mão (estoque, extrato, loja, petshop).

Mesmos parâmetros de URL do record_list: `q` (texto), `f` (filtros) e `offset`; 80 linhas por página.
As rotas devolvem `offset`, `limit` e `total` para `ui.pager`, e `facets` para `ui.searchview`."""

from __future__ import annotations

from fastapi import Request

PAGINA = 80


def limite_offset(offset: int, total: int, limite: int = PAGINA) -> int:
    """Offset válido para o total (volta para a última página quando o filtro encolheu a lista)."""
    return max(0, min(int(offset or 0), max(total - 1, 0))) // limite * limite


def fatiar(itens: list, offset: int, limite: int = PAGINA) -> tuple[list, int, int, int]:
    """Uma página de uma lista já filtrada em memória: (itens, offset, limite, total)."""
    total = len(itens)
    offset = limite_offset(offset, total, limite)
    return itens[offset:offset + limite], offset, limite, total


def facetas(request: Request, q: str = "", filtros: dict[str, str] | None = None, selecionados: list[str] | None = None) -> list[dict]:
    """Etiquetas da busca (texto e filtros) com o link para remover cada uma."""
    from .app import url_with

    selecionados = list(selecionados or [])
    saida: list[dict] = []
    if q:
        saida.append({"label": q, "kind": "text", "remove": url_with(request, q=None)})
    for chave in selecionados:
        if filtros and chave in filtros:
            saida.append({"label": filtros[chave], "kind": "filter",
                          "remove": url_with(request, f=[x for x in selecionados if x != chave])})
    return saida
