"""Geração de UUIDv7 (RFC 9562) na aplicação.

PostgreSQL 15/16 não tem ``uuidv7()`` nativo, então o id nasce no nó/terminal
(seção C.1 do documento de arquitetura). Os ids são ordenáveis por tempo e
monotônicos dentro do mesmo processo.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_counter = 0  # 12 bits (rand_a) usados como contador monotônico


def uuid7() -> uuid.UUID:
    global _last_ms, _counter
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last_ms:
            ms = _last_ms
            _counter += 1
            if _counter > 0xFFF:  # estouro do contador: avança 1 ms lógico
                ms += 1
                _counter = 0
        else:
            _counter = int.from_bytes(os.urandom(2), "big") & 0x3FF  # deixa folga
        _last_ms = ms
        counter = _counter
    rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76  # versão 7
    value |= (counter & 0xFFF) << 64
    value |= 0b10 << 62  # variante RFC 4122/9562
    value |= rand_b
    return uuid.UUID(int=value)


def uuid7_timestamp_ms(u: uuid.UUID) -> int:
    return u.int >> 80
