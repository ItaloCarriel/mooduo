"""Fronteira temporária das rotas próprias de fiscalização, somente laboratório."""
import os

from fastapi import Request

from ..orm import AccessError
from ..orm.operacoes import modo_lab

MENSAGEM = "Documentos fiscais emitidos em revisão de permissões neste laboratório."


def exigir(env):
    if modo_lab(env.conn):
        raise AccessError(MENSAGEM)


def revisao_fiscal(request: Request):
    # Sem acesso a dados ou serviços fiscais antes da autorização.
    # Resolver app apenas na requisição, evitando import circular.
    if os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") == "1":
        from .app import env_of, load_context

        with env_of(load_context(request)) as env:
            exigir(env)
