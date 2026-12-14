"""Senha do SMTP guardada cifrada no banco (Fernet), com a chave derivada de ``MOODUO_SECRET_KEY`` (do .env).

O servidor precisa da senha legível para entrar no SMTP sem ninguém digitar. Ela nunca vai para tela, log ou
mensagem de erro. Se ``MOODUO_SECRET_KEY`` mudar, a senha guardada deixa de abrir e é preciso digitá-la de novo.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from mooduo.config import settings


class SenhaIlegivel(Exception):
    pass


def _fernet() -> Fernet:
    chave = hashlib.sha256(f"mooduo-email-smtp:{settings.secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(chave))


def cifrar(texto: str) -> str:
    return _fernet().encrypt(texto.encode("utf-8")).decode("ascii")


def decifrar(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        raise SenhaIlegivel("Não consegui abrir a senha guardada do e-mail (a chave de segurança do servidor mudou). "
                            "Digite a senha de novo em Configurações › Comunicação › Servidor de e-mail.") from None
