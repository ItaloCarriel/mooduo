"""Matriz de versões: qual pacote XSD / leiaute vale para cada documento numa data.

Lê ``config/matriz_versoes.yaml``. A matriz é dado de configuração e pode ser substituída por um arquivo da
empresa (``MOODUO_FISCAL_MATRIZ``) sem tocar no código.
"""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from .erros import ErroConfiguracao

PASTA_CONFIG = Path(__file__).resolve().parent.parent / "config"
PASTA_XSD = Path(os.getenv("MOODUO_FISCAL_XSD", str(Path(__file__).resolve().parent.parent / "xsd")))


@dataclass(frozen=True)
class Pacote:
    documento: str
    id: str
    nt: str
    vigencia_inicio: dt.date | None
    vigencia_fim: dt.date | None
    xsd: dict
    verificar: bool
    versao_leiaute: str
    algoritmo_assinatura: str
    elemento_assinado: str
    namespace: str
    rotulo: str = ""
    pasta_documento: str = ""
    normalizar_regex: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def pasta(self) -> Path:
        return PASTA_XSD / (self.pasta_documento or self.documento) / self.id

    def vigente_em(self, dia: dt.date) -> bool:
        return ((self.vigencia_inicio is None or self.vigencia_inicio <= dia)
                and (self.vigencia_fim is None or dia <= self.vigencia_fim))


def _data(v) -> dt.date | None:
    if v in (None, ""):
        return None
    return v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v))


@lru_cache(maxsize=4)
def _carregar(caminho: str) -> dict[str, list[Pacote]]:
    with open(caminho, encoding="utf-8") as f:
        bruto = yaml.safe_load(f) or {}
    saida: dict[str, list[Pacote]] = {}
    for doc, d in (bruto.get("documentos") or {}).items():
        pacotes = [Pacote(documento=doc, id=p["id"], nt=str(p.get("nt", "")), vigencia_inicio=_data(p.get("vigencia_inicio")),
                          vigencia_fim=_data(p.get("vigencia_fim")), xsd=p.get("xsd") or {},
                          verificar=bool(p.get("verificar")), versao_leiaute=str(d["versao_leiaute"]),
                          algoritmo_assinatura=d["algoritmo_assinatura"], elemento_assinado=d["elemento_assinado"],
                          namespace=d["namespace"], rotulo=d.get("rotulo", doc),
                          pasta_documento=d.get("pasta_documento", ""),
                          normalizar_regex=bool(d.get("normalizar_regex")))
                   for p in d.get("pacotes") or []]
        # mais recente primeiro: a vigência com início mais tarde que já começou é a que vale
        saida[doc] = sorted(pacotes, key=lambda p: p.vigencia_inicio or dt.date.min, reverse=True)
    return saida


def matriz() -> dict[str, list[Pacote]]:
    return _carregar(os.getenv("MOODUO_FISCAL_MATRIZ", str(PASTA_CONFIG / "matriz_versoes.yaml")))


def documentos() -> list[str]:
    return sorted(matriz())


def pacotes(documento: str) -> list[Pacote]:
    try:
        return matriz()[documento]
    except KeyError:
        raise ErroConfiguracao(f"documento fiscal sem entrada na matriz de versões: {documento!r}") from None


def pacote_vigente(documento: str, em: dt.date | None = None, *, forcar: str | None = None) -> Pacote:
    """Pacote que vale em ``em`` (hoje, por padrão). ``forcar`` escolhe um pacote pelo id (ex.: homologar o
    leiaute da Reforma Tributária antes da vigência)."""
    lista = pacotes(documento)
    if forcar:
        for p in lista:
            if p.id == forcar:
                return p
        raise ErroConfiguracao(f"{documento}: pacote {forcar!r} não existe na matriz (há: {[p.id for p in lista]})")
    dia = em or dt.date.today()
    for p in lista:
        if p.vigente_em(dia):
            return p
    raise ErroConfiguracao(f"{documento}: nenhum pacote vigente em {dia:%d/%m/%Y}")
