"""Limite provisório das operações sensíveis de frete no laboratório de permissões."""
import os

from fastapi import Request

from ..orm import AccessError
from ..orm.operacoes import modo_lab

MENSAGEM = "Operações fiscais e financeiras de frete em revisão de permissões neste laboratório."


def em_revisao(env):
    return modo_lab(env.conn)


def em_revisao_registro(rec):
    # Nem mesmo acessa o ambiente de um registro no caminho legado.
    return os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") == "1" and em_revisao(rec.env)


def revisao_frete(request: Request):
    if os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") == "1":
        from .app import env_of, load_context

        with env_of(load_context(request)) as env:
            if em_revisao(env):
                raise AccessError(MENSAGEM)
