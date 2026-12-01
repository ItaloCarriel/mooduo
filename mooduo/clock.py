"""Utilitário de data/hora do sistema (equivalente a ``fields.Datetime.now()``).

Nunca use ``datetime.utcnow()`` (ingênuo e obsoleto). Tudo é ``timestamptz``.
Também gera o *Hybrid Logical Clock* (HLC) usado para ordenar eventos entre nós.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

_lock = threading.Lock()
_hlc_ms = 0
_hlc_counter = 0


def now() -> datetime:
    """Agora, com fuso (UTC). Fonte única de tempo para o ORM e a sync."""
    return datetime.now(timezone.utc)


FUSO_PADRAO = "America/Manaus"   # o mesmo padrão de Configurações › Geral › Fuso horário


def fuso(env=None) -> ZoneInfo:
    """Fuso da empresa do ``env`` (Configurações › Geral › Fuso horário, com herança da matriz).

    Sem ``env`` (ou sem empresa), o fuso do processo (``TZ``) ou o padrão. Nunca levanta erro."""
    nome = None
    if env is not None and getattr(env, "company_id", None) is not None:
        try:
            from .addons.mooduo_settings.models import get_value

            nome = get_value(env, "geral.fuso")
        except Exception:  # noqa: BLE001 — banco sem o módulo de configurações
            nome = None
    for candidato in (nome, os.environ.get("TZ"), FUSO_PADRAO):
        if candidato:
            try:
                return ZoneInfo(str(candidato))
            except Exception:  # noqa: BLE001 — nome de fuso inválido
                continue
    return ZoneInfo(FUSO_PADRAO)


def local(valor, env=None):
    """Data e hora no fuso da empresa (para mostrar ou imprimir). Data sem hora e valor vazio voltam como estão."""
    if isinstance(valor, datetime) and valor.tzinfo is not None:
        return valor.astimezone(fuso(env))
    return valor


def hoje(env=None) -> date:
    """Data de hoje no fuso da empresa. ``now().date()`` é a data em UTC: depois das 20h (AMT) já é amanhã."""
    return now().astimezone(fuso(env)).date()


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
