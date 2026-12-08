"""Áreas da lateral, papéis e permissões (plano do cloud 5.10.4-2; decisões D7 e D8 do Design).

Papéis: vendedor, implantador, tecnico, suporte, admin (= "Gerente" nas telas). Uma pessoa pode ter mais de um:
a permissão é a união. ``admin`` vê tudo.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..equipe import Membro


@dataclass(frozen=True)
class Area:
    chave: str  # chave do item da lateral (painel, clientes, vendas, impl, suporte, agenda, demo, config)
    rota: str
    titulo: str
    papeis: tuple[str, ...]  # quem abre a área (admin sempre)


AREAS = {
    "clientes": Area("clientes", "/clientes", "Clientes", ("vendedor", "implantador", "tecnico", "suporte")),
    "vendas": Area("vendas", "/vendas", "Vendas", ("vendedor",)),
    "implantacao": Area("implantacao", "/implantacao", "Implantação", ("vendedor", "implantador", "tecnico", "suporte")),
    "suporte": Area("suporte", "/suporte", "Suporte", ("implantador", "tecnico", "suporte")),
    "agenda": Area("agenda", "/agenda", "Agenda", ("vendedor", "implantador", "tecnico", "suporte")),
    "demos": Area("demos", "/demos", "Demos", ("vendedor", "implantador", "tecnico", "suporte")),
    "configuracoes": Area("config", "/configuracoes", "Configurações", ()),  # D8: só gerente/admin
}


def pode(m: Membro, area: str) -> bool:
    if m.admin:
        return True
    return bool(set(m.papeis) & set(AREAS[area].papeis))


def ve_valores(m: Membro) -> bool:
    """D7: técnico e suporte não veem plano e mensalidade; vendedor, implantador e admin veem."""
    return m.admin or bool({"vendedor", "implantador"} & set(m.papeis))


def abre_base_de_cliente(m: Membro) -> bool:
    """8.25: vendedor só abre a demo. Os demais (e admin) abrem o login do cliente."""
    return m.admin or bool(set(m.papeis) - {"vendedor"})


def eh_admin(m: Membro) -> bool:
    return m.admin
