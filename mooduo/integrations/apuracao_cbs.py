"""Cliente interno (não ativado) para Apuração Assistida da CBS — Receita Integra.

O escopo e o controle de solicitações são dependências de servidor, nunca dados
livres vindos do navegador. Nenhuma rotina do ERP importa este módulo ainda.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Callable, Protocol
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx


_ORIGEM = "https://api.receitafederal.gov.br"
_TIMEOUT = {"connect": 10.0, "read": 30.0, "write": 10.0, "pool": 10.0}
_TICKET = re.compile(r"[A-Za-z0-9._-]{1,200}", re.ASCII)
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", re.ASCII)
_CNPJ = re.compile(r"[0-9]{8}", re.ASCII)
_NI_CONSUMIDOR = re.compile(r"(?:[0-9]{11}|[0-9]{14})", re.ASCII)
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*", re.ASCII)


class AmbienteCBS(StrEnum):
    RESTRITO = "prr-apuracao-cbs"
    PRODUCAO = "apuracao-cbs"


class TipoConsultaCBS(StrEnum):
    DEBITOS = "debitos"
    CREDITOS = "creditos"
    PAGAMENTOS = "pagamentos"
    RECOLHIMENTOS = "recolhimentos"


class SituacaoCBS(StrEnum):
    PENDENTE = "PENDENTE"
    EM_PROCESSAMENTO = "EM_PROCESSAMENTO"
    CONCLUIDA = "CONCLUIDA"
    ERRO = "ERRO"
    EXPIRADA = "EXPIRADA"


class FalhaCBS(RuntimeError):
    """Só mensagem local, sem texto do provedor, credenciais, NI ou URL."""

    def __init__(self, codigo: str, status_http: int | None = None):
        self.codigo = codigo
        self.status_http = status_http
        super().__init__(codigo)


@dataclass(frozen=True, slots=True)
class EscopoCBS:
    empresa_id: UUID
    cnpj_base: str
    ambiente: AmbienteCBS = AmbienteCBS.RESTRITO

    def __post_init__(self):
        if (not isinstance(self.empresa_id, UUID) or not isinstance(self.cnpj_base, str)
                or not _CNPJ.fullmatch(self.cnpj_base)
                or not isinstance(self.ambiente, AmbienteCBS)):
            raise FalhaCBS("ESCOPO_INVALIDO")


@dataclass(frozen=True, slots=True)
class CredencialCBS:
    escopo: EscopoCBS
    identificador: UUID  # ID interno da credencial estável para cota e rotação.
    ni_consumidor: str = field(repr=False)  # Titular ou procurador autorizado.
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)

    def __post_init__(self):
        if (not isinstance(self.identificador, UUID)
                or not isinstance(self.ni_consumidor, str)
                or not _NI_CONSUMIDOR.fullmatch(self.ni_consumidor)
                or not all(isinstance(v, str) and v and len(v) <= 4096
                           for v in (self.client_id, self.client_secret))):
            raise FalhaCBS("CREDENCIAL_INVALIDA")


@dataclass(frozen=True, slots=True)
class ConsultaCBS:
    id: UUID
    escopo: EscopoCBS
    credencial_id: UUID
    tipo: TipoConsultaCBS
    tiquete: str = field(repr=False)
    aberta_em: datetime
    eta_segundos: int

    def __post_init__(self):
        if (not isinstance(self.id, UUID) or not isinstance(self.credencial_id, UUID)
                or not isinstance(self.tipo, TipoConsultaCBS)
                or not isinstance(self.tiquete, str) or not _TICKET.fullmatch(self.tiquete)
                or self.tiquete in (".", "..") or not isinstance(self.aberta_em, datetime)
                or self.aberta_em.utcoffset() is None or type(self.eta_segundos) is not int
                or self.eta_segundos < -1):
            raise FalhaCBS("TIQUETE_INVALIDO")


class ControleConsultasCBS(Protocol):
    """Contrato de persistência **a implementar** antes da ativação no ERP.

    reservar deve confirmar atomicamente uma intenção durável e a cota
    (por credencial e API, máximo 4/dia), rejeitando duplicação/abertura
    ambígua pendente. Nunca limpar a intenção só por timeout de rede.
    confirmar vincula o único tíquete devolvido à intenção reservada.
    carregar faz ACL/RLS e retorna só solicitação do escopo ativo.
    """

    def reservar(self, escopo: EscopoCBS, credencial_id: UUID, tipo: TipoConsultaCBS,
                 agora: datetime) -> UUID: ...

    def confirmar(self, consulta: ConsultaCBS) -> None: ...

    def carregar(self, escopo: EscopoCBS, consulta_id: UUID) -> ConsultaCBS: ...


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _data_iso(value: object) -> datetime:
    if not isinstance(value, str):
        raise FalhaCBS("DATA_RETORNO_INVALIDA")
    try:
        data = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if data.utcoffset() is None:
            raise ValueError
    except ValueError:
        raise FalhaCBS("DATA_RETORNO_INVALIDA") from None
    return data


def _unique_pairs(pairs: list[tuple]) -> dict:
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("chave JSON duplicada")
        out[k] = v
    return out


def _invalid_number(_value: str):
    raise ValueError("numero JSON invalido")


def _json(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8"), parse_float=Decimal,
                          parse_constant=_invalid_number, object_pairs_hook=_unique_pairs)
    except (UnicodeError, ValueError, RecursionError):
        raise FalhaCBS("JSON_RETORNO_INVALIDO") from None
    if not isinstance(data, dict):
        raise FalhaCBS("JSON_RETORNO_INVALIDO")
    return data


def _request_bytes(transport: httpx.BaseTransport, request: httpx.Request, *, esperado: int,
             max_bytes: int, abertura: bool = False) -> bytes:
    # Sem Client (não registra URL pré-assinada no logger httpx.HTTP Request);
    # transporte de servidor TLS verificado e sem proxy é obrigatório.
    # Nunca seguir redirecionamentos, mesmo quando 3xx vier do próprio provedor.
    request.extensions["timeout"] = _TIMEOUT.copy()
    resposta = None
    try:
        resposta = transport.handle_request(request)
        status = resposta.status_code
        if status != esperado:
            erros = {401: "NAO_AUTORIZADO", 403: "NAO_AUTORIZADO", 404: "INDISPONIVEL",
                     429: "COTA_ESGOTADA", 400: "REQUISICAO_INVALIDA"}
            codigo = erros.get(status, "ABERTURA_INCERTA" if abertura else "FALHA_HTTP")
            raise FalhaCBS(codigo, status)
        # Não aceitar codificação comprimida inesperada (limite em bytes reais).
        if resposta.headers.get("content-encoding", "identity").lower() != "identity":
            raise FalhaCBS("CODIFICACAO_RETORNO_INVALIDA")
        tamanho = resposta.headers.get("content-length")
        if tamanho is not None and (not tamanho.isascii() or not tamanho.isdecimal()
                                    or len(tamanho) > 12 or int(tamanho) > max_bytes):
            raise FalhaCBS("LIMITE_RETORNO")
        dados = bytearray()
        for chunk in resposta.iter_bytes(chunk_size=65536):
            dados.extend(chunk)
            if len(dados) > max_bytes:
                raise FalhaCBS("LIMITE_RETORNO")
        return bytes(dados)
    except httpx.HTTPError:
        raise FalhaCBS("ABERTURA_INCERTA" if abertura else "FALHA_TRANSPORTE") from None
    finally:
        if resposta is not None:
            resposta.close()

def _request(transport: httpx.BaseTransport, request: httpx.Request, *, esperado: int,
             max_bytes: int, abertura: bool = False) -> dict:
    return _json(_request_bytes(transport, request, esperado=esperado,
                                max_bytes=max_bytes, abertura=abertura))


@dataclass(frozen=True, slots=True)
class ArquivoCBS:
    """Payload de leitura validado e bytes originais para arquivo interno cifrado."""
    original: bytes = field(repr=False)
    dados: dict = field(repr=False)


class ClienteApuracaoCBS:
    """Fatia de laboratório com transporte e controles explicitamente injetados.

    Não contém pagamento, emissão DARF, webhook, importação contábil nem cron.
    O chamador deve revalidar autorização e carregar credencial do cofre a
    cada operação. Este cliente só abre, acompanha e obtém consultas oficiais.
    """

    def __init__(self, escopo: EscopoCBS, resolver_credencial: Callable[[EscopoCBS], CredencialCBS],
                 controle: ControleConsultasCBS, *, transport: httpx.BaseTransport,
                 download_hosts: frozenset[str], agora: Callable[[], datetime] = _agora,
                 max_bytes: int = 32 * 1024 * 1024):
        if (not isinstance(escopo, EscopoCBS) or type(max_bytes) is not int
                or not 1 <= max_bytes <= 128 * 1024 * 1024
                or not isinstance(download_hosts, frozenset)
                or not all(isinstance(h, str) and _HOST.fullmatch(h)
                           for h in download_hosts)):
            raise FalhaCBS("CONFIGURACAO_INVALIDA")
        self._escopo = escopo
        self._resolver_credencial = resolver_credencial
        self._controle = controle
        self._transport = transport
        self._download_hosts = download_hosts
        self._agora = agora
        self._max_bytes = max_bytes
        self._credencial_cache = None
        self._token = None
        self._expira = datetime.min.replace(tzinfo=timezone.utc)

    def _credencial(self) -> CredencialCBS:
        credencial = self._resolver_credencial(self._escopo)
        if not isinstance(credencial, CredencialCBS) or credencial.escopo != self._escopo:
            raise FalhaCBS("CREDENCIAL_FORA_DO_ESCOPO")
        return credencial

    def _obter_token(self, credencial: CredencialCBS) -> str:
        agora = self._agora()
        if (self._credencial_cache == credencial and self._token
                and agora + timedelta(seconds=30) < self._expira):
            return self._token
        self._token = None
        self._credencial_cache = None
        payload = _request(self._transport, httpx.Request(
            "POST", f"{_ORIGEM}/token",
            data={"client_id": credencial.client_id, "client_secret": credencial.client_secret,
                  "grant_type": "client_credentials"},
        ), esperado=200, max_bytes=65536)
        token = payload.get("access_token")
        segundos = payload.get("expires_in")
        tipo = payload.get("token_type")
        if (not isinstance(token, str) or not 1 <= len(token) <= 16384
                or not _BEARER.fullmatch(token) or not isinstance(tipo, str)
                or tipo.lower() != "bearer" or type(segundos) is not int
                or not 1 <= segundos <= 3600):
            raise FalhaCBS("TOKEN_RETORNO_INVALIDO")
        self._credencial_cache, self._token = credencial, token
        self._expira = agora + timedelta(seconds=segundos)
        if self._agora() >= self._expira:
            raise FalhaCBS("TOKEN_EXPIRADO")
        return token

    def _api(self, credencial: CredencialCBS, metodo: str, caminho: str, *,
             body: dict | None = None, abertura: bool = False) -> dict:
        token = self._obter_token(credencial)
        try:
            return _request(
                self._transport, httpx.Request(
                    metodo, f"{_ORIGEM}/{self._escopo.ambiente}/v2/{caminho}",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    json=body,
                ), esperado=201 if abertura else 200, max_bytes=65536, abertura=abertura,
            )
        except FalhaCBS as exc:
            if exc.status_http in (401, 403):
                self._token = None
                self._credencial_cache = None
            raise

    def abrir(self, tipo: TipoConsultaCBS) -> ConsultaCBS:
        if not isinstance(tipo, TipoConsultaCBS):
            raise FalhaCBS("TIPO_CONSULTA_INVALIDO")
        credencial = self._credencial()
        self._obter_token(credencial)  # Autenticação não consome cota de consulta.
        agora = self._agora()
        uid = self._controle.reservar(self._escopo, credencial.identificador, tipo, agora)
        if not isinstance(uid, UUID):
            raise FalhaCBS("RESERVA_INVALIDA")
        # Intenção já persistida. Não repetir POST em qualquer falha/timeout.
        dados = self._api(credencial, "POST", f"{tipo}/{self._escopo.cnpj_base}",
                          body={"urlRetorno": ""}, abertura=True)
        consulta = ConsultaCBS(uid, self._escopo, credencial.identificador, tipo,
                              dados.get("tiqueteSolicitacao"), agora, dados.get("tEASegundos"))
        self._controle.confirmar(consulta)
        return consulta

    def _carregar(self, uid: UUID) -> tuple[ConsultaCBS, CredencialCBS]:
        if not isinstance(uid, UUID):
            raise FalhaCBS("CONSULTA_INVALIDA")
        consulta = self._controle.carregar(self._escopo, uid)
        credencial = self._credencial()
        if (not isinstance(consulta, ConsultaCBS) or consulta.id != uid
                or consulta.escopo != self._escopo
                or consulta.credencial_id != credencial.identificador):
            raise FalhaCBS("CONSULTA_FORA_DO_ESCOPO")
        return consulta, credencial

    def _situacao(self, consulta: ConsultaCBS, credencial: CredencialCBS) -> SituacaoCBS:
        dados = self._api(credencial, "GET", f"situacao/{consulta.tiquete}")
        try:
            return SituacaoCBS(dados.get("situacao"))
        except (TypeError, ValueError):
            raise FalhaCBS("SITUACAO_RETORNO_INVALIDA") from None

    def situacao(self, uid: UUID) -> SituacaoCBS:
        consulta, credencial = self._carregar(uid)
        return self._situacao(consulta, credencial)

    def _download_url(self, dados: dict) -> str:
        url = dados.get("urlAssinada")
        if not isinstance(url, str) or len(url) > 32768 or "\\" in url or any(ord(c) < 33 or ord(c) >= 127 for c in url):
            raise FalhaCBS("URL_RETORNO_INVALIDA")
        try:
            partes = urlsplit(url)
            tags = parse_qs(partes.query, max_num_fields=64)
            valida = (
                partes.scheme == "https" and partes.hostname in self._download_hosts
                and partes.port in (None, 443) and not partes.username and not partes.password
                and "@" not in partes.netloc and not partes.fragment and bool(partes.path)
                and len(tags.get("X-Amz-Signature", [])) == 1
                and tags.get("X-Amz-Algorithm") == ["AWS4-HMAC-SHA256"]
            )
        except ValueError:
            valida = False
        if not valida:
            raise FalhaCBS("URL_RETORNO_INVALIDA")
        prazo = dados.get("urlAssinadaExpiraEm")
        if prazo is not None and _data_iso(prazo) <= self._agora():
            raise FalhaCBS("URL_RETORNO_EXPIRADA")
        return url

    def baixar(self, uid: UUID) -> dict:
        return self.baixar_artefato(uid).dados

    def baixar_artefato(self, uid: UUID) -> ArquivoCBS:
        consulta, credencial = self._carregar(uid)
        if self._situacao(consulta, credencial) is not SituacaoCBS.CONCLUIDA:
            raise FalhaCBS("CONSULTA_NAO_CONCLUIDA")
        dados = self._api(credencial, "GET", f"download/{consulta.tiquete}")
        url = self._download_url(dados)
        # Request isolado, sem cookies, Bearer, cabeçalhos do cliente ou redirect.
        original = _request_bytes(self._transport, httpx.Request("GET", url),
                                  esperado=200, max_bytes=self._max_bytes)
        arquivo = _json(original)
        if (arquivo.get("tiqueteSolicitacao") != consulta.tiquete
                or arquivo.get("ni") != self._escopo.cnpj_base
                or arquivo.get("niConsumidor") != credencial.ni_consumidor
                or not isinstance(arquivo.get("apuracao"), list)):
            raise FalhaCBS("ARQUIVO_FORA_DO_ESCOPO")
        _data_iso(arquivo.get("geradoEm"))
        chave = "pagamentos" if consulta.tipo is TipoConsultaCBS.RECOLHIMENTOS else consulta.tipo.value
        for grupo in arquivo["apuracao"]:
            if (not isinstance(grupo, dict) or not isinstance(grupo.get(chave), list)
                    or not grupo[chave] or not all(isinstance(item, dict) for item in grupo[chave])):
                raise FalhaCBS("ESTRUTURA_ARQUIVO_INVALIDA")
        # Decimal exato, sem atribuir efeitos contábeis à consulta incremental.
        # A validação JSON Schema completa e reconciliação são etapas futuras.
        return ArquivoCBS(original, arquivo)

