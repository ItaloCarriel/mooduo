"""Contrato público: https://www.infinitepay.io/checkout-documentacao."""
import os
import re
from urllib.parse import urlsplit

import httpx


class InfinitePayErro(ValueError):
    pass


def chave(ref):
    if not re.fullmatch(r"MOODUO_INFINITEPAY_[A-Z0-9_]+", ref or ""):
        raise InfinitePayErro("Use uma variável MOODUO_INFINITEPAY_* para a chave no servidor.")
    valor = os.environ.get(ref)
    if not valor:
        raise InfinitePayErro("API Key não configurada no ambiente do servidor.")
    return valor


def url_https(valor):
    p = urlsplit(valor or "")
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise InfinitePayErro("Informe uma URL pública HTTPS válida, sem credenciais ou parâmetros.")
    return valor.rstrip("/")


BASE_PRODUCAO = "https://api.checkout.infinitepay.io"


class Cliente:
    """chave_api: valor já resolvido pela empresa (credenciais.chave_da_empresa). Sem ele, usa a variável do servidor.

    base_url: produção por padrão; sandbox usa a URL base que o administrador
    colar nas configurações da conta (a InfinitePay não publica uma sandbox
    única — não inventamos endereço).
    """

    def __init__(self, segredo_ref=None, client=None, *, chave_api=None, base_url=None):
        self.ref = segredo_ref
        self.chave_api = chave_api
        self.client = client
        self.base_url = url_https(base_url) if base_url else BASE_PRODUCAO

    def _post(self, path, body):
        # A chave é resolvida antes da rede: erro de configuração não vira "falha de comunicação".
        valor = self.chave_api or chave(self.ref)
        try:
            with httpx.Client(timeout=15, follow_redirects=False) if self.client is None else _emprestado(self.client) as c:
                r = c.post(self.base_url + path, json=body,
                           headers={"X-Api-Key": valor})
                r.raise_for_status()
                data = r.json()
                if not isinstance(data, dict):
                    raise ValueError()
                return data
        except (httpx.HTTPError, ValueError) as exc:
            # Nunca incluir corpo, cabeçalhos ou a chave na mensagem/log.
            raise InfinitePayErro("Falha na comunicação com a InfinitePay; aguarde conferência.") from exc

    def criar(self, body):
        data = self._post("/links", body)
        url = data.get("url")
        p = urlsplit(url or "")
        if p.scheme != "https" or not p.hostname or p.username or p.password or (
                self.base_url == BASE_PRODUCAO and p.hostname != "buy.infinitepay.io"):
            raise InfinitePayErro("A InfinitePay não retornou um link de checkout válido.")
        return url

    def consultar(self, handle, referencia, nsu, slug):
        return self._post("/payment_check", {"handle": handle, "order_nsu": referencia,
                                           "transaction_nsu": nsu, "slug": slug})


class _emprestado:
    def __init__(self, client):
        self.client = client

    def __enter__(self):
        return self.client

    def __exit__(self, *args):
        return False


def pagamento_valido(data, centavos):
    return (data.get("success") is True and data.get("paid") is True
            and type(data.get("amount")) is int and data["amount"] == centavos
            and type(data.get("paid_amount")) is int and data["paid_amount"] >= centavos
            and type(data.get("installments")) is int and 1 <= data["installments"] <= 12
            and data.get("capture_method") in ("pix", "credit_card"))
