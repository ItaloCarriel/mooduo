"""Quem é da equipe e com quais papéis. O Access só diz "é da equipe"; os papéis ficam aqui (plano do cloud, 5.10.3).

A tabela ``equipe`` (e-mail, nome, papéis) é da etapa C3. Até lá o provedor é a variável MOODUO_CONSOLE_EQUIPE:
``email|Nome|papel+papel;email|Nome|papel`` (papéis: vendedor, implantador, tecnico, suporte, admin).
E-mail fora da lista = 403. Só ``admin`` vê "Todos" e todas as visões. Nada aqui altera papéis (isso é do admin, em C3).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

PAPEIS_VALIDOS = ("vendedor", "implantador", "tecnico", "suporte", "admin")


@dataclass(frozen=True)
class Membro:
    email: str
    nome: str
    papeis: tuple[str, ...]

    @property
    def admin(self) -> bool:
        return "admin" in self.papeis

    @property
    def visoes(self) -> tuple[str, ...]:
        """Visões do painel que a pessoa pode abrir (admin: todas)."""
        base = ("vendedor", "implantador", "tecnico", "suporte")
        return base if self.admin else tuple(p for p in base if p in self.papeis)

    @property
    def iniciais(self) -> str:
        partes = [p for p in self.nome.split() if p]
        return ("".join(p[0] for p in partes[:2]) or "?").upper()

    @property
    def cargo(self) -> str:
        return "Administração" if self.admin else {"vendedor": "Vendedor", "implantador": "Implantador", "tecnico": "Técnico", "suporte": "Suporte"}.get(self.visoes[0], "Equipe") if self.visoes else "Equipe"


class Equipe(Protocol):
    def buscar(self, email: str) -> Membro | None: ...


class EquipeEnv:
    def __init__(self, texto: str | None = None):
        self._m: dict[str, Membro] = {}
        for item in ((os.getenv("MOODUO_CONSOLE_EQUIPE") or "") if texto is None else texto).split(";"):
            partes = [p.strip() for p in item.split("|")]
            if len(partes) != 3 or not partes[0]:
                continue
            papeis = tuple(p for p in partes[2].split("+") if p in PAPEIS_VALIDOS)
            if papeis:
                self._m[partes[0].lower()] = Membro(partes[0].lower(), partes[1] or partes[0], papeis)

    def buscar(self, email):
        return self._m.get((email or "").strip().lower())
