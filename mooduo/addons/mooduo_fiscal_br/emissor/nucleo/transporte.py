"""Transporte: SOAP 1.2 (document/literal) para NF-e/NFC-e/CT-e/MDF-e e REST/JSON para a NFS-e Nacional,
ambos sobre uma sessão ``httpx.Client`` com mTLS (``mooduo_dfe.sefaz.certificado.Certificado.sessao()``).

Retentativa com backoff exponencial SÓ para falha transitória (timeout, erro de conexão, HTTP 5xx/429):
reenvia exatamente os mesmos bytes, o que é seguro porque a chave de acesso/Id torna a operação idempotente
no autorizador. Rejeição de negócio (cStat) NUNCA é repetida aqui; HTTP 4xx e erro de TLS também não.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable

import httpx
from lxml import etree

from .erros import ErroTransporte

log = logging.getLogger("mooduo.fiscal")

NS_SOAP12 = "http://www.w3.org/2003/05/soap-envelope"


@dataclass(frozen=True)
class PoliticaRetentativa:
    tentativas: int = 3          # total de chamadas (1 = sem retentativa)
    base: float = 2.0            # espera antes da 2a chamada, em segundos
    fator: float = 2.0
    maximo: float = 30.0

    def espera(self, falhas: int) -> float:
        return min(self.maximo, self.base * self.fator ** (falhas - 1))


def com_retentativa(operacao: Callable[[], object], politica: PoliticaRetentativa, *,
                    dormir: Callable[[float], None] = time.sleep):
    """Executa ``operacao`` repetindo só ErroTransporte(transitorio=True). Devolve ``(resultado, tentativas)``."""
    falhas = 0
    while True:
        try:
            return operacao(), falhas + 1
        except ErroTransporte as erro:
            falhas += 1
            if not erro.transitorio or falhas >= politica.tentativas:
                erro.tentativas = falhas  # type: ignore[attr-defined]
                raise
            espera = politica.espera(falhas)
            log.warning("falha transitória (%s); tentativa %s/%s em %.1fs", erro, falhas + 1, politica.tentativas, espera)
            dormir(espera)


def _classificar_http(r: httpx.Response) -> ErroTransporte | None:
    if r.status_code < 400:
        return None
    transitorio = r.status_code >= 500 or r.status_code == 429
    return ErroTransporte(f"HTTP {r.status_code} de {r.request.url.host}", r.text[:2000], transitorio=transitorio,
                          status=r.status_code)


def _chamar(sessao: httpx.Client, metodo: str, url: str, **kw) -> httpx.Response:
    try:
        r = sessao.request(metodo, url, **kw)
    except (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError) as erro:
        raise ErroTransporte(f"falha de rede ao chamar {httpx.URL(url).host}: {erro}", transitorio=True) from erro
    except httpx.HTTPError as erro:   # TLS, certificado recusado etc.: repetir não adianta
        raise ErroTransporte(f"falha ao chamar {httpx.URL(url).host}: {erro}", transitorio=False) from erro
    erro = _classificar_http(r)
    if erro:
        raise erro
    return r


@dataclass(frozen=True)
class RespostaSoap:
    corpo: etree._Element        # primeiro filho de soap:Body (a resposta do serviço)
    bruto: bytes
    tentativas: int


class ClienteSoap:
    """SOAP 1.2 document/literal. ``mensagem`` é o nome do elemento do WSDL que carrega o XML
    (``nfeDadosMsg`` na NF-e/NFC-e/MDF-e; ``cteDadosMsg`` no CT-e) e ``ns_wsdl`` o namespace do serviço."""

    def __init__(self, sessao: httpx.Client, politica: PoliticaRetentativa | None = None, *, timeout: float = 60,
                 dormir: Callable[[float], None] = time.sleep):
        self.sessao = sessao
        self.politica = politica or PoliticaRetentativa()
        self.timeout = timeout
        self._dormir = dormir

    @staticmethod
    def envelope(ns_wsdl: str, mensagem: str, xml_dados: str) -> bytes:
        """``xml_dados`` é o XML do serviço já serializado (sem declaração ``<?xml?>``)."""
        return ('<?xml version="1.0" encoding="utf-8"?>'
                f'<soap12:Envelope xmlns:soap12="{NS_SOAP12}"><soap12:Body>'
                f'<{mensagem} xmlns="{ns_wsdl}">{xml_dados}</{mensagem}>'
                '</soap12:Body></soap12:Envelope>').encode("utf-8")

    def chamar(self, url: str, ns_wsdl: str, mensagem: str, xml_dados: str, *, acao: str | None = None) -> RespostaSoap:
        corpo = self.envelope(ns_wsdl, mensagem, xml_dados)
        tipo = "application/soap+xml; charset=utf-8" + (f'; action="{acao}"' if acao else "")
        cab = {"Content-Type": tipo, "Accept": "application/soap+xml, text/xml"}

        def uma_vez():
            return _chamar(self.sessao, "POST", url, content=corpo, headers=cab, timeout=self.timeout)

        r, tentativas = com_retentativa(uma_vez, self.politica, dormir=self._dormir)
        try:
            arvore = etree.fromstring(r.content)
        except etree.XMLSyntaxError as erro:
            raise ErroTransporte(f"resposta de {httpx.URL(url).host} não é XML", r.text[:500]) from erro
        body = arvore.find(f"{{{NS_SOAP12}}}Body")
        if body is None or len(body) == 0:
            raise ErroTransporte(f"resposta SOAP sem Body de {httpx.URL(url).host}", r.text[:500])
        falha = body.find(f"{{{NS_SOAP12}}}Fault")
        if falha is not None:
            texto = " ".join(t.strip() for t in falha.itertext() if t.strip())
            raise ErroTransporte(f"SOAP Fault: {texto[:300]}", texto, transitorio=False)
        return RespostaSoap(corpo=body[0], bruto=r.content, tentativas=tentativas)


class ClienteRest:
    """REST/JSON (NFS-e Nacional: ADN/SEFIN Nacional) com mTLS."""

    def __init__(self, sessao: httpx.Client, base_url: str, politica: PoliticaRetentativa | None = None, *,
                 timeout: float = 60, dormir: Callable[[float], None] = time.sleep):
        self.sessao = sessao
        self.base = base_url.rstrip("/")
        self.politica = politica or PoliticaRetentativa()
        self.timeout = timeout
        self._dormir = dormir

    def _requisicao(self, metodo: str, caminho: str, **kw) -> tuple[httpx.Response, int]:
        url = f"{self.base}/{caminho.lstrip('/')}"
        return com_retentativa(lambda: _chamar(self.sessao, metodo, url, timeout=self.timeout, **kw), self.politica,
                               dormir=self._dormir)

    def post_json(self, caminho: str, corpo: dict, *, aceitar_4xx: bool = True):
        """POST JSON. O ADN devolve JSON de erro com 4xx (ex.: 400/422); como rejeição é resposta de negócio,
        com ``aceitar_4xx`` o corpo volta ao chamador em vez de virar ErroTransporte."""
        try:
            r, n = self._requisicao("POST", caminho, json=corpo, headers={"Accept": "application/json"})
        except ErroTransporte as erro:
            if aceitar_4xx and erro.status and 400 <= erro.status < 500 and erro.status != 429:
                return erro.status, erro.detalhe, 1
            raise
        return r.status_code, r.text, n

    def get(self, caminho: str, params: dict | None = None):
        r, n = self._requisicao("GET", caminho, params=params, headers={"Accept": "application/json"})
        return r.status_code, r.text, n
