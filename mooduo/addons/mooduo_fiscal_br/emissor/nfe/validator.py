"""Validação local da NF-e/NFC-e contra o XSD oficial do pacote vigente (antes de qualquer envio)."""

from __future__ import annotations

import datetime as dt

from ..nucleo import xsd
from ..nucleo.matriz import Pacote


def _doc(modelo: int) -> str:
    return "nfce" if int(modelo) == 65 else "nfe"


def validar_nfe(nfe, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    """``NFe`` (assinada, pois a Signature é obrigatória no XSD). Levanta ``ErroSchema`` com linha e mensagem."""
    return xsd.validar(nfe, _doc(modelo), "nfe", em=em, pacote=pacote)


def validar_envio(envi, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    return xsd.validar(envi, _doc(modelo), "envio", em=em, pacote=pacote)


def validar_proc(proc, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    return xsd.validar(proc, _doc(modelo), "proc", em=em, pacote=pacote)
