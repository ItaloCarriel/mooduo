"""Validação local do CT-e contra o XSD oficial do pacote vigente (antes de qualquer envio)."""

from __future__ import annotations

import datetime as dt

from lxml import etree

from ..nucleo import xsd
from ..nucleo.erros import ErroSchema
from ..nucleo.matriz import Pacote, pacote_vigente


def validar_cte(cte, *, em: dt.date | None = None) -> Pacote:
    """``CTe`` já assinado (a Signature é obrigatória no XSD)."""
    return xsd.validar(cte, "cte", "cte", em=em)


def validar_proc(proc, *, em: dt.date | None = None) -> Pacote:
    return xsd.validar(proc, "cte", "proc", em=em)


def validar_evento(evento, *, em: dt.date | None = None) -> Pacote:
    return xsd.validar(evento, "cte", "evento", em=em)


def validar_det_evento(det_filho, papel: str, *, em: dt.date | None = None) -> Pacote:
    """``detEvento`` é ``xs:any`` (skip) no envelope: o conteúdo é validado no XSD próprio do evento."""
    p = pacote_vigente("cte", em)
    schema = xsd._schema(str(xsd.arquivo_xsd(p, papel, assinado=False)))
    if not schema.validate(etree.fromstring(etree.tostring(det_filho))):
        erros = [(e.line, e.message) for e in schema.error_log]
        raise ErroSchema(f"{p.rotulo}: o evento não passou no XSD oficial {p.id} ({len(erros)} problema(s)): "
                         f"{erros[0][1]}", erros)
    return p
