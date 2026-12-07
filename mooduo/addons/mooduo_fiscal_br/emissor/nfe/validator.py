"""Validação local da NF-e/NFC-e contra o XSD oficial do pacote vigente (antes de qualquer envio)."""

from __future__ import annotations

import datetime as dt
import logging

from ..nucleo import matriz, xsd
from ..nucleo.erros import ErroArtefatoAusente, ErroSchema
from ..nucleo.matriz import Pacote

log = logging.getLogger("mooduo.fiscal")


def _doc(modelo: int) -> str:
    return "nfce" if int(modelo) == 65 else "nfe"


def validar_nfe(nfe, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    """``NFe`` (assinada, pois a Signature é obrigatória no XSD). Levanta ``ErroSchema`` com linha e mensagem."""
    return xsd.validar(nfe, _doc(modelo), "nfe", em=em, pacote=pacote)


def validar_envio(envi, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    return xsd.validar(envi, _doc(modelo), "envio", em=em, pacote=pacote)


def validar_transmissao(envi, *, modelo: int = 55, em: dt.date | dt.datetime | None = None) -> Pacote:
    """Validação local imediatamente antes de transmitir. ``em`` é o MOMENTO DA TRANSMISSÃO (fuso da empresa): o
    pacote vigente nele é o que vale, não o do dhEmi. Na janela de virada (``matriz.pacote_da_janela``) valida também
    no outro pacote; recusa em qualquer um dos dois = :class:`ErroSchema` e nada vai à rede."""
    em = em if em is not None else matriz.agora()
    p = validar_envio(envi, modelo=modelo, em=em)
    outro = matriz.pacote_da_janela(_doc(modelo), em)
    if outro is not None and outro.id != p.id:
        try:
            validar_envio(envi, modelo=modelo, pacote=outro.id)
        except (ErroArtefatoAusente, FileNotFoundError) as exc:
            log.warning("janela de virada %s/%s: XSD do %s ausente, validado só no vigente (%s)", p.id, outro.id,
                        outro.id, exc)
        except ErroSchema as exc:
            raise ErroSchema(
                f"Janela de virada {p.id}/{outro.id} ({matriz.dia_de(em):%d/%m/%Y}): o XML passa no {p.id}, vigente "
                f"na transmissão, mas não no {outro.id}. Não foi transmitido. {exc}", exc.erros) from exc
    return p


def validar_proc(proc, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    return xsd.validar(proc, _doc(modelo), "proc", em=em, pacote=pacote)
