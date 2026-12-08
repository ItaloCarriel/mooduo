"""Camada de dados do console: **troque aqui** a fonte quando o Arquiteto definir tabelas e origens.

O painel só conversa com ``FonteDados``. Cada método é de leitura e pode lançar exceção: o erro aparece só no bloco
(``painel.py`` trata cada um com seu ``try``). Devolver ``None`` ou lista vazia = estado vazio do bloco.
Dado que ainda não existe nunca vira zero: KPI sem valor mostra "—".

Fontes:
* ``mooduo``  (padrão): o próprio Mooduo (cadastro, O.S. do mooduo_service, agenda), ver ``fonte_mooduo.py``; sem banco configurado = vazio;
* ``vazia``: não lê nada; o console mostra os estados vazios do MD;
* ``exemplo``: dados FICTÍCIOS (empresas e pessoas inventadas) só para ver o visual. ``MOODUO_CONSOLE_DADOS=exemplo``.
Uma fonte real entra como nova classe e uma linha em ``FONTES``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Protocol

PAPEIS = (("vendedor", "Vendedor"), ("implantador", "Implantador"), ("tecnico", "Técnico"), ("suporte", "Suporte"))
ESCOPOS = ("meus", "todos")


@dataclass(frozen=True)
class Contexto:
    papel: str  # vendedor | implantador | tecnico | suporte
    escopo: str  # meus | todos
    usuario: str  # nome de exibição (a fonte real filtra pelo e-mail)
    email: str = ""


@dataclass(frozen=True)
class KpiValor:
    valor: Any
    sub: Any = ""
    tom: str | None = None  # sobrepõe o tom padrão do KPI (aviso/perigo)


class FonteDados(Protocol):
    def faixa(self, ctx: Contexto) -> dict | None:
        """{'texto': str, 'acoes': [(rótulo, classe)] opcional, 'meta': {rotulo, valor, de, pct, nota} | None}."""

    def kpis(self, ctx: Contexto) -> dict[str, KpiValor]:
        """KPIs por id (ver ``painel.LAYOUT``). Id ausente = "—"."""

    def contadores(self, ctx: Contexto) -> dict[str, str]:
        """Contadores em pílula da lateral: clientes, vendas, impl, suporte, agenda, demo."""

    def bloco(self, nome: str, ctx: Contexto) -> Any:
        """Dados do bloco ``nome`` (formato em ``exemplo.py``) ou None/vazio."""


class FonteVazia:
    """Sem fonte ligada: tudo vazio. É o padrão até a fonte definitiva existir."""

    def faixa(self, ctx):
        return None

    def kpis(self, ctx):
        return {}

    def contadores(self, ctx):
        return {}

    def bloco(self, nome, ctx):
        return None

    # -- telas da lateral: fonte ligada, porém sem registros (prints e testes do estado vazio)
    def clientes(self, ctx):
        return []

    def cliente(self, cid, ctx):
        return None

    def chamados(self, ctx):
        return []

    def chamado(self, cid, ctx):
        return None

    def agenda(self, ctx):
        return []

    def funil(self, ctx):
        return None  # mooduo_crm ainda não existe

    def implantacoes(self, ctx):
        return None  # implantação ainda não existe

    def demos(self, ctx):
        return None  # sem fonte de demos

    def acesso_liberado(self, alvo, ctx):
        return None

    def destino_login(self, alvo):
        return None


def _exemplo():
    from .exemplo import FonteExemplo

    return FonteExemplo()


def _mooduo():
    from .fonte_mooduo import FonteMooduo

    return FonteMooduo()


FONTES = {"mooduo": _mooduo, "vazia": FonteVazia, "exemplo": _exemplo}


def carregar_fonte() -> FonteDados:
    nome = (os.getenv("MOODUO_CONSOLE_DADOS") or "mooduo").strip().lower()
    if nome not in FONTES:
        raise RuntimeError(f"MOODUO_CONSOLE_DADOS={nome!r} desconhecida; use: {', '.join(FONTES)}")
    return FONTES[nome]()
