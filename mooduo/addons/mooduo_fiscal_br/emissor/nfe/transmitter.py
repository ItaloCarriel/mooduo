"""Assinatura, envio e retorno da NF-e/NFC-e 4.00 (SOAP 1.2 + mTLS), com idempotência pela chave de acesso.

Fluxo de :func:`emitir` (síncrono, ``indSinc=1``):

    montar → assinar → validar no XSD oficial → (já existe na SEFAZ? consulta a chave) → enviar → interpretar
    cStat → montar o procNFe e validá-lo → guardar.

Regras de segurança:
* Nada vai à rede se a validação local falhar (``ErroSchema``).
* Antes de enviar, e sempre que a SEFAZ responder duplicidade (204), a NF-e é CONSULTADA pela chave: se já
  foi autorizada, o resultado é adotado em vez de reenviar. Falha de rede é repetida com os mesmos bytes.
* Rejeição (cStat que não é 100/110/150/301/302/303) levanta ``ErroRejeicao`` e fica registrada com código e
  motivo; nunca é repetida sozinha.
* Produção só com ``ambiente=1`` explícito na nota E ``permitir_producao=True`` aqui.

Pacote XSD: o vigente no MOMENTO DA TRANSMISSÃO (``em``; o serviço passa ``matriz.momento_transmissao(env)``, no
fuso da empresa), nunca o do dhEmi. Contingência transmitida depois valida no pacote da transmissão; se ele recusar,
a nota fica pendente (situação mantida, motivo explícito), sem alterar o dhEmi nem remontar o XML. Na janela de
virada (fuso da empresa ou de Brasília) o XML é validado também no outro pacote (``validator.validar_transmissao``):
recusa bloqueia só se a virada é estrita (``janela_estrita``); senão vira tentativa ``aviso_virada``. Recusa
estrita na emissão normal grava a nota como ``rejeitada`` (cStat 0, motivo explícito) e a tentativa ``validacao``.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Protocol

from lxml import etree

from ..nucleo import assinatura, roteamento, xsd
from ..nucleo import matriz as _matriz
from ..nucleo.erros import ErroConfiguracao, ErroJanelaVirada, ErroRejeicao, ErroSchema
from ..nucleo.matriz import pacote_vigente
from ..nucleo.transporte import ClienteSoap
from . import builder, validator

log = logging.getLogger("mooduo.fiscal")

NS = builder.NS
WSDL = "http://www.portalfiscal.inf.br/nfe/wsdl/"
SERVICOS = {   # serviço -> (nome do WSDL, operação)
    "autorizacao": "NFeAutorizacao4", "retautorizacao": "NFeRetAutorizacao4", "consulta": "NFeConsultaProtocolo4",
    "status": "NFeStatusServico4", "evento": "NFeRecepcaoEvento4", "inutilizacao": "NFeInutilizacao4",
}
OPERACAO = {"autorizacao": "nfeAutorizacaoLote", "retautorizacao": "nfeRetAutorizacaoLote", "consulta": "nfeConsultaNF",
            "status": "nfeStatusServicoNF", "evento": "nfeRecepcaoEventoNF", "inutilizacao": "nfeInutilizacaoNF"}
AUTORIZADA = {100, 150}
DENEGADA = {110, 301, 302, 303}
DUPLICIDADE = {204}
LOTE_PROCESSADO = 104


class Repositorio(Protocol):
    """Onde ficam documentos e tentativas (implementado sobre o banco na fase de persistência)."""

    def buscar(self, chave: str) -> dict | None: ...
    def gravar(self, chave: str, **campos) -> None: ...
    def registrar_tentativa(self, chave: str, etapa: str, **campos) -> None: ...


class RepositorioMemoria:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.tentativas: list[dict] = []

    def buscar(self, chave):
        return self.docs.get(chave)

    def gravar(self, chave, **campos):
        self.docs.setdefault(chave, {}).update(campos)

    def registrar_tentativa(self, chave, etapa, **campos):
        self.tentativas.append({"chave": chave, "etapa": etapa, **campos})


@dataclass
class Resultado:
    chave: str
    situacao: str                # autorizada | denegada
    cstat: int
    motivo: str
    protocolo: str = ""
    xml_autorizado: bytes = b""  # procNFe
    adotado_da_consulta: bool = False
    tentativas_http: int = 1


def _q(e, caminho: str) -> str | None:
    r = e.xpath(f".//*[local-name()='{caminho}']")
    return (r[0].text or "").strip() if r else None


def assinar_nfe(nfe, assinador: assinatura.Assinador, *, modelo: int = 55, em: dt.date | dt.datetime | None = None) -> None:
    p = pacote_vigente("nfce" if modelo == 65 else "nfe", em)
    inf = nfe.find(f"{{{NS}}}infNFe")
    assinatura.assinar(nfe, id_referencia=inf.get("Id"), assinador=assinador, algoritmo=p.algoritmo_assinatura)


def montar_envio(nfe, *, id_lote: str, sincrono: bool = True):
    envi = etree.Element(f"{{{NS}}}enviNFe", nsmap={None: NS}, versao="4.00")
    etree.SubElement(envi, f"{{{NS}}}idLote").text = str(id_lote)[:15]
    etree.SubElement(envi, f"{{{NS}}}indSinc").text = "1" if sincrono else "0"
    envi.append(etree.fromstring(etree.tostring(nfe)))
    return envi


def montar_proc(nfe, prot) -> bytes:
    """``nfeProc`` = NFe assinada + protNFe de autorização (o XML que vale como documento autorizado)."""
    proc = etree.Element(f"{{{NS}}}nfeProc", nsmap={None: NS}, versao="4.00")
    proc.append(etree.fromstring(etree.tostring(nfe)))
    proc.append(etree.fromstring(etree.tostring(prot)))
    return etree.tostring(proc, xml_declaration=True, encoding="UTF-8")


def _chamar(soap: ClienteSoap, doc: str, uf: str, servico: str, ambiente: int, corpo: etree._Element, *,
            autorizador: str | None = None):
    dest = roteamento.destino(doc, uf, servico, ambiente, autorizador=autorizador)
    wsdl = SERVICOS[servico]
    r = soap.chamar(dest.url, WSDL + wsdl, "nfeDadosMsg", etree.tostring(corpo, encoding="unicode"),
                    acao=f"{WSDL}{wsdl}/{OPERACAO[servico]}")
    return r


def consultar_chave(soap: ClienteSoap, nf: builder.NotaFiscal, chave: str, **kw):
    cons = etree.Element(f"{{{NS}}}consSitNFe", nsmap={None: NS}, versao="4.00")
    etree.SubElement(cons, f"{{{NS}}}tpAmb").text = str(nf.ambiente)
    etree.SubElement(cons, f"{{{NS}}}xServ").text = "CONSULTAR"
    etree.SubElement(cons, f"{{{NS}}}chNFe").text = chave
    doc = "nfce" if nf.modelo == 65 else "nfe"
    xsd.validar(cons, doc, "consulta_situacao")
    return _chamar(soap, doc, nf.emitente.endereco.uf, "consulta", nf.ambiente, cons, **kw)


def _interpretar_protocolo(prot, chave: str):
    cstat = int(_q(prot, "cStat") or 0)
    motivo = _q(prot, "xMotivo") or ""
    if _q(prot, "chNFe") not in (None, chave):
        raise ErroRejeicao(cstat, "o protocolo devolvido é de outra chave de acesso", motivo)
    return cstat, motivo, _q(prot, "nProt") or ""


def _quando(em) -> str:
    return em.strftime("%d/%m/%Y %H:%M") if isinstance(em, dt.datetime) else f"{em:%d/%m/%Y}"


def _registrar_avisos(repo: Repositorio, chave: str, avisos: list[str]) -> None:
    """Aviso da janela de virada não estrita: a nota seguiu, mas fica a tentativa com o motivo (para a Fiscal ver)."""
    for aviso in avisos:
        repo.registrar_tentativa(chave, "aviso_virada", cstat=0, motivo=aviso[:255], http=0)


def emitir(nf: builder.NotaFiscal, assinador: assinatura.Assinador, soap: ClienteSoap, repo: Repositorio, *,
           permitir_producao: bool = False, id_lote: str | None = None, autorizador: str | None = None,
           em: dt.date | dt.datetime | None = None, csc: str = "", id_token: str = "", url_qr: str = "",
           url_chave: str = "") -> Resultado:
    if nf.ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("emissão em PRODUÇÃO bloqueada: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    em = em if em is not None else _matriz.agora()      # momento da transmissão (escolhe o pacote XSD)
    doc = "nfce" if nf.modelo == 65 else "nfe"
    nfe, chave = builder.montar(nf)
    if nf.modelo == 65:
        from . import events
        events.inf_nfe_supl(nfe, events.qrcode_nfce(chave, nf.ambiente, id_token, csc, url_qr), url_chave)
    anterior = repo.buscar(chave)
    if anterior and anterior.get("situacao") in ("autorizada", "denegada"):
        return Resultado(chave, anterior["situacao"], anterior["cstat"], anterior["motivo"], anterior.get("protocolo", ""),
                         anterior.get("xml_autorizado", b""), adotado_da_consulta=True)
    assinar_nfe(nfe, assinador, modelo=nf.modelo, em=em)
    envi = montar_envio(nfe, id_lote=id_lote or dt.datetime.now().strftime("%Y%m%d%H%M%S"))
    avisos: list[str] = []
    try:
        pacote = validator.validar_transmissao(envi, modelo=nf.modelo, em=em, avisos=avisos)  # sem rede se recusar
    except ErroJanelaVirada as exc:
        # recusa na janela de virada (estrita): nada foi à SEFAZ; fica registrado o motivo e a tentativa
        motivo = f"Recusada na validação local, não enviada à SEFAZ ({_quando(em)}). {exc}"
        repo.gravar(chave, situacao="rejeitada", cstat=0, motivo=motivo[:255], xml_assinado=etree.tostring(nfe),
                    ambiente=nf.ambiente, modelo=nf.modelo, serie=nf.serie, numero=nf.numero, tp_emis=nf.tp_emis,
                    pacote_xsd=pacote_vigente(doc, em).id)
        repo.registrar_tentativa(chave, "validacao", cstat=0, motivo=motivo[:255], http=0)
        raise
    repo.gravar(chave, situacao="assinada", xml_assinado=etree.tostring(nfe), ambiente=nf.ambiente, modelo=nf.modelo,
                serie=nf.serie, numero=nf.numero, tp_emis=nf.tp_emis, pacote_xsd=pacote.id)
    _registrar_avisos(repo, chave, avisos)

    resp = _chamar(soap, doc, nf.emitente.endereco.uf, "autorizacao", nf.ambiente, envi, autorizador=autorizador)
    return _concluir(nfe, chave, resp, repo, soap, nf, autorizador=autorizador, em=em)


def emitir_contingencia(nf: builder.NotaFiscal, assinador: assinatura.Assinador, repo: Repositorio, *,
                        permitir_producao: bool = False, em: dt.date | dt.datetime | None = None, csc: str = "",
                        id_token: str = "", url_qr: str = "", url_chave: str = "") -> Resultado:
    """NFC-e offline (tpEmis 9): assina, grava o QR de contingência e NÃO chama a SEFAZ.

    A autorização fica para :func:`autorizar_xml`, com o mesmo XML, quando a conexão voltar.
    """
    if nf.modelo != 65 or nf.tp_emis != 9:
        raise ErroConfiguracao("contingência offline é a NFC-e com tpEmis 9")
    if nf.ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("emissão em PRODUÇÃO bloqueada: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    from . import events

    nfe, chave = builder.montar(nf)
    anterior = repo.buscar(chave)
    if anterior and anterior.get("situacao") in ("autorizada", "denegada", "contingencia"):
        return Resultado(chave, anterior["situacao"], anterior.get("cstat") or 0, anterior.get("motivo") or "",
                         anterior.get("protocolo", ""), anterior.get("xml_autorizado", b""), adotado_da_consulta=True)
    assinar_nfe(nfe, assinador, modelo=65, em=em)
    dig = nfe.xpath("string(//*[local-name()='DigestValue'])")
    dh = nfe.xpath("string(//*[local-name()='dhEmi'])")
    vnf = nfe.xpath("string(//*[local-name()='vNF'])")
    events.inf_nfe_supl(nfe, events.qrcode_nfce(
        chave, nf.ambiente, id_token, csc, url_qr, offline=True, dh_emi=dh, v_nf=vnf, dig_val=dig), url_chave)
    pacote = validator.validar_nfe(nfe, modelo=65, em=em)
    xml = etree.tostring(nfe)
    repo.gravar(chave, situacao="contingencia", xml_assinado=xml, ambiente=nf.ambiente, modelo=65, serie=nf.serie,
                numero=nf.numero, tp_emis=9, pacote_xsd=pacote.id,
                motivo="NFC-e em contingência offline. Será autorizada quando a SEFAZ voltar.")
    return Resultado(chave, "contingencia", 0, "NFC-e em contingência offline. Será autorizada quando a SEFAZ voltar.",
                     "", xml)


def autorizar_xml(xml, soap: ClienteSoap, repo: Repositorio, *, uf: str, ambiente: int, modelo: int = 65,
                  permitir_producao: bool = False, em: dt.date | dt.datetime | None = None,
                  id_lote: str | None = None) -> Resultado:
    """Envia um XML já assinado (NFC-e em contingência) para autorização, sem montar de novo.

    Valida no pacote vigente em ``em`` (momento da TRANSMISSÃO, não o dhEmi). Se o XSD recusar, nada vai à rede: a
    nota continua pendente (mesma situação, motivo explícito), com o mesmo XML e o mesmo dhEmi."""
    if ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("emissão em PRODUÇÃO bloqueada: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    if isinstance(xml, str):
        xml = xml.encode()
    nfe = etree.fromstring(xml)
    chave = nfe.xpath("string(//*[local-name()='infNFe']/@Id)")[3:]
    anterior = repo.buscar(chave)
    if anterior and anterior.get("situacao") in ("autorizada", "denegada"):
        return Resultado(chave, anterior["situacao"], anterior["cstat"], anterior["motivo"], anterior.get("protocolo", ""),
                         anterior.get("xml_autorizado", b""), adotado_da_consulta=True)
    em = em if em is not None else _matriz.agora()      # momento da transmissão (escolhe o pacote XSD)
    doc = "nfce" if modelo == 65 else "nfe"
    envi = montar_envio(nfe, id_lote=id_lote or dt.datetime.now().strftime("%Y%m%d%H%M%S"))
    avisos: list[str] = []
    try:
        pacote = validator.validar_transmissao(envi, modelo=modelo, em=em, avisos=avisos)
    except ErroSchema as exc:
        motivo = (f"Pendente: o XML assinado não passou no pacote {pacote_vigente(doc, em).id}, vigente na "
                  f"transmissão ({_quando(em)}). Não foi enviado; dhEmi e XML não foram alterados. {exc}")
        repo.gravar(chave, situacao=(anterior or {}).get("situacao") or "contingencia", motivo=motivo[:255])
        repo.registrar_tentativa(chave, "validacao", cstat=0, motivo=motivo[:255], http=0)
        raise type(exc)(motivo, exc.erros) from exc        # ErroJanelaVirada continua ErroJanelaVirada
    repo.gravar(chave, pacote_xsd=pacote.id)          # rastreio: o pacote é o da transmissão
    _registrar_avisos(repo, chave, avisos)
    resp = _chamar(soap, doc, uf, "autorizacao", ambiente, envi)
    from types import SimpleNamespace

    nf = SimpleNamespace(ambiente=ambiente, modelo=modelo, emitente=SimpleNamespace(endereco=SimpleNamespace(uf=uf)))
    return _concluir(nfe, chave, resp, repo, soap, nf, autorizador=None, em=em)


def _concluir(nfe, chave, resp, repo, soap, nf, *, autorizador, em) -> Resultado:
    ret = resp.corpo
    cstat_lote = int(_q(ret, "cStat") or 0)
    repo.registrar_tentativa(chave, "autorizacao", cstat=cstat_lote, motivo=_q(ret, "xMotivo"), http=resp.tentativas)
    prot = ret.xpath(".//*[local-name()='protNFe']")
    if cstat_lote != LOTE_PROCESSADO or not prot:
        raise ErroRejeicao(cstat_lote, _q(ret, "xMotivo") or "sem motivo", etree.tostring(ret, encoding="unicode"))
    cstat, motivo, nprot = _interpretar_protocolo(prot[0], chave)
    adotado = False
    if cstat in DUPLICIDADE:                       # já recebida antes (ex.: o primeiro envio expirou)
        c = consultar_chave(soap, nf, chave, autorizador=autorizador)
        pc = c.corpo.xpath(".//*[local-name()='protNFe']")
        if pc:
            prot, adotado = pc, True
            cstat, motivo, nprot = _interpretar_protocolo(pc[0], chave)
    if cstat in AUTORIZADA or cstat in DENEGADA:
        xml = montar_proc(nfe, prot[0])
        validator.validar_proc(etree.fromstring(xml), modelo=nf.modelo, em=em)
        situacao = "autorizada" if cstat in AUTORIZADA else "denegada"
        repo.gravar(chave, situacao=situacao, cstat=cstat, motivo=motivo, protocolo=nprot, xml_autorizado=xml)
        return Resultado(chave, situacao, cstat, motivo, nprot, xml, adotado, resp.tentativas)
    repo.gravar(chave, situacao="rejeitada", cstat=cstat, motivo=motivo)
    raise ErroRejeicao(cstat, motivo, etree.tostring(prot[0], encoding="unicode"))


CANCELADA_NA_SEFAZ = {101, 151, 155}


def adotar_da_consulta(xml, soap: ClienteSoap, repo: Repositorio, *, uf: str, ambiente: int, modelo: int = 65,
                       em: dt.date | None = None, retorno: dict | None = None) -> Resultado | None:
    """Antes de (re)enviar um XML já assinado, consulta a chave na SEFAZ (``NfeConsultaProtocolo``).

    * já autorizada ou denegada (o retorno de uma tentativa anterior se perdeu): adota o protocolo, grava o procNFe e
      devolve o resultado, sem reenviar;
    * a SEFAZ não tem a nota (217 ou qualquer outro código sem protocolo): devolve ``None`` e o envio pode seguir;
    * cancelada na SEFAZ (101/151/155): ``ErroRejeicao``, porque alguém mexeu na nota por fora e o envio tem de parar.

    Falha de rede sobe como ``ErroTransporte`` (a nota continua na fila). ``retorno`` (dict) recebe o ``cstat`` da
    consulta: só o 217 prova que a SEFAZ não tem a nota (R4-a do Fiscal, antes de inutilizar)."""
    from types import SimpleNamespace

    if isinstance(xml, str):
        xml = xml.encode()
    nfe = etree.fromstring(xml)
    chave = nfe.xpath("string(//*[local-name()='infNFe']/@Id)")[3:]
    nf = SimpleNamespace(ambiente=ambiente, modelo=modelo, emitente=SimpleNamespace(endereco=SimpleNamespace(uf=uf)))
    c = consultar_chave(soap, nf, chave)
    cstat = int(_q(c.corpo, "cStat") or 0)
    motivo = _q(c.corpo, "xMotivo") or ""
    repo.registrar_tentativa(chave, "consulta", cstat=cstat, motivo=motivo, http=c.tentativas)
    if retorno is not None:
        retorno["cstat"] = cstat
    if cstat in CANCELADA_NA_SEFAZ:
        raise ErroRejeicao(cstat, motivo or "a nota já está cancelada na SEFAZ", etree.tostring(c.corpo, encoding="unicode"))
    pc = c.corpo.xpath(".//*[local-name()='protNFe']")
    if not pc:
        return None
    pcst, pmotivo, nprot = _interpretar_protocolo(pc[0], chave)
    if pcst not in AUTORIZADA and pcst not in DENEGADA:
        return None
    proc = montar_proc(nfe, pc[0])
    validator.validar_proc(etree.fromstring(proc), modelo=modelo, em=em)
    situacao = "autorizada" if pcst in AUTORIZADA else "denegada"
    repo.gravar(chave, situacao=situacao, cstat=pcst, motivo=pmotivo, protocolo=nprot, xml_autorizado=proc)
    return Resultado(chave, situacao, pcst, pmotivo, nprot, proc, adotado_da_consulta=True, tentativas_http=c.tentativas)
