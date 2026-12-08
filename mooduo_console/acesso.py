"""Registro de "Abrir o login" (quem, quando, qual cliente/demo, chamado opcional; sem motivo, decisão do Italo).

A tabela ``acesso_base_log`` é do próprio console, mas é da etapa C3 e ainda não existe; nenhuma tabela nova é criada aqui.
Até lá o registro vai para o **log estruturado** do console (logger ``mooduo.console.acesso``, uma linha JSON por abertura).
Quando a tabela existir, entra uma implementação de ``RegistroAcesso`` que grava nela, sem mudar as rotas.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Protocol

log = logging.getLogger("mooduo.console.acesso")


@dataclass(frozen=True)
class Abertura:
    quem_email: str
    quem_nome: str
    quando: str  # ISO 8601 com fuso
    alvo: str  # id do cliente ou da demo
    tipo: str  # cliente | demo
    chamado: str | None = None


class RegistroAcesso(Protocol):
    def registrar(self, a: Abertura) -> None: ...


class RegistroLog:
    def registrar(self, a: Abertura) -> None:
        log.info("acesso_base %s", json.dumps(asdict(a), ensure_ascii=False, sort_keys=True))


def agora_iso(agora: datetime) -> str:
    return agora.isoformat(timespec="seconds")
