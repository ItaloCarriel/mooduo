"""Testar a conexão e enviar PLU pelo adaptador da balança, gravando cada operação no log."""

from __future__ import annotations

from collections.abc import Sequence

from mooduo import clock

from ..balanca_models import registrar
from .adaptadores import Conector, Resultado, adaptador_para


def _adaptador(balanca, conectar: Conector | None = None):
    return adaptador_para(balanca.adaptador, balanca.ip, balanca.porta, balanca.tempo_limite, conectar=conectar)


def testar_conexao(env, balanca, conectar: Conector | None = None) -> Resultado:
    """Abre a conexão na porta configurada, guarda o resultado na balança e grava o log."""
    r = _adaptador(balanca, conectar).testar_conexao()
    balanca.write({"ultimo_teste_em": clock.now(), "ultimo_resultado": "ok" if r.ok else "erro",
                   "ultima_mensagem": r.mensagem})
    registrar(env, balanca, "teste_conexao", r.ok, r.mensagem)
    return r


def enviar_plu(env, balanca, itens: Sequence[dict], conectar: Conector | None = None) -> Resultado:
    """Envia o cadastro de produtos à balança. Sem protocolo confirmado, o adaptador recusa e o log registra."""
    r = _adaptador(balanca, conectar).enviar_plu(list(itens))
    registrar(env, balanca, "envio_plu", r.ok, r.mensagem)
    return r
