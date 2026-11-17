"""Utilitário de data/hora do sistema (equivalente a ``fields.Datetime.now()``).

Nunca use ``datetime.utcnow()`` (ingênuo e obsoleto). Tudo é ``timestamptz``.
Também gera o *Hybrid Logical Clock* (HLC) usado para ordenar eventos entre nós.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

_lock = threading.Lock()
_hlc_ms = 0
_hlc_counter = 0


def now() -> datetime:
    """Agora, com fuso (UTC). Fonte única de tempo para o ORM e a sync."""
    return datetime.now(timezone.utc)


def hlc(node_tag: str) -> str:
    """Retorna ``<ms_epoch>-<contador>-<nó>`` monotônico neste processo."""
    global _hlc_ms, _hlc_counter
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms > _hlc_ms:
            _hlc_ms, _hlc_counter = ms, 0
        else:
            _hlc_counter += 1
        return f"{_hlc_ms:013d}-{_hlc_counter:04d}-{node_tag}"
