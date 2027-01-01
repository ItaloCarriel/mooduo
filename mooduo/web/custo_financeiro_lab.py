"""Fronteira de rotas financeiras próprias ainda em revisão, somente lab."""
import os

from fastapi import Request

from ..orm import AccessError
from ..orm.operacoes import modo_lab

MENSAGEM = "Operações financeiras em revisão de permissões neste laboratório."


def exigir(env):
    if modo_lab(env.conn):
        raise AccessError(MENSAGEM)


def revisao_financeira(request: Request):
    # Não abrir outra sessão nem alterar a política legada.
    if os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") == "1":
        # app registra os roteadores no import; resolver só durante a requisição.
        from .app import env_of, load_context

        with env_of(load_context(request)) as env:
            exigir(env)


def revisao_fatura(request: Request):
    # Usar a rota reconhecida, não um parâmetro/URL controlado pelo usuário.
    path = request.scope["route"].path
    # O GET exato do painel usa a projeção autorizada e independente.
    if path == "/financeiro/painel" and request.method == "GET":
        return
    if path.startswith("/financeiro/") or path in {
        "/compras/{rid}/confirmar", "/compras/{rid}/faturas", "/compras/{rid}/carrinho",
    }:
        revisao_financeira(request)
