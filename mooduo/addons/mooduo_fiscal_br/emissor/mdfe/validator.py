"""Validação local do MDF-e contra o XSD oficial do pacote vigente (antes de qualquer envio)."""

from __future__ import annotations

import datetime as dt

from lxml import etree

from ..nucleo import xsd
from ..nucleo.erros import ErroSchema
from ..nucleo.matriz import Pacote, pacote_vigente


def validar_mdfe(mdfe, *, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    """``MDFe`` já assinado (a Signature é obrigatória no XSD). Levanta ``ErroSchema`` com linha e mensagem."""
    return xsd.validar(mdfe, "mdfe", "mdfe", em=em, pacote=pacote)


def validar_proc(proc, *, em: dt.date | None = None, pacote: str | None = None) -> Pacote:
    return xsd.validar(proc, "mdfe", "proc", em=em, pacote=pacote)


def validar_evento(evento, *, em: dt.date | None = None) -> Pacote:
    return xsd.validar(evento, "mdfe", "evento", em=em)


def validar_det_evento(det_filho, papel: str, *, em: dt.date | None = None) -> Pacote:
    """No envelope ``detEvento`` é ``xs:any`` (skip): o conteúdo específico (``evCancMDFe``, ``evEncMDFe``...) é
    validado no seu próprio XSD oficial, que é o único lugar onde as regras desse evento existem."""
    p = pacote_vigente("mdfe", em)
    arquivo = xsd.arquivo_xsd(p, papel, assinado=False)
    schema = xsd._schema(str(arquivo))
    raiz = etree.fromstring(etree.tostring(det_filho))
    if not schema.validate(raiz):
        erros = [(e.line, e.message) for e in schema.error_log]
        raise ErroSchema(f"{p.rotulo}: o evento não passou no XSD oficial {p.id} ({len(erros)} problema(s)): "
                         f"{erros[0][1]}", erros)
    return p
