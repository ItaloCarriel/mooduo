"""Validação local da NF-e/NFC-e contra o XSD oficial do pacote vigente (antes de qualquer envio)."""

from __future__ import annotations

import datetime as dt
import logging

from ..nucleo import matriz, xsd
from ..nucleo.erros import ErroArtefatoAusente, ErroJanelaVirada, ErroSchema
from ..nucleo.matriz import Pacote

log = logging.getLogger("mooduo.fiscal")


def _doc(modelo: int) -> str:
    return "nfce" if int(modelo) == 65 else "nfe"


def validar_nfe(nfe, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    """``NFe`` (assinada, pois a Signature é obrigatória no XSD). Levanta ``ErroSchema`` com linha e mensagem."""
    return xsd.validar(nfe, _doc(modelo), "nfe", em=em, pacote=pacote)


def validar_envio(envi, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    return xsd.validar(envi, _doc(modelo), "envio", em=em, pacote=pacote)


def validar_transmissao(envi, *, modelo: int = 55, em: dt.date | dt.datetime | None = None,
                        avisos: list[str] | None = None) -> Pacote:
    """Validação local imediatamente antes de transmitir. ``em`` é o MOMENTO DA TRANSMISSÃO (fuso da empresa): o
    pacote vigente nele é o que vale, não o do dhEmi; recusa nele = :class:`ErroSchema` e nada vai à rede.

    Na janela de virada (``matriz.janela_virada``: fuso da empresa ou de Brasília) valida também no outro pacote. Se
    a virada é estrita (``janela_estrita: true`` no pacote novo), recusa no outro = :class:`ErroJanelaVirada` e nada
    vai à rede. Sem a marca, a recusa vira AVISO (log + ``avisos``, que o transmissor grava como tentativa) e a nota
    segue no pacote vigente."""
    em = em if em is not None else matriz.agora()
    p = validar_envio(envi, modelo=modelo, em=em)
    j = matriz.janela_virada(_doc(modelo), em)
    if j is not None and j.outro.id != p.id:
        try:
            validar_envio(envi, modelo=modelo, pacote=j.outro.id)
        except (ErroArtefatoAusente, FileNotFoundError) as exc:
            aviso = f"Janela de virada {p.id}/{j.outro.id}: XSD do {j.outro.id} ausente, validado só no {p.id} ({exc})"
            log.warning(aviso)
            if avisos is not None:
                avisos.append(aviso)
        except ErroSchema as exc:
            base = (f"Janela de virada {p.id}/{j.outro.id} ({matriz.dia_de(em):%d/%m/%Y}, janela no fuso {j.fuso}): o "
                    f"XML passa no {p.id}, vigente na transmissão, mas não no {j.outro.id}.")
            if j.estrita:
                raise ErroJanelaVirada(f"{base} Virada estrita: não foi transmitido. {exc}", exc.erros) from exc
            aviso = f"{base} Virada não estrita: segue no {p.id}; aviso registrado. {exc}"
            log.warning(aviso)
            if avisos is not None:
                avisos.append(aviso)
    return p


def validar_proc(proc, *, modelo: int = 55, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    return xsd.validar(proc, _doc(modelo), "proc", em=em, pacote=pacote)
