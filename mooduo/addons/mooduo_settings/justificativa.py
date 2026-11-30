"""Justificativa de cancelamento e estorno, ligada por módulo em Configurações.

A chave é ``<módulo>.exigir_justificativa``. Desligada, o texto é opcional.
Ligada, cancelar ou estornar sem texto é recusado. O texto fica em
``settings.justificativa`` e aparece no histórico da ficha.
"""

from __future__ import annotations

import uuid

from mooduo import clock

from .models import definition, get_value


def ligada(env, chave: str) -> bool:
    try:
        definition(chave)
    except KeyError:
        return False
    return bool(get_value(env, chave))


def pede_justificativa(env, *chaves: str) -> bool:
    return any(ligada(env, chave) for chave in chaves)


def conferir_justificativa(env, chaves: str | tuple[str, ...] | list[str], texto: str | None) -> str:
    """Devolve o texto limpo. Recusa vazio quando alguma das chaves está ligada."""
    if isinstance(chaves, str):
        chaves = (chaves,)
    limpo = (texto or "").strip()
    if any(ligada(env, chave) for chave in chaves) and not limpo:
        raise ValueError("Informe a justificativa do cancelamento ou do estorno.")
    return limpo[:2000]


def registrar_justificativa(env, *, modelo: str, registro_id, acao: str, texto: str | None) -> None:
    limpo = (texto or "").strip()
    if not limpo or not registro_id:
        return
    if isinstance(registro_id, str):
        registro_id = uuid.UUID(registro_id)
    env["settings.justificativa"].create({
        "modelo": modelo,
        "registro_id": registro_id,
        "acao": acao,
        "texto": limpo[:2000],
        "usuario_id": env.user_id,
        "criado_em": clock.now(),
    })
