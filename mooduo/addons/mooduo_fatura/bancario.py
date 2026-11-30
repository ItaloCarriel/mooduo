"""Contratos e regras comuns das integrações bancárias.

Este módulo não chama um banco sozinho. Cada adaptador (Sicoob, BB, Inter,
gateway etc.) deve traduzir a API externa para os tipos canônicos abaixo. Isso
permite testar idempotência e conciliação sem credenciais reais.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable, Protocol

import httpx


class BancoApiError(RuntimeError):
    """Erro normalizado de comunicação com um provedor bancário."""


@dataclass(frozen=True)
class PixCobranca:
    txid: str
    valor: Decimal
    estado: str
    copia_cola: str = ""
    e2eid: str | None = None
    payload: dict[str, Any] | None = None


@dataclass(frozen=True)
class ExtratoItem:
    identificador: str
    data: Any
    valor: Decimal
    tipo: str
    descricao: str = ""
    txid: str | None = None
    e2eid: str | None = None


class ContaBancariaApi(Protocol):
    """Contrato canônico; adapters só implementam capacidades homologadas."""

    def emitir_boleto(self, *args, **kwargs): ...
    def consultar_boleto(self, *args, **kwargs): ...
    def cancelar_boleto(self, *args, **kwargs): ...
    def criar_cobranca_pix(self, txid: str, valor: Decimal, descricao: str = "") -> PixCobranca: ...
    def consultar_cobranca_pix(self, txid: str) -> PixCobranca: ...
    def devolver_pix(self, e2eid: str, valor: Decimal, identificador: str) -> dict[str, Any]: ...
    def listar_extrato(self, inicio, fim, cursor: str | None = None) -> tuple[list[ExtratoItem], str | None]: ...
    def iniciar_pagamento(self, *args, **kwargs): ...
    def consultar_pagamento(self, *args, **kwargs): ...


@dataclass(frozen=True)
class BancoProvedor:
    """Capacidades publicadas pelo provedor, sem afirmar endpoints não confirmados."""

    codigo: str
    nome: str
    documentacao_url: str
    capacidades: frozenset[str]
    auth: str
    homologacao: bool
    caminhos_pix: bool = False


PROVEDORES: dict[str, BancoProvedor] = {
    "sicoob": BancoProvedor("sicoob", "Sicoob", "https://developers.sicoob.com.br/portal/",
                            frozenset({"pix", "webhook", "boleto", "extrato", "pagamentos"}),
                            "oauth_mtls_a_confirmar", False, True),
    "c6": BancoProvedor("c6", "C6 Bank", "https://www.c6bank.com.br/apis-integracao/",
                        frozenset({"pix", "boleto", "extrato", "pagamentos", "dda", "recebiveis"}),
                        "a_confirmar_no_portal", True, False),
    "inter": BancoProvedor("inter", "Banco Inter", "https://developers.inter.co/docs/introducao/nossas-apis",
                           frozenset({"pix", "webhook", "boleto", "extrato", "pagamentos"}),
                           "oauth_mtls", True, True),
    "bb": BancoProvedor("bb", "Banco do Brasil", "https://apoio.developers.bb.com.br/apis/28?topico=19605699&versaoApi=2",
                        frozenset({"pix", "webhook", "boleto", "extrato", "pagamentos"}),
                        "oauth_mtls_a1", True, True),
    "itau": BancoProvedor("itau", "Itaú", "https://devportal.itau.com.br/autenticacao-documentacao",
                          frozenset({"pix", "boleto", "extrato", "pagamentos"}),
                          "oauth_client_credentials_mtls", True, False),
    "bradesco": BancoProvedor("bradesco", "Bradesco", "https://developers.bradesco.com.br/",
                              frozenset({"pix", "boleto"}), "jwt_mtls_a_confirmar", False, False),
    "santander": BancoProvedor("santander", "Santander", "https://developer.santander.com.br/",
                               frozenset({"pix", "boleto", "pagamentos"}), "oauth_mtls_a_confirmar", False, False),
    "sicredi": BancoProvedor("sicredi", "Sicredi", "https://developer.sicredi.com.br/",
                             frozenset({"pix", "boleto"}), "oauth_mtls_a_confirmar", False, False),
    "caixa": BancoProvedor("caixa", "Caixa Econômica Federal", "https://api.caixa.gov.br/",
                           frozenset({"boleto", "cnab"}), "convenio_a_confirmar", False, False),
}


def provedor(codigo: str) -> BancoProvedor:
    try:
        return PROVEDORES[str(codigo).strip().lower()]
    except KeyError:
        raise BancoApiError(f"provedor bancário não catalogado: {codigo}") from None


class ClientePixHttp:
    """Cliente Pix BCB-like com transporte e token injetáveis.

    O adaptador não descobre URL, token ou certificado. Isso é intencional:
    cada conexão deve receber os valores confirmados no portal do banco.
    """

    def __init__(self, *, provedor_codigo: str, base_url: str, token: str | Callable[[], str],
                 chave_pix: str | None = None, client: httpx.Client | None = None,
                 caminhos: dict[str, str] | None = None):
        self.spec = provedor(provedor_codigo)
        if not self.spec.caminhos_pix:
            raise BancoApiError(f"o portal do {self.spec.nome} ainda não confirmou caminhos Pix públicos")
        if not base_url or "{{" in base_url:
            raise BancoApiError("URL-base bancária não configurada; informe a URL oficial de homologação")
        self.base_url = base_url.rstrip("/")
        self._token = token
        self.chave_pix = str(chave_pix or "").strip()
        self.client = client or httpx.Client(timeout=30)
        self.caminhos = {"cob": "/cob/{txid}", "pix": "/pix/{e2eid}", "devolucao": "/pix/{e2eid}/devolucao/{id}"}
        self.caminhos.update(caminhos or {})

    def _bearer(self) -> str:
        token = self._token() if callable(self._token) else self._token
        if not token:
            raise BancoApiError("token bancário ausente")
        return str(token)

    def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["Authorization"] = f"Bearer {self._bearer()}"
        headers.setdefault("Accept", "application/json")
        response = self.client.request(method, self.base_url + path, headers=headers, **kwargs)
        if response.status_code >= 400:
            detalhe = response.text[:500]
            raise BancoApiError(f"{self.spec.nome} respondeu HTTP {response.status_code}: {detalhe}")
        try:
            return response.json() if response.content else {}
        except ValueError as exc:
            raise BancoApiError(f"resposta inválida do {self.spec.nome}") from exc

    def criar_cobranca_pix(self, txid: str, valor: Decimal, descricao: str = "") -> PixCobranca:
        txid = normalizar_txid(txid)
        if not self.chave_pix:
            raise BancoApiError("chave Pix não configurada para a conexão bancária")
        body = {"calendario": {"expiracao": 3600}, "valor": {"original": f"{Decimal(valor):.2f}"},
                "chave": self.chave_pix}
        if descricao:
            body["solicitacaoPagador"] = descricao[:140]
        data = self._request("PUT", self.caminhos["cob"].format(txid=txid), json=body)
        return _pix_de_resposta(data, txid)

    def consultar_cobranca_pix(self, txid: str) -> PixCobranca:
        txid = normalizar_txid(txid)
        return _pix_de_resposta(self._request("GET", self.caminhos["cob"].format(txid=txid)), txid)

    def devolver_pix(self, e2eid: str, valor: Decimal, identificador: str) -> dict[str, Any]:
        return self._request("PUT", self.caminhos["devolucao"].format(e2eid=e2eid, id=identificador),
                             json={"valor": f"{Decimal(valor):.2f}"})


class ClienteOAuth2:
    """Token client_credentials com mTLS opcional.

    URLs, escopos e certificados são informados pela conexão. O Mooduo não
    guarda client_secret nem certificado nesta camada.
    """

    def __init__(self, *, token_url: str, client_id: str, client_secret: str | Callable[[], str],
                 scope: str = "", cert: tuple[str, str] | str | None = None,
                 client: httpx.Client | None = None):
        if not token_url or not client_id:
            raise BancoApiError("token_url e client_id são obrigatórios")
        self.token_url, self.client_id, self._secret = token_url, client_id, client_secret
        self.scope, self.cert = scope, cert
        self.client = client or httpx.Client(timeout=30, cert=cert)

    def obter_token(self) -> str:
        secret = self._secret() if callable(self._secret) else self._secret
        if not secret:
            raise BancoApiError("client_secret ausente no cofre")
        data = {"grant_type": "client_credentials"}
        if self.scope:
            data["scope"] = self.scope
        try:
            response = self.client.post(self.token_url, data=data, auth=(self.client_id, str(secret)))
        except httpx.HTTPError as exc:
            raise BancoApiError(f"falha ao obter token OAuth2: {exc}") from exc
        if response.status_code >= 400:
            raise BancoApiError(f"OAuth2 respondeu HTTP {response.status_code}: {response.text[:500]}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise BancoApiError("resposta OAuth2 inválida") from exc
        token = payload.get("access_token")
        if not token:
            raise BancoApiError("OAuth2 não retornou access_token")
        return str(token)


class ClienteSantander:
    """Adapter Santander para operações publicadas no portal.

    O endpoint de transferência Pix é público no guia; cobranças, saldo e
    extrato permanecem configuráveis porque o portal entrega paths por produto
    e workspace. Nenhuma rota presumida é usada para esses recursos.
    """

    PIX_TRANSFER_PATH = "/management_payments_partners/v1/workspaces/{workspace_id}/pix_payments"

    def __init__(self, *, base_url: str, token_client: ClienteOAuth2, workspace_id: str,
                 client: httpx.Client | None = None, paths: dict[str, str] | None = None):
        if not base_url or not workspace_id:
            raise BancoApiError("base_url e workspace_id são obrigatórios para o Santander")
        self.base_url = base_url.rstrip("/")
        self.workspace_id = str(workspace_id)
        self.token_client = token_client
        self.client = client or httpx.Client(timeout=30)
        self.paths = {"pix_transfer": self.PIX_TRANSFER_PATH}
        self.paths.update(paths or {})

    def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["Authorization"] = f"Bearer {self.token_client.obter_token()}"
        headers.setdefault("Accept", "application/json")
        response = self.client.request(method, self.base_url + path, headers=headers, **kwargs)
        if response.status_code >= 400:
            raise BancoApiError(f"Santander respondeu HTTP {response.status_code}: {response.text[:500]}")
        try:
            return response.json() if response.content else {}
        except ValueError as exc:
            raise BancoApiError("resposta inválida do Santander") from exc

    def iniciar_pagamento_pix(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = self.paths["pix_transfer"].format(workspace_id=self.workspace_id)
        return self._request("POST", path, json=payload)

    def consultar_pagamento(self, identificador: str) -> dict[str, Any]:
        path = self.paths.get("payment_status")
        if not path:
            raise BancoApiError("path de consulta de pagamento Santander não configurado pelo portal")
        return self._request("GET", path.format(workspace_id=self.workspace_id, id=identificador))

    def emitir_boleto(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = self.paths.get("bill_issue")
        if not path:
            raise BancoApiError("path de emissão de boleto Santander não configurado pelo portal")
        return self._request("POST", path.format(workspace_id=self.workspace_id), json=payload)

    def consultar_extrato(self, **params) -> dict[str, Any]:
        path = self.paths.get("statement")
        if not path:
            raise BancoApiError("path de saldo/extrato Santander não configurado pelo portal")
        return self._request("GET", path.format(workspace_id=self.workspace_id), params=params)


def cliente_pix_por_conexao(dados: dict[str, Any], *, token: str | Callable[[], str],
                            client: httpx.Client | None = None,
                            caminhos: dict[str, str] | None = None) -> ClientePixHttp:
    """Cria um adapter a partir do cadastro, sem expor ou persistir segredos."""
    if str(dados.get("status") or "rascunho") != "habilitada":
        raise BancoApiError("a conexão bancária precisa estar habilitada")
    return ClientePixHttp(provedor_codigo=dados.get("provedor", ""), base_url=dados.get("base_url", ""),
                          token=token, chave_pix=dados.get("chave_pix"), client=client, caminhos=caminhos)


def _pix_de_resposta(data: dict[str, Any], txid: str) -> PixCobranca:
    valor = ((data.get("valor") or {}).get("original") or data.get("valor") or "0")
    return PixCobranca(txid=txid, valor=Decimal(str(valor)), estado=str(data.get("status") or data.get("situacao") or "ativa").lower(),
                       copia_cola=str(data.get("pixCopiaECola") or data.get("pix_copia_e_cola") or ""),
                       e2eid=data.get("endToEndId") or data.get("e2eid"), payload=data)

def txid_venda(empresa_id: uuid.UUID, parcela_id: uuid.UUID) -> str:
    """Gera TXID determinístico e compatível com o limite Pix de 35 caracteres."""
    digest = hashlib.sha256(f"{empresa_id}:{parcela_id}".encode()).hexdigest().upper()
    return ("MD" + digest)[:35]


def idempotency_key(provedor: str, empresa_id: uuid.UUID, referencia: str) -> str:
    raw = f"{provedor}:{empresa_id}:{referencia}"
    return hashlib.sha256(raw.encode()).hexdigest()


def hash_webhook(body: Any) -> str:
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def chave_evento_webhook(provedor: str, body: dict[str, Any], headers: dict[str, str] | None = None) -> str:
    """Obtém a chave externa quando possível; o hash do corpo é o fallback seguro."""
    headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    for key in ("event_id", "eventid", "id", "e2eid", "txid"):
        value = body.get(key)
        if value:
            return f"{provedor}:{key}:{value}"
    if headers.get("x-request-id"):
        return f"{provedor}:request:{headers['x-request-id']}"
    return f"{provedor}:sha256:{hash_webhook(body)}"


def normalizar_txid(value: str) -> str:
    """Valida o formato aceito pelo padrão Pix antes de chamar o adaptador."""
    txid = str(value or "").strip()
    if not 1 <= len(txid) <= 35 or not re.fullmatch(r"[A-Za-z0-9]+", txid):
        raise ValueError("TXID deve ter de 1 a 35 caracteres alfanuméricos")
    return txid


def sugerir_conciliacao(item: ExtratoItem, candidatos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ordena candidatos sem baixar nada; confirmação continua sendo humana/idempotente."""
    def score(c: dict[str, Any]) -> tuple[int, Decimal]:
        pontos = 0
        if item.txid and c.get("txid") == item.txid:
            pontos += 100
        if item.e2eid and c.get("e2eid") == item.e2eid:
            pontos += 100
        if c.get("valor") is not None and Decimal(str(c["valor"])) == item.valor:
            pontos += 30
        diferenca = abs(Decimal(str(c.get("valor", 0))) - item.valor)
        return pontos, -diferenca

    return sorted(candidatos, key=score, reverse=True)
