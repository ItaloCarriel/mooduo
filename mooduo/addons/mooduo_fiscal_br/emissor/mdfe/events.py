"""Eventos do MDF-e: cancelamento (110111), encerramento (110112) e inclusão de condutor (110114).

Cada evento é montado, assinado (``infEvento`` por ``Id``), validado no XSD oficial (o envelope e o conteúdo do
``detEvento``, que no envelope é ``xs:any``) e só então enviado. O ``eventoMDFe`` vai direto na mensagem (não há
``envEvento`` nem lote).

Encerrar e cancelar têm efeito fiscal e prazo legal: as funções exigem ``confirmado=True`` (decisão de quem chama).
Prazos e condições (cancelamento até 24 h e sem documento em circulação; encerramento até 30 dias; inclusão de
condutor só durante a viagem) são regras da SEFAZ: se descumpridas, ela rejeita e o código volta em ``ErroRejeicao``.
"""

from __future__ import annotations

import datetime as dt

from lxml import etree

from ..nucleo import assinatura
from ..nucleo.erros import ErroConfiguracao, ErroRejeicao
from ..nucleo.matriz import pacote_vigente
from ..nucleo.transporte import ClienteSoap
from . import builder, validator
from .transmitter import _chamar, _q

NS = builder.NS
EVENTO_REGISTRADO = {135, 136}       # registrado e vinculado / registrado sem vinculação
CANCELAMENTO_REGISTRADO = {135, 155}  # 155 = cancelamento fora do prazo (spec 6a)
TP_CANCELAMENTO, TP_ENCERRAMENTO, TP_INCLUSAO_CONDUTOR = "110111", "110112", "110114"


def _el(pai, nome, texto=None, **at):
    return builder._el(pai, nome, texto, **at)


def _agora() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def _evento(ambiente: int, documento: str, chave: str, tp_evento: str, seq: int, det_builder):
    ev = etree.Element(f"{{{NS}}}eventoMDFe", nsmap={None: NS}, versao=builder.VERSAO)
    ident = f"ID{tp_evento}{chave}{int(seq):02d}"
    inf = _el(ev, "infEvento", Id=ident)
    _el(inf, "cOrgao", chave[:2])
    _el(inf, "tpAmb", ambiente)
    doc = "".join(c for c in documento if c.isdigit())
    _el(inf, "CNPJ" if len(doc) == 14 else "CPF", doc)
    _el(inf, "chMDFe", chave)
    _el(inf, "dhEvento", _agora())
    _el(inf, "tpEvento", tp_evento)
    _el(inf, "nSeqEvento", int(seq))
    det = _el(inf, "detEvento", versaoEvento=builder.VERSAO)
    det_builder(det)
    return ev, ident


def montar_cancelamento(ambiente, documento, chave, protocolo, justificativa):
    just = " ".join(justificativa.split())
    if not 15 <= len(just) <= 255:
        raise ValueError("a justificativa do cancelamento precisa ter de 15 a 255 caracteres")

    def det(d):
        c = _el(d, "evCancMDFe")
        _el(c, "descEvento", "Cancelamento")
        _el(c, "nProt", protocolo)
        _el(c, "xJust", just)

    return _evento(ambiente, documento, chave, TP_CANCELAMENTO, 1, det)


def montar_encerramento(ambiente, documento, chave, protocolo, data: dt.date, cod_municipio: str, *, por_terceiro=False):
    def det(d):
        c = _el(d, "evEncMDFe")
        _el(c, "descEvento", "Encerramento")
        _el(c, "nProt", protocolo)
        _el(c, "dtEnc", data.isoformat())
        _el(c, "cUF", str(cod_municipio)[:2])
        _el(c, "cMun", cod_municipio)
        if por_terceiro:
            _el(c, "indEncPorTerceiro", "1")

    return _evento(ambiente, documento, chave, TP_ENCERRAMENTO, 1, det)


def montar_inclusao_condutor(ambiente, documento, chave, nome, cpf, seq):
    def det(d):
        c = _el(d, "evIncCondutorMDFe")
        _el(c, "descEvento", "Inclusao Condutor")
        co = _el(c, "condutor")
        _el(co, "xNome", " ".join(nome.split())[:60])
        _el(co, "CPF", "".join(x for x in cpf if x.isdigit()))

    return _evento(ambiente, documento, chave, TP_INCLUSAO_CONDUTOR, seq, det)


def _enviar(soap: ClienteSoap, assinador, ev, ident, papel_det, ambiente, *, em, aceitos=EVENTO_REGISTRADO):
    p = pacote_vigente("mdfe", em)
    det = ev.find(f".//{{{NS}}}detEvento")
    validator.validar_det_evento(det[0], papel_det, em=em)             # regras do próprio evento
    assinatura.assinar(ev, id_referencia=ident, assinador=assinador, algoritmo=p.algoritmo_assinatura)
    validator.validar_evento(ev, em=em)                                # envelope + assinatura, antes da rede
    resp, ret = _chamar(soap, ambiente, "evento", ev)
    alvo = ret.xpath(".//*[local-name()='infEvento']")
    alvo = alvo[0] if alvo else ret
    cstat = int(_q(alvo, "cStat") or 0)
    motivo = _q(alvo, "xMotivo") or ""
    if cstat not in aceitos:
        raise ErroRejeicao(cstat, motivo, etree.tostring(ret, encoding="unicode"))
    return cstat, motivo, _q(alvo, "nProt") or "", montar_proc_evento(ev, ret)


def montar_proc_evento(ev, ret) -> bytes:
    """``procEventoMDFe`` (evento + retorno): guarda o ``dhRegEvento``."""
    import copy

    from . import builder

    proc = etree.Element(f"{{{NS}}}procEventoMDFe", nsmap={None: NS}, versao=builder.VERSAO)
    proc.append(copy.deepcopy(ev))
    ret_ev = ret.xpath(".//*[local-name()='retEventoMDFe']") or ret.xpath(".//*[local-name()='retEvento']")
    proc.append(copy.deepcopy(ret_ev[0] if ret_ev else ret))
    return etree.tostring(proc)


def cancelar(soap: ClienteSoap, assinador, *, ambiente, documento, chave, protocolo, justificativa,
             confirmado: bool = False, em=None):
    if not confirmado:
        raise ErroConfiguracao("cancelamento é irreversível: passe confirmado=True após a decisão do responsável.")
    ev, ident = montar_cancelamento(ambiente, documento, chave, protocolo, justificativa)
    return _enviar(soap, assinador, ev, ident, "ev_cancelamento", ambiente, em=em, aceitos=CANCELAMENTO_REGISTRADO)


def encerrar(soap: ClienteSoap, assinador, *, ambiente, documento, chave, protocolo, data, cod_municipio,
             por_terceiro=False, confirmado: bool = False, em=None):
    if not confirmado:
        raise ErroConfiguracao("o encerramento é definitivo: passe confirmado=True após a decisão do responsável.")
    ev, ident = montar_encerramento(ambiente, documento, chave, protocolo, data, cod_municipio, por_terceiro=por_terceiro)
    return _enviar(soap, assinador, ev, ident, "ev_encerramento", ambiente, em=em)


def incluir_condutor(soap: ClienteSoap, assinador, *, ambiente, documento, chave, nome, cpf, seq=1, em=None):
    ev, ident = montar_inclusao_condutor(ambiente, documento, chave, nome, cpf, seq)
    return _enviar(soap, assinador, ev, ident, "ev_inclusao_condutor", ambiente, em=em)
