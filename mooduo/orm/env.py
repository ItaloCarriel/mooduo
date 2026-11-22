"""Ambiente de execução (equivalente a ``odoo.api.Environment``).

Carrega o usuário, a **empresa ativa** (``env.company``, a que cria documentos)
e as **empresas permitidas** (``env.company_ids``, o que se vê). Ao entrar numa
transação, grava as empresas permitidas em ``mooduo.allowed_company_ids`` via
``set_config(..., is_local => true)`` — é essa configuração que as políticas de
RLS (FORCE) do PostgreSQL leem. ORM e banco aplicam a mesma regra: duas barreiras.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from .registry import registry

if TYPE_CHECKING:  # pragma: no cover
    import psycopg

    from .model import Model


class AccessError(PermissionError):
    """Violação de regra de empresa/permissão detectada pelo ORM."""


class Environment:
    def __init__(
        self,
        conn: "psycopg.Connection",
        *,
        user_id: uuid.UUID | None,
        company_id: uuid.UUID | None,
        company_ids: list[uuid.UUID] | tuple[uuid.UUID, ...],
        node_id: uuid.UUID | None = None,
        node_tag: str = "n0",
    ):
        company_ids = tuple(company_ids)
        if company_id is not None and company_id not in company_ids:
            raise AccessError("a empresa ativa precisa estar entre as empresas permitidas")
        self.conn = conn
        self.user_id = user_id
        self.company_id = company_id
        self.company_ids = company_ids
        self.node_id = node_id
        self.node_tag = node_tag

    # -- contexto de sessão no PostgreSQL -------------------------------------
    def apply_db_context(self) -> None:
        """Precisa rodar dentro da transação (SET LOCAL morre no COMMIT)."""
        arr = "{" + ",".join(str(c) for c in self.company_ids) + "}"
        self.conn.execute(
            "SELECT set_config('mooduo.allowed_company_ids', %s, true),"
            "       set_config('mooduo.user_id', %s, true)",
            (arr, str(self.user_id or "")),
        )

    @property
    def acesso(self):
        """Grupos, permissões e regras de registro do usuário (carregados uma vez por ambiente)."""
        a = self.__dict__.get("_acesso")
        if a is None:
            from .acesso import Acesso

            a = self.__dict__["_acesso"] = Acesso(self)
        return a

    def __getitem__(self, model_name: str) -> "Model":
        cls = registry.get(model_name)
        return cls(self, [])

    def __contains__(self, model_name: str) -> bool:
        return model_name in registry

    @property
    def company(self) -> "Model":
        return self["core.company"].browse([self.company_id] if self.company_id else [])

    @property
    def companies(self) -> "Model":
        return self["core.company"].browse(list(self.company_ids))

    def with_company(self, company_id: uuid.UUID) -> "Environment":
        return Environment(
            self.conn,
            user_id=self.user_id,
            company_id=company_id,
            company_ids=self.company_ids,
            node_id=self.node_id,
            node_tag=self.node_tag,
        )
