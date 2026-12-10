"""Porto Velho/RO: API municipal (provedor E&L) com a DPS do leiaute NACIONAL 1.01.

O que se sabe por fontes secundárias (o pacote oficial ``Layout_EL_DPS_Nacional_V1.zip`` respondeu 403 e o swagger
municipal pede login): a prefeitura recebe a mesma DPS 1.01 da NFS-e Nacional, no endpoint municipal

* produção:    ``https://nfse-backend.portovelho.ro.gov.br/producao/api/nacional/nfse``
* homologação: ``https://nfse-backend.portovelho.ro.gov.br/producao/api/nacional/homologacao/nfse``

e autentica com um token gerado no portal da prefeitura (Configurações › Integração › Gerar Token). Por isso a DPS
reaproveita ``emissor.nfse_nacional.builder`` e o XSD nacional já instalado; nada de leiaute E&L inventado.

O que NÃO foi confirmado em manual oficial: o nome do cabeçalho HTTP do token na emissão e o corpo/retorno da API
municipal. Enquanto isso, o envio REAL fica bloqueado (:func:`cliente_real` levanta ``ErroConfiguracao``); o fluxo
inteiro (montar, assinar, validar, enviar, guardar) roda contra um cliente simulado nos testes, que assume o mesmo
contrato da Sefin Nacional (``POST /nfse`` com ``dpsXmlGZipB64``; 201 com ``chaveAcesso`` e ``nfseXmlGZipB64``).

O token vem SÓ do ambiente (``.env``): ``MOODUO_NFSE_PORTO_VELHO_TOKEN_<CNPJ>`` ou ``MOODUO_NFSE_PORTO_VELHO_TOKEN``.
Ele nunca é logado, nunca vai para o banco e não aparece em ``repr``.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os

import httpx
from lxml import etree

from ..nfse_nacional import builder as N
from ..nfse_nacional import transmitter as TN
from ..nucleo import xsd
from ..nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroTransporte
from ..nucleo.transporte import PoliticaRetentativa, _chamar, com_retentativa

log = logging.getLogger("mooduo.fiscal")
DOC_XSD = "nfse_nacional"            # a DPS é a do leiaute nacional 1.01
VAR_TOKEN = "MOODUO_NFSE_PORTO_VELHO_TOKEN"
MOTIVO_BLOQUEIO = ("Envio real à API municipal de Porto Velho bloqueado: falta o manual oficial do provedor (E&L) com o "
                   "cabeçalho HTTP do token e o formato do corpo/retorno da emissão. A DPS é montada, assinada e validada "
                   "no XSD nacional, mas não é enviada. Use a NFS-e Nacional (Configurações › Fiscal) até o manual chegar.")


def token_do_ambiente(cnpj: str) -> str:
    """Token da prefeitura lido do ambiente (sem valor padrão). Não loga nem devolve em mensagem de erro."""
    t = (os.environ.get(f"{VAR_TOKEN}_{cnpj}") or os.environ.get(VAR_TOKEN) or "").strip()
    if not t:
        raise ErroConfiguracao(f"Falta o token da prefeitura de Porto Velho no .env ({VAR_TOKEN}_<CNPJ> ou {VAR_TOKEN}). "
                               "Ele é gerado no portal da prefeitura: Configurações › Integração › Gerar Token.")
    return t


class ClientePortoVelho:
    """Cliente REST da API municipal. ``cabecalho_token`` é o nome do cabeçalho HTTP do token: sem manual oficial ele
    não tem valor padrão, e por isso só o cliente simulado dos testes o informa."""

    def __init__(self, sessao: httpx.Client, base_url: str, *, token: str, cabecalho_token: str, timeout: float = 60,
                 dormir=None):
        if not token or not cabecalho_token:
            raise ErroConfiguracao("cliente de Porto Velho sem token ou sem o nome do cabeçalho do token")
        self.sessao = sessao
        self.base = base_url.rstrip("/")
        self._token = token
        self._cabecalho = cabecalho_token
        self.timeout = timeout
        self._dormir = dormir

    def __repr__(self) -> str:
        return f"ClientePortoVelho({self.base!r}, token=***)"

    def _req(self, metodo: str, caminho: str, *, repetir: bool, **kw) -> tuple[httpx.Response, int]:
        url = f"{self.base}/{caminho.lstrip('/')}"
        headers = {"Accept": "application/json", self._cabecalho: self._token}
        politica = PoliticaRetentativa() if repetir else PoliticaRetentativa(tentativas=1)
        extra = {"dormir": self._dormir} if self._dormir else {}
        return com_retentativa(lambda: _chamar(self.sessao, metodo, url, headers=headers, timeout=self.timeout, **kw),
                               politica, **extra)

    def post_json(self, caminho: str, corpo: dict):
        try:
            r, n = self._req("POST", caminho, repetir=False, json=corpo)
        except ErroTransporte as erro:
            if erro.status and 400 <= erro.status < 500 and erro.status != 429:
                return erro.status, erro.detalhe, 1
            raise
        return r.status_code, r.text, n


def cliente_real(sessao, ambiente: int, cnpj: str) -> ClientePortoVelho:
    """Cliente da API real. Bloqueado até haver manual oficial do cabeçalho do token (ver ``MOTIVO_BLOQUEIO``)."""
    raise ErroConfiguracao(MOTIVO_BLOQUEIO)


def emitir(dps: N.DPS, assinador, cli: ClientePortoVelho, repo, *, permitir_producao: bool = False,
           em: dt.date | None = None) -> TN.Resultado:
    """DPS nacional 1.01 → assinar → validar no XSD nacional → ``POST /nfse`` no endpoint municipal → guardar."""
    if dps.ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("emissão em PRODUÇÃO bloqueada: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    el, id_dps = N.montar(dps)
    anterior = repo.buscar(id_dps)
    if anterior and anterior.get("situacao") == "autorizada":
        return TN.Resultado(id_dps, anterior.get("chave_acesso", ""), "autorizada", anterior.get("xml_autorizado", b""),
                            adotado_da_consulta=True)
    TN.assinar_dps(el, assinador, em=em)
    xsd.validar(el, DOC_XSD, "dps", em=em)
    xml = etree.tostring(el, xml_declaration=False, encoding="UTF-8")
    repo.gravar(id_dps, situacao="assinada", xml_assinado=xml, ambiente=dps.ambiente, numero=dps.numero, serie=dps.serie)
    try:
        status, corpo, tentativas = cli.post_json("/nfse", {"dpsXmlGZipB64": TN.compactar(xml)})
    except ErroTransporte as erro:
        repo.registrar_tentativa(id_dps, "emissao", motivo=f"HTTP {erro.status or '?'}: {str(erro)[:300]}", http=1)
        raise
    if status not in (200, 201):
        codigo, descricao, detalhe = TN._erros(corpo)
        repo.registrar_tentativa(id_dps, "emissao", motivo=f"{codigo}: {descricao}"[:500], http=tentativas)
        repo.gravar(id_dps, situacao="rejeitada", motivo=f"{codigo}: {descricao}"[:500])
        raise ErroRejeicao(codigo, descricao, detalhe)
    j = json.loads(corpo)
    chave = j["chaveAcesso"]
    xml_nfse = TN.descompactar(j["nfseXmlGZipB64"])
    xsd.validar(etree.fromstring(xml_nfse), DOC_XSD, "nfse", em=em)
    repo.registrar_tentativa(id_dps, "emissao", motivo="NFS-e gerada", http=tentativas)
    repo.gravar(id_dps, situacao="autorizada", chave_acesso=chave, xml_autorizado=xml_nfse, motivo="NFS-e gerada")
    return TN.Resultado(id_dps, chave, "autorizada", xml_nfse, False, tentativas)


def cancelar(assinador, cli: ClientePortoVelho, *, ambiente: int, cnpj: str, chave: str, cod_motivo: str, motivo: str,
             confirmado: bool = False, permitir_producao: bool = False, em=None) -> bytes:
    """Evento 101101 (leiaute nacional) no endpoint municipal. Irreversível: exige ``confirmado=True``."""
    if not confirmado:
        raise ErroConfiguracao("cancelamento é irreversível: passe confirmado=True após a decisão do responsável.")
    if ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("cancelamento em PRODUÇÃO bloqueado: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    from ..nucleo import assinatura
    from ..nucleo.matriz import pacote_vigente

    ped, ident = TN.montar_cancelamento(ambiente, cnpj, chave, cod_motivo, motivo, em=em)
    assinatura.assinar(ped, id_referencia=ident, assinador=assinador, algoritmo=pacote_vigente(DOC_XSD, em).algoritmo_assinatura)
    xsd.validar(ped, DOC_XSD, "evento", em=em)
    status, corpo, _ = cli.post_json(f"/nfse/{chave}/eventos",
                                     {"pedidoRegistroEventoXmlGZipB64": TN.compactar(etree.tostring(ped))})
    if status not in (200, 201):
        codigo, descricao, detalhe = TN._erros(corpo)
        raise ErroRejeicao(codigo, descricao, detalhe)
    return TN.descompactar(json.loads(corpo)["eventoXmlGZipB64"])
