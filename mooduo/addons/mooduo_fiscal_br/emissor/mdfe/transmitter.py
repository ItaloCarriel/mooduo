"""Assinatura, envio e retorno do MDF-e 3.00 (SOAP 1.2 + mTLS, recepção SÍNCRONA), com idempotência pela chave.

Fluxo de :func:`emitir`:

    montar → QR Code → assinar → validar no XSD oficial → (já existe na SEFAZ? consulta a chave) → enviar
    → interpretar cStat → montar o ``mdfeProc`` e validá-lo → guardar.

Regras de segurança (as mesmas da NF-e):
* Nada vai à rede se a validação local falhar (``ErroSchema``).
* Antes de enviar, e quando a SEFAZ responder duplicidade (539/204), o MDF-e é CONSULTADO pela chave: se já foi
  autorizado, o resultado é adotado em vez de reenviar.
* Rejeição levanta ``ErroRejeicao`` com código e motivo; nunca é repetida sozinha.
* Produção só com ``ambiente=1`` na viagem E ``permitir_producao=True`` aqui.

A CONFERIR NO WSDL OFICIAL (exige certificado; o ``?wsdl`` responde 403 sem mTLS): o nome da mensagem
(``mdfeDadosMsg``), o namespace do serviço e se o XML do MDF-e segue compactado em GZip+Base64 na recepção síncrona.
Tudo isso está nas constantes abaixo, num lugar só, para ajustar sem mexer no fluxo. A resposta é aceita nos dois
formatos (XML puro ou GZip+Base64).
"""

from __future__ import annotations

import base64
import datetime as dt
import gzip
import logging
from dataclasses import dataclass

from lxml import etree

from ..nfe.transmitter import RepositorioMemoria, Repositorio, _q  # noqa: F401  (reexport p/ os testes)
from ..nucleo import assinatura, roteamento, xsd
from ..nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroTransporte
from ..nucleo.matriz import pacote_vigente
from ..nucleo.transporte import ClienteSoap
from . import builder, validator

log = logging.getLogger("mooduo.fiscal")

NS = builder.NS
AUTORIZADOR = "SVRS-MDFE"           # SVRS (Ambiente Nacional) atende todas as UFs
WSDL = "http://www.portalfiscal.inf.br/mdfe/wsdl/"
SERVICOS = {"autorizacao": "MDFeRecepcaoSinc", "evento": "MDFeRecepcaoEvento", "consulta": "MDFeConsulta",
            "status": "MDFeStatusServico", "nao_encerrados": "MDFeConsNaoEnc"}
OPERACAO = {"autorizacao": "mdfeRecepcao", "evento": "mdfeRecepcaoEvento", "consulta": "mdfeConsultaMDF",
            "status": "mdfeStatusServicoMDF", "nao_encerrados": "mdfeConsNaoEnc"}
MENSAGEM = "mdfeDadosMsg"
COMPACTAR_ENVIO = True              # GZip+Base64 do MDFe no envio síncrono (MOC) — a conferir no WSDL
AUTORIZADO = {100}
DENEGADO = {110, 301, 302}
DUPLICIDADE = {539, 204}


@dataclass
class Resultado:
    chave: str
    situacao: str                # autorizada | denegada
    cstat: int
    motivo: str
    protocolo: str = ""
    xml_autorizado: bytes = b""  # mdfeProc
    adotado_da_consulta: bool = False
    tentativas_http: int = 1


def compactar(xml: bytes) -> str:
    return base64.b64encode(gzip.compress(xml)).decode("ascii")


def descompactar(texto: str) -> bytes:
    return gzip.decompress(base64.b64decode(texto))


def _corpo_resposta(corpo: etree._Element) -> etree._Element:
    """A resposta vem como XML puro ou como texto GZip+Base64 dentro do resultado do serviço."""
    if len(corpo) and corpo.find(".//{*}cStat") is not None:
        return corpo
    texto = "".join(corpo.itertext()).strip()
    if texto and not texto.startswith("<"):
        try:
            return etree.fromstring(descompactar(texto))
        except Exception as erro:  # noqa: BLE001
            raise ErroTransporte("resposta do MDF-e não é XML nem GZip/Base64 válido", texto[:300]) from erro
    return corpo


def _chamar(soap: ClienteSoap, ambiente: int, servico: str, corpo: etree._Element, *, compactado: bool = False):
    dest = roteamento.destino("mdfe", "", servico, ambiente, autorizador=AUTORIZADOR)
    wsdl = SERVICOS[servico]
    xml = etree.tostring(corpo, encoding="unicode")
    if compactado:
        xml = compactar(etree.tostring(corpo))
    r = soap.chamar(dest.url, WSDL + wsdl, MENSAGEM, xml, acao=f"{WSDL}{wsdl}/{OPERACAO[servico]}")
    return r, _corpo_resposta(r.corpo)


def assinar_mdfe(mdfe, assinador: assinatura.Assinador, *, em: dt.date | None = None) -> None:
    p = pacote_vigente("mdfe", em)
    inf = mdfe.find(f"{{{NS}}}infMDFe")
    assinatura.assinar(mdfe, id_referencia=inf.get("Id"), assinador=assinador, algoritmo=p.algoritmo_assinatura)


def montar_proc(mdfe, prot) -> bytes:
    """``mdfeProc`` = MDFe assinado + protMDFe (o XML que vale como documento autorizado)."""
    proc = etree.Element(f"{{{NS}}}mdfeProc", nsmap={None: NS}, versao=builder.VERSAO)
    proc.append(etree.fromstring(etree.tostring(mdfe)))
    proc.append(etree.fromstring(etree.tostring(prot)))
    return etree.tostring(proc, xml_declaration=True, encoding="UTF-8")


def consultar_chave(soap: ClienteSoap, ambiente: int, chave: str):
    cons = etree.Element(f"{{{NS}}}consSitMDFe", nsmap={None: NS}, versao=builder.VERSAO)
    etree.SubElement(cons, f"{{{NS}}}tpAmb").text = str(ambiente)
    etree.SubElement(cons, f"{{{NS}}}xServ").text = "CONSULTAR"
    etree.SubElement(cons, f"{{{NS}}}chMDFe").text = chave
    xsd.validar(cons, "mdfe", "consulta_situacao")
    return _chamar(soap, ambiente, "consulta", cons)[1]


def _interpretar(prot, chave: str):
    cstat = int(_q(prot, "cStat") or 0)
    motivo = _q(prot, "xMotivo") or ""
    if _q(prot, "chMDFe") not in (None, chave):
        raise ErroRejeicao(cstat, "o protocolo devolvido é de outra chave de acesso", motivo)
    return cstat, motivo, _q(prot, "nProt") or ""


def emitir(m: builder.MDFe, assinador: assinatura.Assinador, soap: ClienteSoap, repo: Repositorio, *,
           permitir_producao: bool = False, em: dt.date | None = None) -> Resultado:
    if m.ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("emissão em PRODUÇÃO bloqueada: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    mdfe, chave = builder.montar(m)
    anterior = repo.buscar(chave)
    if anterior and anterior.get("situacao") in ("autorizada", "denegada", "encerrada", "cancelada"):
        return Resultado(chave, anterior["situacao"], anterior["cstat"], anterior["motivo"], anterior.get("protocolo", ""),
                         anterior.get("xml_autorizado", b""), adotado_da_consulta=True)
    url_qr = (roteamento.tabela()["autorizadores"][AUTORIZADOR]["mdfe"]).get("qrcode")
    if not url_qr:
        raise ErroConfiguracao("sem URL do QR Code do MDF-e em autorizadores.yaml")
    builder.inf_mdfe_supl(mdfe, url_qr, chave, m.ambiente)
    assinar_mdfe(mdfe, assinador, em=em)
    pacote = validator.validar_mdfe(mdfe, em=em)                           # sem rede se o XSD recusar
    repo.gravar(chave, situacao="assinada", xml_assinado=etree.tostring(mdfe), ambiente=m.ambiente, modelo=builder.MODELO,
                serie=m.serie, numero=m.numero, tp_emis=1, pacote_xsd=pacote.id)

    resp, ret = _chamar(soap, m.ambiente, "autorizacao", mdfe, compactado=COMPACTAR_ENVIO)
    cstat_ret = int(_q(ret, "cStat") or 0)
    repo.registrar_tentativa(chave, "autorizacao", cstat=cstat_ret, motivo=_q(ret, "xMotivo"), http=resp.tentativas)
    prot = ret.xpath(".//*[local-name()='protMDFe']")
    adotado = False
    if cstat_ret in DUPLICIDADE and not prot:                             # já recebido antes (o 1º envio expirou)
        c = consultar_chave(soap, m.ambiente, chave)
        prot = c.xpath(".//*[local-name()='protMDFe']")
        adotado = bool(prot)
    if not prot:
        raise ErroRejeicao(cstat_ret, _q(ret, "xMotivo") or "sem motivo", etree.tostring(ret, encoding="unicode"))
    cstat, motivo, nprot = _interpretar(prot[0], chave)
    if cstat in AUTORIZADO or cstat in DENEGADO:
        xml = montar_proc(mdfe, prot[0])
        validator.validar_proc(etree.fromstring(xml), em=em)
        situacao = "autorizada" if cstat in AUTORIZADO else "denegada"
        repo.gravar(chave, situacao=situacao, cstat=cstat, motivo=motivo, protocolo=nprot, xml_autorizado=xml)
        return Resultado(chave, situacao, cstat, motivo, nprot, xml, adotado, resp.tentativas)
    repo.gravar(chave, situacao="rejeitada", cstat=cstat, motivo=motivo)
    raise ErroRejeicao(cstat, motivo, etree.tostring(prot[0], encoding="unicode"))
