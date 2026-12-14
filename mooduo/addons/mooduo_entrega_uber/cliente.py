"""Cliente da API do Uber Direct: só a cotação (Create Quote), que é o que a simulação do pedido usa.

Documentação oficial: https://developer.uber.com/docs/deliveries/get-started e
https://developer.uber.com/docs/deliveries/guides/authentication

* Autenticação OAuth2 client credentials: ``POST https://auth.uber.com/oauth/v2/token`` com
  ``scope=eats.deliveries``; o token vale 30 dias e deve ser reaproveitado (cache aqui, por client_id).
* Cotação: ``POST https://api.uber.com/v1/customers/<customer_id>/delivery_quotes`` com os endereços de
  retirada e entrega como string JSON (``street_address``, ``city``, ``state``, ``zip_code``, ``country``).
  Só CEP não basta para a Uber: o endereço precisa estar completo.
* Resposta: ``fee`` em centavos, ``duration``/``pickup_duration`` em minutos, ``id`` é o quote_id e
  ``expires`` marca a validade da cotação (15 minutos).

Nunca logue o client_secret nem o token; os erros sobem como ``CotacaoErro`` com texto para o operador.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal

from ..mooduo_entregas.cotacao import CotacaoErro, Endereco, OpcaoFrete, PedidoCotacao

AUTH_URL = "https://auth.uber.com/oauth/v2/token"
API_BASE = "https://api.uber.com/v1"

# client_id -> (access_token, instante monotônico em que deixa de valer)
_TOKENS: dict[str, tuple[str, float]] = {}


def _endereco_json(end: Endereco) -> str:
    rua = ", ".join(p for p in [end.logradouro.strip(), end.numero.strip()] if p)
    return json.dumps({
        "street_address": [rua, end.complemento.strip()],
        "city": end.cidade.strip(),
        "state": end.uf.strip(),
        "zip_code": end.cep_limpo,
        "country": "BR",
    })


class Cliente:
    def __init__(self, customer_id: str, client_id: str, client_secret: str, abrir=None):
        self.customer_id = (customer_id or "").strip()
        self.client_id = (client_id or "").strip()
        self._secret = (client_secret or "").strip()
        self._abrir = abrir or urllib.request.urlopen

    # --- transporte -----------------------------------------------------------------------------------------------
    def _pedir(self, req: urllib.request.Request) -> dict:
        try:
            with self._abrir(req, timeout=20) as r:
                bruto = r.read()
        except urllib.error.HTTPError as exc:
            raise CotacaoErro(f"O Uber Direct recusou a cotação (código HTTP {exc.code}). "
                              "Confira as credenciais e se o endereço está na área de cobertura.") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise CotacaoErro("Sem conexão com o Uber Direct. Tente de novo em instantes.") from None
        try:
            resposta = json.loads(bruto.decode() or "{}")
        except ValueError:
            raise CotacaoErro("O Uber Direct devolveu uma resposta que não entendemos.") from None
        if not isinstance(resposta, dict):
            raise CotacaoErro("O Uber Direct devolveu uma resposta que não entendemos.")
        return resposta

    def _token(self, *, renovar: bool = False) -> str:
        guardado = _TOKENS.get(self.client_id)
        if guardado and not renovar and guardado[1] > time.monotonic() + 300:
            return guardado[0]
        corpo = urllib.parse.urlencode({
            "client_id": self.client_id,
            "client_secret": self._secret,
            "grant_type": "client_credentials",
            "scope": "eats.deliveries",
        }).encode()
        req = urllib.request.Request(AUTH_URL, method="POST", data=corpo)
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        resposta = self._pedir(req)
        token = resposta.get("access_token")
        if not token:
            raise CotacaoErro("O Uber Direct não devolveu o token de acesso. Confira o Client ID e o Client Secret.")
        try:
            validade = float(resposta.get("expires_in") or 0)
        except (TypeError, ValueError):
            validade = 0
        _TOKENS[self.client_id] = (token, time.monotonic() + validade)
        return token

    def testar_conexao(self) -> None:
        """Chamada leve e segura para conferir Client ID/Secret: pede um token novo (sem cotar nada)."""
        self._token(renovar=True)

    # --- cotação --------------------------------------------------------------------------------------------------
    def cotar(self, pedido: PedidoCotacao) -> list[OpcaoFrete]:
        corpo = json.dumps({
            "pickup_address": _endereco_json(pedido.origem),
            "dropoff_address": _endereco_json(pedido.destino),
        }).encode()
        url = f"{API_BASE}/customers/{urllib.parse.quote(self.customer_id)}/delivery_quotes"
        for tentativa in (1, 2):
            req = urllib.request.Request(url, method="POST", data=corpo)
            req.add_header("Content-Type", "application/json")
            req.add_header("Accept", "application/json")
            req.add_header("Authorization", f"Bearer {self._token(renovar=tentativa == 2)}")
            try:
                resposta = self._pedir(req)
                break
            except CotacaoErro as exc:
                if tentativa == 1 and "HTTP 401" in str(exc):
                    continue            # token vencido/revogado: renova uma vez e tenta de novo
                raise
        fee = resposta.get("fee")
        if fee is None:
            raise CotacaoErro("O Uber Direct não devolveu o preço da entrega para este endereço.")
        duracao = resposta.get("duration")
        prazo = f"cerca de {int(duracao)} min" if isinstance(duracao, (int, float)) and duracao else ""
        return [OpcaoFrete(
            transportadora="uber",
            servico="Uber Direct",
            preco=(Decimal(str(fee)) / Decimal(100)).quantize(Decimal("0.01")),
            prazo=prazo,
            referencia=str(resposta.get("id") or ""),
            validade=str(resposta.get("expires") or ""),
        )]
