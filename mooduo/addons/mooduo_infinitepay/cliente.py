"""Contrato público: https://www.infinitepay.io/checkout-documentacao."""
import os
import re
from urllib.parse import urlsplit

import httpx


class InfinitePayErro(ValueError):
    pass


class CheckoutDiagnostico(InfinitePayErro):
    """Mensagem controlada e segura para a ficha; nunca contém a resposta do provedor."""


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


def checkout_url(valor):
    if not isinstance(valor, str) or not valor or any(c.isspace() for c in valor):
        return None
    try:
        p = urlsplit(valor)
        hosts = {"buy.infinitepay.io", "checkout.infinitepay.com.br", "checkout.infinitepay.io"}
        if p.scheme == "https" and p.hostname in hosts and p.port in (None, 443):
            if p.path.strip("/") and not p.username and not p.password and "@" not in p.netloc:
                return valor
    except ValueError:
        pass
    return None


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
        if self.base_url != BASE_PRODUCAO and client is None:
            raise InfinitePayErro("Use a URL oficial da InfinitePay em produção.")

    def _post(self, path, body):
        # A chave é resolvida antes da rede: erro de configuração não vira "falha de comunicação".
        valor = self.chave_api or chave(self.ref)
        try:
            with httpx.Client(timeout=15, follow_redirects=False) if self.client is None else _emprestado(self.client) as c:
                r = c.post(self.base_url + path, json=body,
                           headers={"X-Api-Key": valor})
                if path == "/links" and r.status_code in (400, 401, 403, 422):
                    try:
                        erro = r.json()
                    except ValueError:
                        erro = {}
                    codigo = erro.get("code") if isinstance(erro, dict) else None
                    if codigo == "external_checkout_not_enabled":
                        raise CheckoutDiagnostico("Ative o Checkout Integrado na mesma conta da InfiniteTag e da chave.")
                    if r.status_code in (401, 403):
                        raise CheckoutDiagnostico("Confira se a InfiniteTag e a chave pertencem à mesma conta InfinitePay.")
                    raise CheckoutDiagnostico("A InfinitePay recusou os dados. Confira a conta e os dados da cobrança.")
                r.raise_for_status()
                data = r.json()
                if not isinstance(data, dict):
                    raise ValueError()
                return data
        except CheckoutDiagnostico:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            # Nunca incluir corpo, cabeçalhos ou a chave na mensagem/log.
            raise InfinitePayErro("Falha na comunicação com a InfinitePay; aguarde conferência.") from exc

    def criar(self, body):
        data = self._post("/links", body)
        url = checkout_url(data.get("url"))
        if self.base_url != BASE_PRODUCAO and self.client is not None:
            # Transporte injetado nos ensaios; nao e usado na producao.
            bruto = data.get("url")
            url = url_https(bruto) if isinstance(bruto, str) else None
        if not url:
            raise CheckoutDiagnostico("A InfinitePay respondeu sem um link utilizável. Confira a cobrança no painel antes de tentar novamente.")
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
