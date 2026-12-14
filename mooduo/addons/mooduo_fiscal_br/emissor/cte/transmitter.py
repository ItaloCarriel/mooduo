"""Assinatura, envio e retorno do CT-e 4.00 (SOAP 1.2 + mTLS, recepção SÍNCRONA ``CTeRecepcaoSincV4``), com
idempotência pela chave, e o evento de cancelamento (110111).

Mesmas regras da NF-e e do MDF-e: nada vai à rede se o XSD recusar; duplicidade (539) vira consulta pela chave;
rejeição sobe como ``ErroRejeicao`` e nunca é repetida; produção só com ``permitir_producao``.

A CONFERIR NO WSDL (exige certificado): nome da mensagem (``cteDadosMsg``), namespace do serviço e se o CTe segue em
GZip+Base64 no envio síncrono (constantes abaixo). A resposta é aceita em XML puro ou GZip+Base64.
"""

from __future__ import annotations

import base64
import datetime as dt
import gzip
from dataclasses import dataclass

from lxml import etree

from ..nfe.transmitter import Repositorio, RepositorioMemoria, _q  # noqa: F401
from ..nucleo import assinatura, roteamento, xsd
from ..nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroTransporte
from ..nucleo.matriz import pacote_vigente
from ..nucleo.transporte import ClienteSoap
from . import builder, validator

NS = builder.NS
WSDL = "http://www.portalfiscal.inf.br/cte/wsdl/"
SERVICOS = {"autorizacao": "CTeRecepcaoSincV4", "evento": "CTeRecepcaoEventoV4", "consulta": "CTeConsultaV4",
            "status": "CTeStatusServicoV4"}
OPERACAO = {"autorizacao": "cteRecepcao", "evento": "cteRecepcaoEvento", "consulta": "cteConsultaCT",
            "status": "cteStatusServicoCT"}
MENSAGEM = "cteDadosMsg"
COMPACTAR_ENVIO = True
AUTORIZADO = {100}
DENEGADO = {110, 301, 302}
DUPLICIDADE = {539, 204}
EVENTO_REGISTRADO = {135, 136}
CANCELAMENTO_REGISTRADO = {135, 155}
TP_CANCELAMENTO = "110111"


@dataclass
class Resultado:
    chave: str
    situacao: str
    cstat: int
    motivo: str
    protocolo: str = ""
    xml_autorizado: bytes = b""
    adotado_da_consulta: bool = False
    tentativas_http: int = 1


def compactar(xml: bytes) -> str:
    return base64.b64encode(gzip.compress(xml)).decode("ascii")


def descompactar(texto: str) -> bytes:
    return gzip.decompress(base64.b64decode(texto))


def _corpo_resposta(corpo):
    if len(corpo) and corpo.find(".//{*}cStat") is not None:
        return corpo
    texto = "".join(corpo.itertext()).strip()
    if texto and not texto.startswith("<"):
        try:
            return etree.fromstring(descompactar(texto))
        except Exception as erro:  # noqa: BLE001
            raise ErroTransporte("resposta do CT-e não é XML nem GZip/Base64 válido", texto[:300]) from erro
    return corpo


def _chamar(soap: ClienteSoap, uf: str, ambiente: int, servico: str, corpo, *, compactado=False):
    dest = roteamento.destino("cte", uf, servico, ambiente)
    wsdl = SERVICOS[servico]
    xml = compactar(etree.tostring(corpo)) if compactado else etree.tostring(corpo, encoding="unicode")
    r = soap.chamar(dest.url, WSDL + wsdl, MENSAGEM, xml, acao=f"{WSDL}{wsdl}/{OPERACAO[servico]}")
    return r, _corpo_resposta(r.corpo)


def assinar_cte(cte, assinador: assinatura.Assinador, *, em: dt.date | None = None) -> None:
    p = pacote_vigente("cte", em)
    inf = cte.find(f"{{{NS}}}infCte")
    assinatura.assinar(cte, id_referencia=inf.get("Id"), assinador=assinador, algoritmo=p.algoritmo_assinatura)


def montar_proc(cte, prot) -> bytes:
    proc = etree.Element(f"{{{NS}}}cteProc", nsmap={None: NS}, versao=builder.VERSAO)
    proc.append(etree.fromstring(etree.tostring(cte)))
    proc.append(etree.fromstring(etree.tostring(prot)))
    return etree.tostring(proc, xml_declaration=True, encoding="UTF-8")


def consultar_chave(soap, uf, ambiente, chave):
    cons = etree.Element(f"{{{NS}}}consSitCTe", nsmap={None: NS}, versao=builder.VERSAO)
    etree.SubElement(cons, f"{{{NS}}}tpAmb").text = str(ambiente)
    etree.SubElement(cons, f"{{{NS}}}xServ").text = "CONSULTAR"
    etree.SubElement(cons, f"{{{NS}}}chCTe").text = chave
    xsd.validar(cons, "cte", "consulta_situacao")
    return _chamar(soap, uf, ambiente, "consulta", cons)[1]


def _interpretar(prot, chave):
    cstat = int(_q(prot, "cStat") or 0)
    motivo = _q(prot, "xMotivo") or ""
    if _q(prot, "chCTe") not in (None, chave):
        raise ErroRejeicao(cstat, "o protocolo devolvido é de outra chave de acesso", motivo)
    return cstat, motivo, _q(prot, "nProt") or ""


def emitir(c: builder.CTe, assinador, soap: ClienteSoap, repo: Repositorio, *, permitir_producao: bool = False,
           em: dt.date | None = None) -> Resultado:
    if c.ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("emissão em PRODUÇÃO bloqueada: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    uf = c.emitente.endereco.uf
    cte, chave = builder.montar(c)
    anterior = repo.buscar(chave)
    if anterior and anterior.get("situacao") in ("autorizada", "denegada", "cancelada"):
        return Resultado(chave, anterior["situacao"], anterior["cstat"], anterior["motivo"], anterior.get("protocolo", ""),
                         anterior.get("xml_autorizado", b""), adotado_da_consulta=True)
    aut = roteamento.autorizador_da_uf("cte", uf)[0]
    url_qr = (roteamento.tabela()["autorizadores"][aut]["cte"].get("qrcode") or {}).get(c.ambiente)
    if not url_qr:
        raise ErroConfiguracao("sem URL do QR Code do CT-e em autorizadores.yaml")
    builder.inf_cte_supl(cte, url_qr, chave, c.ambiente)
    assinar_cte(cte, assinador, em=em)
    pacote = validator.validar_cte(cte, em=em)
    repo.gravar(chave, situacao="assinada", xml_assinado=etree.tostring(cte), ambiente=c.ambiente, modelo=builder.MODELO,
                serie=c.serie, numero=c.numero, tp_emis=1, pacote_xsd=pacote.id)
    resp, ret = _chamar(soap, uf, c.ambiente, "autorizacao", cte, compactado=COMPACTAR_ENVIO)
    cstat_ret = int(_q(ret, "cStat") or 0)
    repo.registrar_tentativa(chave, "autorizacao", cstat=cstat_ret, motivo=_q(ret, "xMotivo"), http=resp.tentativas)
    prot = ret.xpath(".//*[local-name()='protCTe']")
    adotado = False
    if cstat_ret in DUPLICIDADE and not prot:
        prot = consultar_chave(soap, uf, c.ambiente, chave).xpath(".//*[local-name()='protCTe']")
        adotado = bool(prot)
    if not prot:
        raise ErroRejeicao(cstat_ret, _q(ret, "xMotivo") or "sem motivo", etree.tostring(ret, encoding="unicode"))
    cstat, motivo, nprot = _interpretar(prot[0], chave)
    if cstat in AUTORIZADO or cstat in DENEGADO:
        xml = montar_proc(cte, prot[0])
        validator.validar_proc(etree.fromstring(xml), em=em)
        situacao = "autorizada" if cstat in AUTORIZADO else "denegada"
        repo.gravar(chave, situacao=situacao, cstat=cstat, motivo=motivo, protocolo=nprot, xml_autorizado=xml)
        return Resultado(chave, situacao, cstat, motivo, nprot, xml, adotado, resp.tentativas)
    repo.gravar(chave, situacao="rejeitada", cstat=cstat, motivo=motivo)
    raise ErroRejeicao(cstat, motivo, etree.tostring(prot[0], encoding="unicode"))


# --------------------------------------------------------------------------- cancelamento
def montar_cancelamento(ambiente, documento, chave, protocolo, justificativa):
    just = " ".join(justificativa.split())
    if not 15 <= len(just) <= 255:
        raise ValueError("a justificativa do cancelamento precisa ter de 15 a 255 caracteres")
    ev = etree.Element(f"{{{NS}}}eventoCTe", nsmap={None: NS}, versao=builder.VERSAO)
    ident = f"ID{TP_CANCELAMENTO}{chave}001"   # CT-e: nSeqEvento com 3 dígitos no Id
    inf = builder._el(ev, "infEvento", Id=ident)
    builder._el(inf, "cOrgao", chave[:2])
    builder._el(inf, "tpAmb", ambiente)
    doc = "".join(c for c in documento if c.isdigit())
    builder._el(inf, "CNPJ" if len(doc) == 14 else "CPF", doc)
    builder._el(inf, "chCTe", chave)
    builder._el(inf, "dhEvento", dt.datetime.now().astimezone().replace(microsecond=0).isoformat())
    builder._el(inf, "tpEvento", TP_CANCELAMENTO)
    builder._el(inf, "nSeqEvento", 1)
    det = builder._el(inf, "detEvento", versaoEvento=builder.VERSAO)
    c = builder._el(det, "evCancCTe")
    builder._el(c, "descEvento", "Cancelamento")
    builder._el(c, "nProt", protocolo)
    builder._el(c, "xJust", just)
    return ev, ident


def cancelar(soap: ClienteSoap, assinador, *, uf, ambiente, documento, chave, protocolo, justificativa,
             confirmado: bool = False, em=None):
    """Cancela um CT-e autorizado (prazo e condições são da SEFAZ). Devolve ``(cStat, motivo, protocolo, xml)``."""
    if not confirmado:
        raise ErroConfiguracao("cancelamento é irreversível: passe confirmado=True após a decisão do responsável.")
    ev, ident = montar_cancelamento(ambiente, documento, chave, protocolo, justificativa)
    validator.validar_det_evento(ev.find(f".//{{{NS}}}detEvento")[0], "ev_cancelamento", em=em)
    p = pacote_vigente("cte", em)
    assinatura.assinar(ev, id_referencia=ident, assinador=assinador, algoritmo=p.algoritmo_assinatura)
    validator.validar_evento(ev, em=em)
    resp, ret = _chamar(soap, uf, ambiente, "evento", ev)
    alvo = ret.xpath(".//*[local-name()='infEvento']")
    alvo = alvo[0] if alvo else ret
    cstat = int(_q(alvo, "cStat") or 0)
    motivo = _q(alvo, "xMotivo") or ""
    if cstat not in CANCELAMENTO_REGISTRADO:
        raise ErroRejeicao(cstat, motivo, etree.tostring(ret, encoding="unicode"))
    return cstat, motivo, _q(alvo, "nProt") or "", montar_proc_evento(ev, ret)


def montar_proc_evento(ev, ret) -> bytes:
    """``procEventoCTe`` (evento + retorno): guarda o ``dhRegEvento``."""
    import copy

    proc = etree.Element(f"{{{NS}}}procEventoCTe", nsmap={None: NS}, versao=builder.VERSAO)
    proc.append(copy.deepcopy(ev))
    # o SOAP devolve o retEventoCTe; se vier o envelope, extrai o retEvento
    ret_ev = ret.xpath(".//*[local-name()='retEventoCTe']") or ret.xpath(".//*[local-name()='retEvento']")
    proc.append(copy.deepcopy(ret_ev[0] if ret_ev else ret))
    return etree.tostring(proc)
