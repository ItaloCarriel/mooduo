"""Eventos da NF-e/NFC-e: cancelamento (110111), carta de correção (110110) e inutilização de numeração.

Cada evento é montado, assinado (``infEvento``/``infInut`` por ``Id``), validado no XSD oficial do seu pacote
(``evento_cancelamento/``, ``evento_cce/``, ``inutNFe``) e só então enviado. O texto fixo das condições de uso da
CC-e é LIDO do XSD oficial, nunca digitado aqui.

Cancelar é um ato com efeito fiscal e prazo legal: a função exige ``confirmado=True`` (decisão de quem chama).
"""

from __future__ import annotations

import datetime as dt
from functools import lru_cache

from lxml import etree

from ..nucleo import assinatura, xsd
from ..nucleo.erros import ErroConfiguracao, ErroRejeicao
from ..nucleo.matriz import pacote_vigente
from ..nucleo.transporte import ClienteSoap
from . import builder
from .transmitter import _chamar, _q

NS = builder.NS
EVENTO_REGISTRADO = {135, 136, 155}      # registrado / registrado sem vinculação / cancelamento fora do prazo
# Cancelamento: só 135 e 155 (fora do prazo). O 136 ("registrado, mas não vinculado") não conta como cancelamento:
# sobe como rejeição e a nota continua autorizada até nova tentativa ou consulta (spec do Fiscal §8, [NC]).
CANCELAMENTO_REGISTRADO = {135, 155}
INUT_HOMOLOGADA = {102}


def _doc(modelo: int) -> str:
    return "nfce" if int(modelo) == 65 else "nfe"


def _el(pai, nome, texto=None, **at):
    return builder._el(pai, nome, texto, **at)


def _agora() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


@lru_cache(maxsize=4)
def texto_condicoes_de_uso(arquivo: str) -> str:
    """O texto fixo (1a enumeração) de ``xCondUso`` no XSD oficial da CC-e."""
    arvore = etree.parse(arquivo)
    X = "{http://www.w3.org/2001/XMLSchema}"
    for e in arvore.iter(X + "element"):
        if e.get("name") == "xCondUso":
            v = [x.get("value") for x in e.iter(X + "enumeration")]
            if v:
                return v[0]      # a 1a é a versão com acentos; a 2a é a mesma sem acentos
    raise ErroConfiguracao("não achei o texto de xCondUso no XSD oficial da CC-e")


def _infevento(pai, ambiente, cnpj, chave, tp_evento, seq, desc_det_builder, cuf_autor: str):
    inf = _el(pai, "infEvento", Id=f"ID{tp_evento}{chave}{int(seq):02d}")
    _el(inf, "cOrgao", chave[:2])
    _el(inf, "tpAmb", ambiente)
    _el(inf, "CNPJ", cnpj) if len(cnpj) == 14 else _el(inf, "CPF", cnpj)
    _el(inf, "chNFe", chave)
    _el(inf, "dhEvento", _agora())
    _el(inf, "tpEvento", tp_evento)
    _el(inf, "nSeqEvento", int(seq))
    _el(inf, "verEvento", "1.00")
    det = _el(inf, "detEvento", versao="1.00")
    desc_det_builder(det)
    return inf


def montar_cancelamento(ambiente, cnpj, chave, protocolo, justificativa, *, id_lote="1"):
    just = justificativa.strip()
    if not 15 <= len(just) <= 255:
        raise ValueError("a justificativa do cancelamento precisa ter de 15 a 255 caracteres")
    env = etree.Element(f"{{{NS}}}envEvento", nsmap={None: NS}, versao="1.00")
    _el(env, "idLote", id_lote)
    ev = _el(env, "evento", versao="1.00")

    def det(d):
        _el(d, "descEvento", "Cancelamento")
        _el(d, "nProt", protocolo)
        _el(d, "xJust", just)

    inf = _infevento(ev, ambiente, cnpj, chave, "110111", 1, det, chave[:2])
    return env, ev, inf.get("Id")


def montar_cancelamento_substituicao(ambiente, cnpj, chave, protocolo, justificativa, chave_substituta, *, id_lote="1"):
    """Evento 110112 (cancelamento por substituição da NFC-e): cancela ``chave`` (a normal sem retorno que foi autorizada)
    em favor da NFC-e de contingência ``chave_substituta`` (``chNFeRef``). XSD oficial ``evento_substituicao/``."""
    just = justificativa.strip()
    if not 15 <= len(just) <= 255:
        raise ValueError("a justificativa do cancelamento por substituição precisa ter de 15 a 255 caracteres")
    env = etree.Element(f"{{{NS}}}envEvento", nsmap={None: NS}, versao="1.00")
    _el(env, "idLote", id_lote)
    ev = _el(env, "evento", versao="1.00")

    def det(d):
        _el(d, "descEvento", "Cancelamento por substituicao")
        _el(d, "cOrgaoAutor", chave[:2])
        _el(d, "tpAutor", "1")
        _el(d, "verAplic", "Mooduo")
        _el(d, "nProt", protocolo)
        _el(d, "xJust", just)
        _el(d, "chNFeRef", chave_substituta)

    inf = _infevento(ev, ambiente, cnpj, chave, "110112", 1, det, chave[:2])
    return env, ev, inf.get("Id")


def montar_cce(ambiente, cnpj, chave, correcao, seq, *, modelo=55, id_lote="1", em=None):
    corr = correcao.strip()
    if not 15 <= len(corr) <= 1000:
        raise ValueError("a correção precisa ter de 15 a 1000 caracteres")
    p = pacote_vigente(_doc(modelo), em)
    cond = texto_condicoes_de_uso(str(p.pasta / "evento_cce" / "leiauteCCe_v1.00.xsd"))
    env = etree.Element(f"{{{NS}}}envEvento", nsmap={None: NS}, versao="1.00")
    _el(env, "idLote", id_lote)
    ev = _el(env, "evento", versao="1.00")

    def det(d):
        _el(d, "descEvento", "Carta de Correção")
        _el(d, "xCorrecao", corr)
        _el(d, "xCondUso", cond)

    inf = _infevento(ev, ambiente, cnpj, chave, "110110", seq, det, chave[:2])
    return env, ev, inf.get("Id")


def montar_inutilizacao(ambiente, uf, ano, cnpj, modelo, serie, ini, fim, justificativa):
    just = justificativa.strip()
    if not 15 <= len(just) <= 255:
        raise ValueError("a justificativa da inutilização precisa ter de 15 a 255 caracteres")
    if ini > fim:
        raise ValueError("faixa invertida: número inicial maior que o final")
    cuf = builder.CODIGO_UF[uf]
    inut = etree.Element(f"{{{NS}}}inutNFe", nsmap={None: NS}, versao="4.00")
    ident = f"ID{cuf:02d}{ano % 100:02d}{cnpj}{modelo:02d}{serie:03d}{ini:09d}{fim:09d}"
    inf = _el(inut, "infInut", Id=ident)
    _el(inf, "tpAmb", ambiente)
    _el(inf, "xServ", "INUTILIZAR")
    _el(inf, "cUF", f"{cuf:02d}")
    _el(inf, "ano", f"{ano % 100:02d}")
    _el(inf, "CNPJ", cnpj)
    _el(inf, "mod", modelo)
    _el(inf, "serie", serie)
    _el(inf, "nNFIni", ini)
    _el(inf, "nNFFin", fim)
    _el(inf, "xJust", just)
    return inut, ident


def _enviar_evento(soap, doc, uf, ambiente, env, ev, id_evento, assinador, papel, *, em, autorizador, chave, seq_aceitos):
    p = pacote_vigente(doc, em)
    assinatura.assinar(env, id_referencia=id_evento, assinador=assinador, algoritmo=p.algoritmo_assinatura, local=ev)
    xsd.validar(env, doc, papel, em=em)                                   # XSD oficial antes da rede
    r = _chamar(soap, doc, uf, "evento", ambiente, env, autorizador=autorizador)
    ret = r.corpo.xpath(".//*[local-name()='retEvento']")
    alvo = ret[0] if ret else r.corpo
    cstat = int(_q(alvo, "cStat") or 0)
    motivo = _q(alvo, "xMotivo") or ""
    if cstat not in seq_aceitos:
        raise ErroRejeicao(cstat, motivo, etree.tostring(r.corpo, encoding="unicode"))
    return cstat, motivo, _q(alvo, "nProt") or "", (montar_proc_evento(ev, ret[0]) if ret else etree.tostring(env))


def montar_proc_evento(ev, ret) -> bytes:
    """``procEventoNFe`` (evento assinado + ``retEvento``), o que vale como prova do evento: guarda o ``dhRegEvento``."""
    import copy

    proc = etree.Element(f"{{{NS}}}procEventoNFe", nsmap={None: NS}, versao="1.00")
    proc.append(copy.deepcopy(ev))
    proc.append(copy.deepcopy(ret))
    return etree.tostring(proc)


def cancelar(soap: ClienteSoap, assinador, *, modelo, uf, ambiente, cnpj, chave, protocolo, justificativa,
             confirmado: bool = False, em=None, autorizador=None):
    """Cancela uma NF-e/NFC-e autorizada. ``confirmado=True`` registra que o responsável decidiu cancelar."""
    if not confirmado:
        raise ErroConfiguracao("cancelamento é irreversível: passe confirmado=True após a decisão do responsável.")
    env, ev, ident = montar_cancelamento(ambiente, cnpj, chave, protocolo, justificativa)
    return _enviar_evento(soap, _doc(modelo), uf, ambiente, env, ev, ident, assinador, "evento_cancelamento", em=em,
                          autorizador=autorizador, chave=chave, seq_aceitos=CANCELAMENTO_REGISTRADO)


def cancelar_por_substituicao(soap: ClienteSoap, assinador, *, uf, ambiente, cnpj, chave, protocolo, chave_substituta,
                              justificativa, confirmado: bool = False, em=None, autorizador=None):
    """Cancela a NFC-e normal ``chave`` por substituição pela NFC-e de contingência ``chave_substituta`` (110112)."""
    if not confirmado:
        raise ErroConfiguracao("cancelamento é irreversível: passe confirmado=True após a decisão do responsável.")
    env, ev, ident = montar_cancelamento_substituicao(ambiente, cnpj, chave, protocolo, justificativa, chave_substituta)
    return _enviar_evento(soap, "nfce", uf, ambiente, env, ev, ident, assinador, "evento_substituicao", em=em,
                          autorizador=autorizador, chave=chave, seq_aceitos=EVENTO_REGISTRADO)


def carta_correcao(soap: ClienteSoap, assinador, *, modelo, uf, ambiente, cnpj, chave, correcao, seq=1, em=None,
                   autorizador=None):
    env, ev, ident = montar_cce(ambiente, cnpj, chave, correcao, seq, modelo=modelo, em=em)
    return _enviar_evento(soap, _doc(modelo), uf, ambiente, env, ev, ident, assinador, "evento_cce", em=em,
                          autorizador=autorizador, chave=chave, seq_aceitos={135, 136})


def inutilizar(soap: ClienteSoap, assinador, *, modelo, uf, ambiente, ano, cnpj, serie, ini, fim, justificativa,
               em=None, autorizador=None):
    doc = _doc(modelo)
    inut, ident = montar_inutilizacao(ambiente, uf, ano, cnpj, modelo, serie, ini, fim, justificativa)
    p = pacote_vigente(doc, em)
    assinatura.assinar(inut, id_referencia=ident, assinador=assinador, algoritmo=p.algoritmo_assinatura)
    xsd.validar(inut, doc, "inutilizacao", em=em)
    r = _chamar(soap, doc, uf, "inutilizacao", ambiente, inut, autorizador=autorizador)
    cstat = int(_q(r.corpo, "cStat") or 0)
    motivo = _q(r.corpo, "xMotivo") or ""
    if cstat not in INUT_HOMOLOGADA:
        raise ErroRejeicao(cstat, motivo, etree.tostring(r.corpo, encoding="unicode"))
    return cstat, motivo, _q(r.corpo, "nProt") or ""


# --------------------------------------------------------------------------- NFC-e: QR Code
def qrcode_nfce(chave: str, ambiente: int, id_token: str, csc: str, url_consulta: str, *, offline: bool = False,
                dh_emi: str = "", v_nf: str = "", dig_val: str = "", cpf_dest: str = "") -> str:
    """QR Code versão 2 da NFC-e (Manual do DANFE NFC-e e QR Code v5.0, itens 4.2.2, 4.3.2 e 4.4.2).

    Online: ``chave|2|tpAmb|idCSC``. Offline/contingência: ``chave|2|tpAmb|dia|vNF|digVal|idCSC``, em que ``dia`` são
    os 2 dígitos do dia de ``dhEmi`` e ``digVal`` é o DigestValue da assinatura (texto Base64) convertido para
    hexadecimal **minúsculo**, como no exemplo do manual. Não há CPF/CNPJ do destinatário no QR v2 (a alínea "c" do
    AS 19/16 foi revogada pelo AS 13/2019): ``cpf_dest`` é aceito só por compatibilidade e é ignorado.
    Hash: SHA-1 de ``parâmetros + CSC``, em hexadecimal.

    ``url_consulta`` (QR Code/consulta por chave) é POR UF e vem do cadastro oficial: não há tabela aqui."""
    import hashlib

    del cpf_dest                                                 # fora do QR v2 (manual v5.0, tabela 3)
    if not (url_consulta and csc and id_token):
        raise ErroConfiguracao("NFC-e exige URL do QR Code da UF, CSC e idToken (credenciamento na SEFAZ).")
    token = str(int(id_token))                                   # idToken sem zeros à esquerda
    if offline:
        dia = dh_emi[8:10]
        dv = dig_val.encode().hex()                              # minúsculo: o hash do exemplo do manual só fecha assim
        base = "|".join([chave, "2", str(ambiente), dia, v_nf, dv, token])
    else:
        base = "|".join([chave, "2", str(ambiente), token])
    h = hashlib.sha1((base + csc).encode()).hexdigest().upper()      # noqa: S324 — exigido pelo MOC
    return f"{url_consulta}?p={base}|{h}"


def inf_nfe_supl(nfe, qrcode: str, url_chave: str):
    """Acrescenta ``infNFeSupl`` (qrCode + urlChave) à NFC-e, ANTES da Signature."""
    supl = etree.Element(f"{{{NS}}}infNFeSupl")
    _el(supl, "qrCode").text = etree.CDATA(qrcode)
    _el(supl, "urlChave", url_chave)
    inf = nfe.find(f"{{{NS}}}infNFe")
    inf.addnext(supl)
    return supl
