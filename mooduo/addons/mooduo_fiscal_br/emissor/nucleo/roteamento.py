"""Roteamento por UF: documento + UF + serviço + ambiente -> URL do autorizador.

Lê ``config/autorizadores.yaml``. Palpite nunca: UF sem entrada levanta ``ErroConfiguracao``; URL ainda não
conferida (``verificado: false``) só é entregue em homologação e é recusada em produção.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

import yaml

from mooduo.config import MENSAGEM_TRAVA_FISCAL, ambiente_fiscal_travado

from .erros import ErroConfiguracao
from .matriz import PASTA_CONFIG

PRODUCAO, HOMOLOGACAO = 1, 2


@dataclass(frozen=True)
class Destino:
    url: str
    autorizador: str
    verificado: bool


@lru_cache(maxsize=4)
def _tabela(caminho: str) -> dict:
    with open(caminho, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def tabela() -> dict:
    return _tabela(os.getenv("MOODUO_FISCAL_AUTORIZADORES", str(PASTA_CONFIG / "autorizadores.yaml")))


def autorizador_da_uf(documento: str, uf: str) -> tuple[str, bool]:
    """``(autorizador, verificado)`` da UF. ``verificado`` é falso se a própria UF ou o endereço está por conferir."""
    entrada = (tabela().get("uf_autorizador") or {}).get(documento, {}).get(uf.upper())
    if not entrada:
        raise ErroConfiguracao(f"{documento}: nenhum autorizador configurado para a UF {uf.upper()}. Preencha "
                               "uf_autorizador em emissor/config/autorizadores.yaml a partir da Relação de "
                               "Webservices oficial.")
    return entrada["autorizador"], not entrada.get("verificar", False)


def destino(documento: str, uf: str, servico: str, ambiente: int, *, autorizador: str | None = None) -> Destino:
    """URL do ``servico`` (autorizacao, retautorizacao, consulta, status, evento, inutilizacao...)."""
    if ambiente not in (PRODUCAO, HOMOLOGACAO):
        raise ErroConfiguracao(f"ambiente inválido: {ambiente!r} (1 = produção, 2 = homologação)")
    if ambiente == PRODUCAO and ambiente_fiscal_travado():
        raise ErroConfiguracao(MENSAGEM_TRAVA_FISCAL)
    uf_ok = True
    if autorizador is None:
        autorizador, uf_ok = autorizador_da_uf(documento, uf)
    bloco = ((tabela().get("autorizadores") or {}).get(autorizador) or {}).get(documento)
    if not bloco or not bloco.get(ambiente):
        raise ErroConfiguracao(f"{documento}: o autorizador {autorizador} não tem URLs configuradas para o "
                               f"ambiente {ambiente}.")
    url = bloco[ambiente].get(servico)
    if not url:
        raise ErroConfiguracao(f"{documento}: o autorizador {autorizador} não tem o serviço {servico!r}.")
    verificado = bool(bloco.get("verificado")) and uf_ok
    if ambiente == PRODUCAO and not verificado:
        raise ErroConfiguracao(f"{documento}/{autorizador}/{servico}: URL ainda não conferida na Relação de "
                               "Webservices oficial; produção bloqueada. Confira e marque verificado: true em "
                               "emissor/config/autorizadores.yaml.")
    return Destino(url=url, autorizador=autorizador, verificado=verificado)


@dataclass(frozen=True)
class UrlsQrcode:
    qr: str
    consulta: str
    autorizador: str


def urls_qrcode(documento: str, uf: str, ambiente: int) -> UrlsQrcode:
    """URL do QR Code e da consulta por chave da NFC-e, por autorizador da UF (MOC / portal da SEFAZ)."""
    if ambiente not in (PRODUCAO, HOMOLOGACAO):
        raise ErroConfiguracao(f"ambiente inválido: {ambiente!r} (1 = produção, 2 = homologação)")
    if ambiente == PRODUCAO and ambiente_fiscal_travado():
        raise ErroConfiguracao(MENSAGEM_TRAVA_FISCAL)
    autorizador, uf_ok = autorizador_da_uf(documento, uf)
    bloco = ((tabela().get("autorizadores") or {}).get(autorizador) or {}).get(documento) or {}
    # a SEFAZ confere o endereço do QR Code com o que a UF cadastrou (rejeição 395): o da UF vale mais que o do autorizador
    da_uf = (((tabela().get("qrcode_uf") or {}).get(documento) or {}).get((uf or "").upper()) or {})
    qr = (da_uf.get("qrcode") or {}).get(ambiente) or (bloco.get("qrcode") or {}).get(ambiente)
    consulta = (da_uf.get("consulta_chave") or {}).get(ambiente) or (bloco.get("consulta_chave") or {}).get(ambiente)
    if not qr or not consulta:
        raise ErroConfiguracao(f"{documento}: o autorizador {autorizador} não tem URL de QR Code/consulta "
                               f"para o ambiente {ambiente}. Preencha qrcode e consulta_chave em autorizadores.yaml.")
    verificado = bool(bloco.get("verificado")) and uf_ok
    if ambiente == PRODUCAO and not verificado:
        raise ErroConfiguracao(f"{documento}/{autorizador}: URL do QR Code ainda não conferida; produção bloqueada.")
    return UrlsQrcode(qr=qr, consulta=consulta, autorizador=autorizador)


def contingencias(documento: str) -> list[str]:
    return list((tabela().get("contingencia") or {}).get(documento, []))


def base_rest(documento: str, ambiente: int) -> Destino:
    """URL-base da API REST do documento (NFS-e Nacional). Produção só com URL conferida."""
    if ambiente not in (PRODUCAO, HOMOLOGACAO):
        raise ErroConfiguracao(f"ambiente inválido: {ambiente!r} (1 = produção, 2 = homologação)")
    if ambiente == PRODUCAO and ambiente_fiscal_travado():
        raise ErroConfiguracao(MENSAGEM_TRAVA_FISCAL)
    e = ((tabela().get("rest") or {}).get(documento) or {}).get(ambiente)
    if not e:
        raise ErroConfiguracao(f"{documento}: sem URL REST configurada para o ambiente {ambiente}")
    if ambiente == PRODUCAO and not e.get("verificado"):
        raise ErroConfiguracao(f"{documento}: URL REST de produção ainda não conferida no swagger oficial; bloqueada.")
    return Destino(url=e["url"], autorizador="ADN/SEFIN", verificado=bool(e.get("verificado")))
