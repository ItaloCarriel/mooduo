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
meia-noite em que um pacote começa (``janela_virada``: 22h da véspera às 2h do dia, no fuso da empresa OU no horário
de Brasília, que é o da SEFAZ), o XML é validado também no outro pacote (``validator.validar_transmissao``). Se o
pacote novo tem ``janela_estrita: true``, recusa no outro pacote bloqueia a transmissão; sem a marca, vira aviso
registrado. Ver docs/fiscal/ETAPA1_PL010I.md.

Raio de um erro de carga: erro de nível/vigência em ``nfe``/``nfce`` bloqueia só esses dois documentos (CT-e, MDF-e e
NFS-e continuam). ``emissor/checagem.py`` (``python -m mooduo checar-fiscal``) carrega a matriz e confere os XSD no
build da imagem e antes do deploy: quem falha é o deploy, não o caixa.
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
# A SEFAZ vira no horário de Brasília: a janela vale também nesse fuso (no AC, UTC-5, 00:00 BRT = 22:00 local).
FUSO_SEFAZ = ZoneInfo("America/Sao_Paulo")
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
    janela_estrita: bool = False      # virada que COMEÇA neste pacote: recusa no outro pacote, na janela, bloqueia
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


def _janela_estrita(doc: str, p: dict, caminho: str) -> bool:
    v = p.get("janela_estrita", False)
    if not isinstance(v, bool):
        raise ErroConfiguracao(f"matriz de versões {caminho}: {doc}/{p.get('id')} com 'janela_estrita' inválido: {v!r} "
                               "(true ou false)")
    return v


# Matriz com estrutura errada (pacote sem ``id``, documento sem ``versao_leiaute``, data inválida, seção que não é
# mapa/lista): vira ErroConfiguracao, nunca KeyError/TypeError solto. Na tela do PDV isso é mensagem e a venda paga
# fica sem documento fiscal, pendente (nunca erro 500).
ERROS_DE_ESTRUTURA = (KeyError, TypeError, ValueError, AttributeError)


def _estrutura_invalida(onde: str, exc: Exception) -> ErroConfiguracao:
    o_que = f"falta o campo {exc.args[0]!r}" if isinstance(exc, KeyError) and exc.args else f"{type(exc).__name__}: {exc}"
    return ErroConfiguracao(f"matriz de versões {onde} com estrutura inválida ({o_que})")


def _pacotes_do_documento(doc: str, d: dict, caminho: str) -> list[Pacote]:
    try:
        return _montar_pacotes(doc, d, caminho)
    except ErroConfiguracao:
        raise
    except ERROS_DE_ESTRUTURA as exc:
        raise _estrutura_invalida(f"{caminho}: {doc}", exc) from exc


def _montar_pacotes(doc: str, d: dict, caminho: str) -> list[Pacote]:
    pacotes = [Pacote(documento=doc, id=p["id"], nt=str(p.get("nt", "")), vigencia_inicio=_data(p.get("vigencia_inicio")),
                      vigencia_fim=_data(p.get("vigencia_fim")), xsd=p.get("xsd") or {},
                      verificar=bool(p.get("verificar")), versao_leiaute=str(d["versao_leiaute"]),
                      algoritmo_assinatura=d["algoritmo_assinatura"], elemento_assinado=d["elemento_assinado"],
                      namespace=d["namespace"], rotulo=d.get("rotulo", doc),
                      pasta_documento=d.get("pasta_documento", ""),
                      normalizar_regex=bool(d.get("normalizar_regex")), nivel_rtc=_nivel_rtc(doc, p, caminho),
                      janela_estrita=_janela_estrita(doc, p, caminho))
               for p in d.get("pacotes") or []]
    if doc in DOCUMENTOS_RTC:
        _validar_vigencias(doc, pacotes, caminho)
    # mais recente primeiro: a vigência com início mais tarde que já começou é a que vale
    return sorted(pacotes, key=lambda p: p.vigencia_inicio or dt.date.min, reverse=True)


@lru_cache(maxsize=4)
def _carregar(caminho: str) -> tuple[dict[str, list[Pacote]], dict[str, str]]:
    """(pacotes por documento, erro de carga por documento). Erro de nível/vigência em ``nfe``/``nfce`` (ou nfe e
    nfce diferentes) fica registrado para OS DOIS e é levantado só quando alguém pede um deles: CT-e, MDF-e e NFS-e
    continuam emitindo. Erro em outro documento ou no arquivo (ausente, ilegível, sem ``documentos``) continua derrubando
    a carga inteira, sempre como ErroConfiguracao (ErroFiscal): quem chama mostra a mensagem, não estoura."""
    try:
        with open(caminho, encoding="utf-8") as f:
            bruto = yaml.safe_load(f) or {}
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ErroConfiguracao(f"matriz de versões {caminho} não pôde ser lida ({type(exc).__name__}: {exc})") from exc
    documentos = bruto.get("documentos") if isinstance(bruto, dict) else None
    if not isinstance(documentos, dict) or not documentos:
        raise ErroConfiguracao(f"matriz de versões {caminho} sem a seção 'documentos' (mapa documento -> pacotes)")
    saida: dict[str, list[Pacote]] = {}
    erros: dict[str, str] = {}
    for doc, d in documentos.items():
        try:
            saida[doc] = _pacotes_do_documento(doc, d, caminho)
        except ErroConfiguracao as exc:
            if doc not in DOCUMENTOS_RTC:
                raise
            saida[doc], erros[doc] = [], str(exc)
    if not erros:
        try:
            _validar_nfe_nfce_iguais(saida, caminho)
        except ErroConfiguracao as exc:
            erros = {doc: str(exc) for doc in DOCUMENTOS_RTC}
    if erros:                                   # erro num dos dois bloqueia os dois (viram juntos)
        primeiro = next(iter(erros.values()))
        for doc in DOCUMENTOS_RTC:
            if doc in saida:
                erros.setdefault(doc, primeiro)
    return saida, erros


def _validar_nfe_nfce_iguais(saida: dict[str, list[Pacote]], caminho: str) -> None:
    """``nfe`` e ``nfce`` precisam virar no mesmo dia e com o mesmo nível: a NFC-e usa o pacote da NF-e (mesma pasta) e
    a guarda do IBS/CBS pergunta o pacote do próprio documento. Datas ou níveis diferentes = erro na carga."""
    if not all(d in saida for d in DOCUMENTOS_RTC):
        return

    def _f(d):
        return d.isoformat() if d else "-"

    linhas = {doc: [(p.vigencia_inicio, p.vigencia_fim, p.nivel_rtc, p.janela_estrita)
                    for p in sorted(saida[doc], key=lambda p: p.vigencia_inicio or dt.date.min)]
              for doc in DOCUMENTOS_RTC}
    a, b = (linhas[d] for d in DOCUMENTOS_RTC)
    if a != b:
        txt = {d: ", ".join(f"{_f(i)}..{_f(f)} (nivel {n}{', janela estrita' if e else ''})" for i, f, n, e in linhas[d])
               for d in DOCUMENTOS_RTC}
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


def caminho_matriz() -> str:
    # vazio = a matriz do repositório (o docker-compose repassa a variável mesmo quando não definida)
    return os.getenv("MOODUO_FISCAL_MATRIZ") or str(PASTA_CONFIG / "matriz_versoes.yaml")


def matriz() -> dict[str, list[Pacote]]:
    return _carregar(caminho_matriz())[0]


def erros_de_carga() -> dict[str, str]:
    """Documentos bloqueados por erro de configuração na matriz (só nfe/nfce): documento -> mensagem."""
    return dict(_carregar(caminho_matriz())[1])


def documentos() -> list[str]:
    return sorted(matriz())


def pacotes(documento: str) -> list[Pacote]:
    saida, erros = _carregar(caminho_matriz())
    if documento in erros:
        raise ErroConfiguracao(erros[documento])
    try:
        return saida[documento]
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


@dataclass(frozen=True)
class Janela:
    """Momento dentro da janela de uma virada. ``vigente`` é o pacote do dia no fuso do momento (o que vale);
    ``outro`` é o do outro lado da virada; ``novo`` é o que começa nela, e ``estrita`` vem dele."""
    vigente: Pacote
    outro: Pacote
    novo: Pacote
    estrita: bool
    fuso: str


def _na_janela(inicio: dt.date, momento: dt.datetime, fuso) -> bool:
    virada = dt.datetime.combine(inicio, dt.time(0), fuso)
    return virada - JANELA_VIRADA_ANTES <= momento < virada + JANELA_VIRADA_DEPOIS


def janela_virada(documento: str, momento) -> Janela | None:
    """Janela de virada: das 22h da véspera às 2h do dia em que um pacote começa, no fuso do ``momento`` (o da
    empresa) OU no horário de Brasília (``FUSO_SEFAZ``). Fora dela, ou com ``momento`` sem hora/fuso, ``None``."""
    if not isinstance(momento, dt.datetime) or momento.tzinfo is None:
        return None
    lista = pacotes(documento)
    vigente = pacote_vigente(documento, momento)
    for p in lista:
        if p.vigencia_inicio is None:
            continue
        fuso = next((f for f in (momento.tzinfo, FUSO_SEFAZ) if _na_janela(p.vigencia_inicio, momento, f)), None)
        if fuso is None:
            continue
        vespera = p.vigencia_inicio - dt.timedelta(days=1)
        anterior = next((q for q in lista if q is not p and q.vigente_em(vespera)), None)
        if anterior is None:
            continue
        if vigente is p:
            outro = anterior
        elif vigente is anterior:
            outro = p
        else:
            continue
        return Janela(vigente, outro, p, p.janela_estrita, str(getattr(fuso, "key", fuso)))
    return None


def pacote_da_janela(documento: str, momento) -> Pacote | None:
    """O OUTRO pacote quando ``momento`` está na janela de virada (ver :func:`janela_virada`); senão ``None``."""
    j = janela_virada(documento, momento)
    return j.outro if j else None


def inicio_ibscbs(documento: str = "nfe") -> dt.date | None:
    """Primeiro dia em que a matriz tem um pacote com IBS/CBS (``nivel_rtc >= NIVEL_RTC_IBSCBS``)."""
    datas = [p.vigencia_inicio or dt.date.min for p in pacotes(documento) if (p.nivel_rtc or 0) >= NIVEL_RTC_IBSCBS]
    return min(datas) if datas else None
