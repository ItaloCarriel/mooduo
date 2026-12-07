"""Adaptadores de canal (plano 5.11): ``enviar(mensagem) -> id_externo``, ``normalizar_evento(bruto)``,
``consultar_status(id_externo)``.

Nesta etapa só existe o ``simulado``: nada sai do sistema. E-mail (SES), chat do portal e WhatsApp oficial entram nas
etapas M7/M12, M9 e M13 (o WhatsApp só depois da decisão D10; a Evolution API continua desligada).
"""

from __future__ import annotations

import threading

from mooduo.uuid7 import uuid7


class Adaptador:
    codigo = ""

    def enviar(self, mensagem: dict) -> str:                         # pragma: no cover — interface
        raise NotImplementedError

    def normalizar_evento(self, bruto: dict) -> dict:                # pragma: no cover — interface
        raise NotImplementedError

    def consultar_status(self, id_externo: str) -> str:              # pragma: no cover — interface
        raise NotImplementedError


class Simulado(Adaptador):
    """Guarda na memória o que "enviou" (testes e telas). Nunca abre conexão de rede."""

    codigo = "simulado"

    def __init__(self):
        self._lock = threading.Lock()
        self.enviados: list[dict] = []

    def enviar(self, mensagem: dict) -> str:
        ident = f"sim-{uuid7()}"
        with self._lock:
            self.enviados.append({**mensagem, "id_externo": ident})
            del self.enviados[:-200]                                 # só os últimos 200
        return ident

    def normalizar_evento(self, bruto: dict) -> dict:
        return {"id_externo": bruto.get("id_externo"), "status": bruto.get("status", "entregue")}

    def consultar_status(self, id_externo: str) -> str:
        return "enviado"


_ADAPTADORES: dict[str, Adaptador] = {"simulado": Simulado()}


def adaptador(codigo: str = "simulado") -> Adaptador:
    try:
        return _ADAPTADORES[codigo]
    except KeyError:
        raise ValueError(f"Canal {codigo!r} ainda não existe nesta versão.") from None
