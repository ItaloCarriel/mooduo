"""Vilhena/RO: WebISS, padrão ABRASF 2.02, SOAP.

O WSDL publicado pelo WebISS (``vilhenaro.webiss.com.br/ws/nfse.asmx?wsdl``) declara SOAP 1.1 e 1.2, namespace
``http://nfse.abrasf.org.br``; cada operação recebe ``nfseCabecMsg`` e ``nfseDadosMsg`` como TEXTO (o XML vai escapado
dentro do elemento, sem namespace: ``form="unqualified"``) e devolve ``outputXML`` também como texto. Aqui usamos o
binding SOAP 1.2 com o ``soapAction`` do WSDL.

Fluxo de :func:`emitir`:

    RPS da DPS → assinar (RSA-SHA1, manual ABRASF) → validar no XSD oficial 2.02 → (já existe NFS-e para este RPS?
    ``ConsultarNfsePorRps``) → ``GerarNfse`` → ``CompNfse``: guardar; ``ListaMensagemRetorno``: ``ErroRejeicao``.

URLs em ``config/autorizadores.yaml`` (``nfse_municipal.webiss_vilhena``). Produção só com URL conferida e
``permitir_producao=True``. ``GerarNfse`` não é repetido sozinho (sem retentativa): uma segunda chamada com o mesmo RPS
seria recusada como duplicada; a próxima tentativa começa pela consulta por RPS.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx
from lxml import etree

from ..nfse_nacional import builder as N
from ..nucleo import xsd
from ..nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroTransporte
from ..nucleo.transporte import NS_SOAP12, PoliticaRetentativa, _chamar, com_retentativa
from . import abrasf

log = logging.getLogger("mooduo.fiscal")
NS_WSDL = "http://nfse.abrasf.org.br"
DOC_REPO = "nfse_municipal"


@dataclass(frozen=True)
class RespostaWebiss:
    raiz: etree._Element             # XML de outputXML já lido (GerarNfseResposta, CancelarNfseResposta...)
    bruto: str
    tentativas: int


class ClienteWebiss:
    """SOAP 1.2 do WebISS. ``url`` é o ``.../ws/nfse.asmx`` do município (ou o de homologação)."""

    def __init__(self, sessao: httpx.Client, url: str, *, timeout: float = 60, dormir=None):
        self.sessao = sessao
        self.url = url
        self.timeout = timeout
        self._dormir = dormir

    @staticmethod
    def envelope(operacao: str, cabecalho: str, dados: str) -> bytes:
        env = etree.Element(f"{{{NS_SOAP12}}}Envelope", nsmap={"soap12": NS_SOAP12})
        body = etree.SubElement(env, f"{{{NS_SOAP12}}}Body")
        # prefixo no pedido: os filhos são "unqualified" (sem namespace) no WSDL e não podem herdar um xmlns padrão
        req = etree.SubElement(body, f"{{{NS_WSDL}}}{operacao}Request", nsmap={"nfse": NS_WSDL})
        etree.SubElement(req, "nfseCabecMsg").text = cabecalho
        etree.SubElement(req, "nfseDadosMsg").text = dados
        return etree.tostring(env, xml_declaration=True, encoding="utf-8")

    def chamar(self, operacao: str, dados: str, *, repetir: bool = False) -> RespostaWebiss:
        corpo = self.envelope(operacao, abrasf.cabecalho(), dados)
        cab = {"Content-Type": f'application/soap+xml; charset=utf-8; action="{NS_WSDL}/{operacao}"',
               "Accept": "application/soap+xml, text/xml"}
        politica = PoliticaRetentativa() if repetir else PoliticaRetentativa(tentativas=1)
        kw = {"dormir": self._dormir} if self._dormir else {}
        r, tentativas = com_retentativa(
            lambda: _chamar(self.sessao, "POST", self.url, content=corpo, headers=cab, timeout=self.timeout), politica, **kw)
        host = httpx.URL(self.url).host
        try:
            arvore = etree.fromstring(r.content)
        except etree.XMLSyntaxError as erro:
            raise ErroTransporte(f"resposta do WebISS ({host}) não é XML", r.text[:500]) from erro
        body = arvore.find(f"{{{NS_SOAP12}}}Body")
        if body is None or len(body) == 0:
            raise ErroTransporte(f"resposta SOAP sem Body do WebISS ({host})", r.text[:500])
        falha = body.find(f"{{{NS_SOAP12}}}Fault")
        if falha is not None:
            texto = " ".join(t.strip() for t in falha.itertext() if t.strip())
            raise ErroTransporte(f"SOAP Fault do WebISS: {texto[:300]}", texto, transitorio=False)
        saida = body[0].findtext("outputXML")
        if saida is None:
            saida = body[0].findtext(f"{{{NS_WSDL}}}outputXML")
        if not saida:
            raise ErroTransporte(f"o WebISS ({host}) respondeu sem outputXML", r.text[:500])
        try:
            raiz = etree.fromstring(saida.encode("utf-8"))
        except etree.XMLSyntaxError as erro:
            raise ErroTransporte("o outputXML do WebISS não é XML", saida[:500]) from erro
        return RespostaWebiss(raiz, saida, tentativas)


def cliente(sessao, url: str, **kw) -> ClienteWebiss:
    return ClienteWebiss(sessao, url, **kw)


@dataclass
class Resultado:
    id_rps: str
    numero_nfse: str
    codigo_verificacao: str
    situacao: str
    xml_nfse: bytes
    adotado_da_consulta: bool = False


def _rejeicao(raiz) -> ErroRejeicao:
    msgs = abrasf.mensagens(raiz)
    if not msgs:
        return ErroRejeicao("?", "o WebISS não devolveu a NFS-e nem a lista de mensagens", etree.tostring(raiz).decode()[:2000])
    cod, msg, corr = msgs[0]
    detalhe = "; ".join(f"{c}: {m}" + (f" (correção: {x})" if x else "") for c, m, x in msgs)
    return ErroRejeicao(cod, msg + (f" Correção: {corr}" if corr else ""), detalhe)


def consultar_por_rps(cli: ClienteWebiss, dps: N.DPS) -> abrasf.NfseGerada | None:
    el = abrasf.montar_consulta_rps(numero=dps.numero, serie=dps.serie, prestador=dps.prestador.documento,
                                    inscricao_municipal=dps.prestador.im)
    xsd.validar(el, abrasf.DOC, "consulta_rps")
    r = cli.chamar("ConsultarNfsePorRps", etree.tostring(el, encoding="unicode"), repetir=True)
    return abrasf.nfse_da_resposta(r.raiz)


def emitir(dps: N.DPS, comp: abrasf.Complemento, assinador, cli: ClienteWebiss, repo, *, ambiente: int,
           permitir_producao: bool = False) -> Resultado:
    """Gera a NFS-e de Vilhena pelo ``GerarNfse`` (síncrono). ``repo`` é o mesmo contrato do emissor nacional."""
    if ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("emissão em PRODUÇÃO bloqueada: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    el, ident = abrasf.montar_gerar_nfse(dps, comp)
    anterior = repo.buscar(ident)
    if anterior and anterior.get("situacao") == "autorizada":
        return Resultado(ident, anterior.get("chave_acesso", ""), anterior.get("protocolo", "") or "", "autorizada",
                         anterior.get("xml_autorizado", b""), adotado_da_consulta=True)
    abrasf.assinar_rps(el, ident, assinador)
    xsd.validar(el, abrasf.DOC, "gerar")                                      # sem rede se o XSD recusar
    xml = etree.tostring(el, encoding="unicode")
    competencia = dps.competencia or (dps.emissao.date() if dps.emissao else None)
    repo.gravar(ident, situacao="assinada", xml_assinado=xml.encode("utf-8"), ambiente=ambiente, numero=dps.numero,
                serie=dps.serie, **({"data_documento": competencia.isoformat()} if competencia else {}))
    adotada = None
    da_consulta = False
    if anterior:                                                              # já houve tentativa: a prefeitura gerou?
        try:
            adotada = consultar_por_rps(cli, dps)
        except ErroTransporte as erro:
            repo.registrar_tentativa(ident, "consulta", motivo=f"HTTP {erro.status or '?'}: {str(erro)[:300]}", http=1)
            raise
        da_consulta = adotada is not None
    if adotada is None:
        try:
            r = cli.chamar("GerarNfse", xml)
        except ErroTransporte as erro:
            repo.registrar_tentativa(ident, "emissao", motivo=f"HTTP {erro.status or '?'}: {str(erro)[:300]}", http=1)
            raise
        adotada = abrasf.nfse_da_resposta(r.raiz)
        if adotada is None:
            erro = _rejeicao(r.raiz)
            repo.registrar_tentativa(ident, "emissao", motivo=f"{erro.cstat}: {erro.motivo}"[:500], http=r.tentativas)
            repo.gravar(ident, situacao="rejeitada", motivo=f"{erro.cstat}: {erro.motivo}"[:500])
            raise erro
        repo.registrar_tentativa(ident, "emissao", motivo="NFS-e gerada", http=r.tentativas)
    else:
        repo.registrar_tentativa(ident, "consulta", motivo="NFS-e já gerada para este RPS (adotada)", http=1)
    repo.gravar(ident, situacao="autorizada", chave_acesso=adotada.numero, protocolo=adotada.codigo_verificacao,
                xml_autorizado=adotada.xml, motivo="NFS-e gerada")
    return Resultado(ident, adotada.numero, adotada.codigo_verificacao, "autorizada", adotada.xml,
                     adotado_da_consulta=da_consulta)


def cancelar(assinador, cli: ClienteWebiss, *, numero_nfse: str, prestador: str, inscricao_municipal: str,
             municipio: str, codigo: str, ambiente: int, confirmado: bool = False,
             permitir_producao: bool = False) -> bytes:
    """``CancelarNfse`` (irreversível: exige ``confirmado=True``). Devolve o XML da resposta (``RetCancelamento``)."""
    if not confirmado:
        raise ErroConfiguracao("cancelamento é irreversível: passe confirmado=True após a decisão do responsável.")
    if ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("cancelamento em PRODUÇÃO bloqueado: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    el, ident = abrasf.montar_cancelamento(numero_nfse=numero_nfse, prestador=prestador,
                                           inscricao_municipal=inscricao_municipal, municipio=municipio, codigo=codigo)
    abrasf.assinar_cancelamento(el, ident, assinador)
    xsd.validar(el, abrasf.DOC, "cancelar")
    r = cli.chamar("CancelarNfse", etree.tostring(el, encoding="unicode"))
    if r.raiz.find(f".//{{{abrasf.NS}}}RetCancelamento") is None:
        raise _rejeicao(r.raiz)
    return r.bruto.encode("utf-8")
