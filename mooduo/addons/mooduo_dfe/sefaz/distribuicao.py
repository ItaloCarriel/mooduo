"""Webservices de distribuição de DF-e do Ambiente Nacional (NF-e e CT-e).

Os dois serviços têm a mesma mecânica; mudam endpoints, namespaces e nomes de
operação. Cada um mantém a sua própria sequência de NSU por CNPJ, por isso o
serviço é sempre explícito (e o ponteiro é por empresa **e** serviço).

Três formas de perguntar: ``distNSU`` (o que há depois do NSU X), ``consNSU``
(exatamente o NSU X, para tapar um buraco) e consulta por chave.
"""

from __future__ import annotations

import logging
import time

import httpx

from mooduo.config import MENSAGEM_TRAVA_FISCAL, ambiente_fiscal_travado

log = logging.getLogger("mooduo.dfe")

SERVICOS = {
    "nfe": {
        "ns": "http://www.portalfiscal.inf.br/nfe",
        "wsdl": "http://www.portalfiscal.inf.br/nfe/wsdl/NFeDistribuicaoDFe",
        "operacao": "nfeDistDFeInteresse", "mensagem": "nfeDadosMsg", "versao": "1.01",
        "consulta_chave": "consChNFe", "campo_chave": "chNFe", "etiqueta": "NF-e",
    },
    "cte": {
        "ns": "http://www.portalfiscal.inf.br/cte",
        "wsdl": "http://www.portalfiscal.inf.br/cte/wsdl/CTeDistribuicaoDFe",
        "operacao": "cteDistDFeInteresse", "mensagem": "cteDadosMsg", "versao": "1.00",
        "consulta_chave": "consChCTe", "campo_chave": "chCTe", "etiqueta": "CT-e",
    },
}

URL_DISTRIBUICAO = {
    "nfe": {1: "https://www1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx",
            2: "https://hom1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx"},
    "cte": {1: "https://www1.cte.fazenda.gov.br/CTeDistribuicaoDFe/CTeDistribuicaoDFe.asmx",
            2: "https://hom1.cte.fazenda.gov.br/CTeDistribuicaoDFe/CTeDistribuicaoDFe.asmx"},
}
URL_RECEPCAO_EVENTO = {
    1: "https://www1.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx",
    2: "https://hom1.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx",
}

def url_distribuicao(servico: str, ambiente: int) -> str:
    """URL da distribuição DF-e. Com a trava de homologação da instalação, produção é recusada aqui, na fonte."""
    if ambiente == 1 and ambiente_fiscal_travado():
        raise ErroComunicacao(MENSAGEM_TRAVA_FISCAL)
    return URL_DISTRIBUICAO[servico][ambiente]


def url_recepcao_evento(ambiente: int) -> str:
    if ambiente == 1 and ambiente_fiscal_travado():
        raise ErroComunicacao(MENSAGEM_TRAVA_FISCAL)
    return URL_RECEPCAO_EVENTO[ambiente]


CODIGO_UF = {
    "RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17, "MA": 21, "PI": 22, "CE": 23,
    "RN": 24, "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29, "MG": 31, "ES": 32, "RJ": 33, "SP": 35,
    "PR": 41, "SC": 42, "RS": 43, "MS": 50, "MT": 51, "GO": 52, "DF": 53,
}

TENTATIVAS = 3
ESPERA_ENTRE_TENTATIVAS = 5


class ErroComunicacao(Exception):
    """Não foi possível falar com o webservice (rede, TLS, HTTP 5xx)."""


def servico(nome: str) -> dict:
    try:
        return SERVICOS[nome]
    except KeyError:
        raise ValueError(f"serviço desconhecido: {nome}") from None


def _envelope(spec: dict, corpo: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap12:Envelope xmlns:soap12="http://www.w3.org/2003/05/soap-envelope"><soap12:Body>'
        f'<{spec["operacao"]} xmlns="{spec["wsdl"]}"><{spec["mensagem"]}>{corpo}</{spec["mensagem"]}>'
        f'</{spec["operacao"]}></soap12:Body></soap12:Envelope>'
    )


def _dist_dfe_int(spec: dict, ambiente: int, cuf_autor: int, cnpj: str, criterio: str) -> str:
    return (f'<distDFeInt xmlns="{spec["ns"]}" versao="{spec["versao"]}"><tpAmb>{ambiente}</tpAmb>'
            f'<cUFAutor>{cuf_autor}</cUFAutor><CNPJ>{cnpj}</CNPJ>{criterio}</distDFeInt>')


def _pedir(sessao: httpx.Client, url: str, envelope: str, timeout: float) -> bytes:
    # SOAP 1.2 leva a ação no Content-Type; SOAPAction separado (SOAP 1.1) faz o endpoint responder 500.
    cabecalhos = {"Content-Type": "application/soap+xml; charset=utf-8", "Accept": "application/soap+xml, text/xml"}
    ultimo = None
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            r = sessao.post(url, content=envelope.encode("utf-8"), headers=cabecalhos, timeout=timeout)
        except httpx.HTTPError as erro:
            ultimo = f"falha de rede/TLS: {erro}"
        else:
            if r.status_code == 200:
                return r.content
            if 400 <= r.status_code < 500:  # repetir não adianta: certificado recusado ou envelope errado
                raise ErroComunicacao(f"HTTP {r.status_code} do webservice: {r.text[:500]}")
            ultimo = f"HTTP {r.status_code}: {r.text[:300]}"
        if tentativa < TENTATIVAS:
            log.warning("tentativa %s/%s falhou (%s); repetindo em %ss", tentativa, TENTATIVAS, ultimo,
                        ESPERA_ENTRE_TENTATIVAS)
            time.sleep(ESPERA_ENTRE_TENTATIVAS)
    raise ErroComunicacao(ultimo or "erro desconhecido")


def consultar_por_nsu(sessao, url, ambiente, cuf_autor, cnpj, ult_nsu, nome_servico="nfe", timeout=60) -> bytes:
    """Lote seguinte ao ``ult_nsu`` ("0" traz tudo desde o início)."""
    spec = servico(nome_servico)
    criterio = f"<distNSU><ultNSU>{str(ult_nsu).zfill(15)}</ultNSU></distNSU>"
    return _pedir(sessao, url, _envelope(spec, _dist_dfe_int(spec, ambiente, cuf_autor, cnpj, criterio)), timeout)


def consultar_nsu(sessao, url, ambiente, cuf_autor, cnpj, nsu, nome_servico="nfe", timeout=60) -> bytes:
    """Um NSU concreto, para recuperar um documento que falhou."""
    spec = servico(nome_servico)
    criterio = f"<consNSU><NSU>{str(nsu).zfill(15)}</NSU></consNSU>"
    return _pedir(sessao, url, _envelope(spec, _dist_dfe_int(spec, ambiente, cuf_autor, cnpj, criterio)), timeout)


def consultar_chave(sessao, url, ambiente, cuf_autor, cnpj, chave, nome_servico="nfe", timeout=60) -> bytes:
    """Documento de uma chave de acesso conhecida."""
    spec = servico(nome_servico)
    criterio = f'<{spec["consulta_chave"]}><{spec["campo_chave"]}>{chave}</{spec["campo_chave"]}></{spec["consulta_chave"]}>'
    return _pedir(sessao, url, _envelope(spec, _dist_dfe_int(spec, ambiente, cuf_autor, cnpj, criterio)), timeout)
