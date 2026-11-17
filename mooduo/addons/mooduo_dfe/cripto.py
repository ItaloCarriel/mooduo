"""Senha do certificado guardada cifrada no banco (Fernet), com chave derivada de ``MOODUO_SECRET_KEY``.

O .pfx já é protegido pela própria senha; a senha, essa sim, precisa ficar legível para o servidor
buscar as notas sem ninguém digitar. Se ``MOODUO_SECRET_KEY`` mudar, a senha guardada deixa de abrir
e é preciso informá-la de novo no cadastro da empresa.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from mooduo.config import settings

from .sefaz.certificado import ErroCertificado


def _fernet() -> Fernet:
    chave = hashlib.sha256(f"mooduo-dfe:{settings.secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(chave))


def cifrar(texto: str) -> str:
    return _fernet().encrypt(texto.encode("utf-8")).decode("ascii")


def decifrar(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken:
        raise ErroCertificado("não consegui abrir a senha guardada do certificado (a chave de segurança do "
                              "servidor mudou). Informe a senha de novo no cadastro da empresa.") from None
