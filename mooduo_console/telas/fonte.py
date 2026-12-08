"""Fonte de dados das telas da lateral. Cada método devolve ``None`` quando **não há fonte ligada** (a tela mostra
"Ainda sem dados"), uma lista/dicionário (pode ser vazio) quando a fonte existe, e pode lançar exceção (erro só na área).

Fontes (decisões 8.23/8.24): clientes = ``core_parceiro``; chamados = ``svc_ordem``; agenda = ``svc_agendamento``.
Funil/negociações (``mooduo_crm``), planos (``mooduo_planos``), implantação e o vínculo cliente↔subdomínio **não existem**:
ficam em "Fonte não ligada". Nenhuma tabela nova.
"""

from __future__ import annotations

from typing import Any, Protocol

from ..dados import Contexto


class FonteTelas(Protocol):
    def clientes(self, ctx: Contexto) -> list[dict] | None: ...
    def cliente(self, cid: str, ctx: Contexto) -> dict | None: ...
    def chamados(self, ctx: Contexto) -> list[dict] | None: ...
    def chamado(self, cid: str, ctx: Contexto) -> dict | None: ...
    def agenda(self, ctx: Contexto) -> list[dict] | None: ...
    def funil(self, ctx: Contexto) -> list[dict] | None: ...
    def implantacoes(self, ctx: Contexto) -> list[dict] | None: ...
    def demos(self, ctx: Contexto) -> list[dict] | None: ...
    def acesso_liberado(self, alvo: str, ctx: Contexto) -> str | None:
        """D2: texto "liberado até hh:mm" quando houver fonte; ``None`` = não se sabe (sem fonte)."""

    def destino_login(self, alvo: str) -> tuple[str, str] | None:
        """(url do /login, tipo "cliente"|"demo") do alvo de ``POST /acesso/{alvo}``; ``None`` = desconhecido."""


class SemFonte:
    def clientes(self, ctx):
        return None

    def cliente(self, cid, ctx):
        return None

    def chamados(self, ctx):
        return None

    def chamado(self, cid, ctx):
        return None

    def agenda(self, ctx):
        return None

    def funil(self, ctx):
        return None

    def implantacoes(self, ctx):
        return None

    def demos(self, ctx):
        return None

    def acesso_liberado(self, alvo, ctx):
        return None

    def destino_login(self, alvo):
        return None


def da_fonte(fonte: Any) -> Any:
    """A fonte do painel pode ou não implementar as telas; se não, nada é lido."""
    return fonte if hasattr(fonte, "clientes") else SemFonte()
