"""Matriz de versões: qual pacote XSD / leiaute vale para cada documento numa data.

Lê ``config/matriz_versoes.yaml``. A matriz é dado de configuração e pode ser substituída por um arquivo da
empresa (``MOODUO_FISCAL_MATRIZ``) sem tocar no código.

Nível da Reforma Tributária (``nivel_rtc``): obrigatório em todo pacote de ``nfe`` e ``nfce``. 0 = leiaute sem
IBS/CBS (PL_009g); 1 = primeiro leiaute com IBS/CBS (PL_010h); 2 = PL_010i; pacotes futuros >= 2. Quem decide se
gera IBS/CBS pergunta ``nivel_rtc >= NIVEL_RTC_IBSCBS`` e nunca o NOME do pacote. A carga da matriz levanta
:class:`ErroConfiguracao` (erro alto, não ``False`` silencioso) se o nível faltar, não for inteiro >= 0, diminuir no
tempo, ou se houver lacuna/sobreposição de vigência entre os pacotes desses documentos, ou se ``nfe`` e ``nfce``
tiverem vigências (ou níveis) diferentes: a NFC-e usa o leiaute da NF-e e a virada é a mesma para as duas.

Data que escolhe o pacote: a da TRANSMISSÃO/VALIDAÇÃO, no fuso da empresa (``momento_transmissao(env)``), e não o
dhEmi. ``pacote_vigente`` aceita ``date`` ou ``datetime`` com fuso (vale a data no fuso do próprio valor); sem data,
usa ``agora()`` no fuso padrão (``mooduo.clock``: TZ do processo ou America/Manaus), nunca ``date.today()``. Perto da
meia-noite em que um pacote começa (``pacote_da_janela``: 22h da véspera às 2h do dia), o XML é validado nos dois
pacotes antes de transmitir (``validator.validar_transmissao``). Ver docs/fiscal/ETAPA1_PL010I.md.
"""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from .erros import ErroConfiguracao

PASTA_CONFIG = Path(__file__).resolve().parent.parent / "config"
# Documentos em que a matriz carrega o nível da Reforma Tributária e é validada na carga.
DOCUMENTOS_RTC = ("nfe", "nfce")
# Nível mínimo do pacote vigente para gerar o grupo IBS/CBS (CRT 3).
NIVEL_RTC_IBSCBS = 1
# Janela de virada: das 22h da véspera às 2h do dia em que um pacote começa (no fuso do momento da transmissão).
JANELA_VIRADA_ANTES = dt.timedelta(hours=2)
JANELA_VIRADA_DEPOIS = dt.timedelta(hours=2)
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
    nivel_rtc: int | None = None      # só nfe/nfce (obrigatório lá); None nos demais documentos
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


def _nivel_rtc(doc: str, p: dict, caminho: str) -> int | None:
    if doc not in DOCUMENTOS_RTC:
        return None
    if "nivel_rtc" not in p:
        raise ErroConfiguracao(f"matriz de versões {caminho}: {doc}/{p.get('id')} sem 'nivel_rtc' (obrigatório em "
                               f"{'/'.join(DOCUMENTOS_RTC)}: 0 = sem IBS/CBS, 1 = PL_010h, 2 = PL_010i...)")
    n = p["nivel_rtc"]
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ErroConfiguracao(f"matriz de versões {caminho}: {doc}/{p.get('id')} com 'nivel_rtc' inválido: {n!r} "
                               "(inteiro >= 0)")
    return n


def _validar_vigencias(doc: str, pacotes: list[Pacote], caminho: str) -> None:
    """Nos documentos da RTC: um e só um pacote por dia (sem lacuna nem sobreposição) e nível que nunca diminui."""
    ordem = sorted(pacotes, key=lambda p: p.vigencia_inicio or dt.date.min)
    for p in ordem:
        if p.vigencia_inicio and p.vigencia_fim and p.vigencia_fim < p.vigencia_inicio:
            raise ErroConfiguracao(f"matriz de versões {caminho}: {doc}/{p.id} termina antes de começar")
    for a, b in zip(ordem, ordem[1:]):
        if b.vigencia_inicio is None or a.vigencia_fim is None or a.vigencia_fim >= b.vigencia_inicio:
            raise ErroConfiguracao(f"matriz de versões {caminho}: {doc}: vigências de {a.id} e {b.id} se sobrepõem "
                                   f"({a.id} precisa de vigencia_fim anterior ao início de {b.id})")
        if a.vigencia_fim + dt.timedelta(days=1) != b.vigencia_inicio:
            raise ErroConfiguracao(f"matriz de versões {caminho}: {doc}: lacuna entre {a.id} (fim {a.vigencia_fim}) e "
                                   f"{b.id} (início {b.vigencia_inicio}); nenhum pacote valeria nesses dias")
        if (b.nivel_rtc or 0) < (a.nivel_rtc or 0):
            raise ErroConfiguracao(f"matriz de versões {caminho}: {doc}: nivel_rtc diminui de {a.id} ({a.nivel_rtc}) "
                                   f"para {b.id} ({b.nivel_rtc}); um pacote novo não pode desligar o IBS/CBS")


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
                          normalizar_regex=bool(d.get("normalizar_regex")), nivel_rtc=_nivel_rtc(doc, p, caminho))
                   for p in d.get("pacotes") or []]
        if doc in DOCUMENTOS_RTC:
            _validar_vigencias(doc, pacotes, caminho)
        # mais recente primeiro: a vigência com início mais tarde que já começou é a que vale
        saida[doc] = sorted(pacotes, key=lambda p: p.vigencia_inicio or dt.date.min, reverse=True)
    _validar_nfe_nfce_iguais(saida, caminho)
    return saida


def _validar_nfe_nfce_iguais(saida: dict[str, list[Pacote]], caminho: str) -> None:
    """``nfe`` e ``nfce`` precisam virar no mesmo dia e com o mesmo nível: a NFC-e usa o pacote da NF-e (mesma pasta) e
    a guarda do IBS/CBS pergunta o pacote do próprio documento. Datas ou níveis diferentes = erro na carga."""
    if not all(d in saida for d in DOCUMENTOS_RTC):
        return

    def _f(d):
        return d.isoformat() if d else "-"

    linhas = {doc: [(p.vigencia_inicio, p.vigencia_fim, p.nivel_rtc)
                    for p in sorted(saida[doc], key=lambda p: p.vigencia_inicio or dt.date.min)]
              for doc in DOCUMENTOS_RTC}
    a, b = (linhas[d] for d in DOCUMENTOS_RTC)
    if a != b:
        txt = {d: ", ".join(f"{_f(i)}..{_f(f)} (nivel {n})" for i, f, n in linhas[d]) for d in DOCUMENTOS_RTC}
        raise ErroConfiguracao(f"matriz de versões {caminho}: nfe e nfce com vigências diferentes; a NFC-e usa o "
                               f"leiaute da NF-e e as duas viram no mesmo dia. nfe: {txt['nfe']} | nfce: {txt['nfce']}")


def fuso_padrao():
    """Fuso usado quando quem chama não informa a empresa: o de ``mooduo.clock`` (TZ do processo ou America/Manaus)."""
    try:
        from mooduo import clock

        return clock.fuso(None)
    except Exception:  # noqa: BLE001 — emissor usado fora do pacote mooduo
        try:
            return ZoneInfo(os.environ.get("TZ") or "America/Manaus")
        except Exception:  # noqa: BLE001
            return ZoneInfo("America/Manaus")


def agora(fuso=None) -> dt.datetime:
    """Agora, com fuso (o informado ou o padrão). É o momento da transmissão quando ninguém informa outro."""
    return dt.datetime.now(dt.timezone.utc).astimezone(fuso or fuso_padrao())


def momento_transmissao(env=None) -> dt.datetime:
    """Momento da transmissão/validação no fuso da empresa do ``env`` (``clock.fuso(env)``). É ESTA data que escolhe
    o pacote XSD (não o dhEmi): uma NFC-e em contingência de 13/12 transmitida em 14/12 valida no pacote de 14/12."""
    try:
        from mooduo import clock

        fuso = clock.fuso(env)
    except Exception:  # noqa: BLE001
        fuso = None
    return agora(fuso)


def dia_de(em=None) -> dt.date:
    """Data que escolhe o pacote. ``datetime`` com fuso: a data no fuso do próprio valor (passe-o no fuso da empresa,
    como faz ``momento_transmissao``); ``datetime`` sem fuso: a data dele; ``None``: hoje em ``agora()``."""
    if em is None:
        return agora().date()
    if isinstance(em, dt.datetime):
        return em.date()
    return em


def matriz() -> dict[str, list[Pacote]]:
    # vazio = a matriz do repositório (o docker-compose repassa a variável mesmo quando não definida)
    return _carregar(os.getenv("MOODUO_FISCAL_MATRIZ") or str(PASTA_CONFIG / "matriz_versoes.yaml"))


def documentos() -> list[str]:
    return sorted(matriz())


def pacotes(documento: str) -> list[Pacote]:
    try:
        return matriz()[documento]
    except KeyError:
        raise ErroConfiguracao(f"documento fiscal sem entrada na matriz de versões: {documento!r}") from None


def pacote_vigente(documento: str, em: dt.date | dt.datetime | None = None, *, forcar: str | None = None) -> Pacote:
    """Pacote que vale em ``em`` (data ou momento da transmissão; hoje no fuso padrão, se ``None``). ``forcar`` escolhe
    um pacote pelo id (ex.: homologar o leiaute da Reforma Tributária antes da vigência)."""
    lista = pacotes(documento)
    if forcar:
        for p in lista:
            if p.id == forcar:
                return p
        raise ErroConfiguracao(f"{documento}: pacote {forcar!r} não existe na matriz (há: {[p.id for p in lista]})")
    dia = dia_de(em)
    for p in lista:
        if p.vigente_em(dia):
            return p
    raise ErroConfiguracao(f"{documento}: nenhum pacote vigente em {dia:%d/%m/%Y}")


def pacote_da_janela(documento: str, momento) -> Pacote | None:
    """Na janela de virada (das 22h da véspera às 2h do dia em que um pacote começa, no fuso do ``momento``), o OUTRO
    pacote: o que está para entrar (antes da meia-noite) ou o que acabou de sair (depois). Fora da janela, ou com
    ``momento`` sem hora/fuso, ``None``."""
    if not isinstance(momento, dt.datetime) or momento.tzinfo is None:
        return None
    lista = pacotes(documento)
    vigente = pacote_vigente(documento, momento)
    for p in lista:
        if p.vigencia_inicio is None:
            continue
        virada = dt.datetime.combine(p.vigencia_inicio, dt.time(0), momento.tzinfo)
        if not (virada - JANELA_VIRADA_ANTES <= momento < virada + JANELA_VIRADA_DEPOIS):
            continue
        if p is not vigente:
            return p
        vespera = p.vigencia_inicio - dt.timedelta(days=1)
        return next((q for q in lista if q is not p and q.vigente_em(vespera)), None)
    return None


def inicio_ibscbs(documento: str = "nfe") -> dt.date | None:
    """Primeiro dia em que a matriz tem um pacote com IBS/CBS (``nivel_rtc >= NIVEL_RTC_IBSCBS``)."""
    datas = [p.vigencia_inicio or dt.date.min for p in pacotes(documento) if (p.nivel_rtc or 0) >= NIVEL_RTC_IBSCBS]
    return min(datas) if datas else None
