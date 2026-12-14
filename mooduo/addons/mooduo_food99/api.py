"""Cliente da API de pedidos da 99Food (OpenAPI da plataforma, versão 0.0.1).

Cobre o que o Mooduo precisa para tratar um pedido: obter o token da loja, ler o pedido, confirmar, cancelar,
marcar como pronto e como entregue. Não recebe pedidos: eles chegam pelo webhook, que ainda não está ligado.

Regras da documentação:

* o ``app_secret`` vai na query string de ``authtoken``: nunca logue a URL dessas chamadas;
* cada loja tem o próprio ``auth_token``, que expira; a renovação é limitada a uma a cada dois minutos;
* ``order_id``, ``app_id`` e ``shop_id`` são inteiros de 64 bits: o JSON é lido sem perder dígitos (Python ``int``),
  e no banco eles ficam como texto;
* preços vêm como inteiros na menor unidade (centavos).

Toda resposta traz ``errno``: diferente de 0, é erro e a mensagem vem de ``errmsg``.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://openapi.99food.com"   # domínio atual; o antigo openapi.didi-food.com foi desativado em 29/05/2026
MOTIVOS_RECUSA = {1010, 1020, 1030, 1040, 1050, 1060, 1080}   # reason_id aceitos pela API ao cancelar
TOKEN_EXPIRADO = 10102


class Food99Erro(RuntimeError):
    """Falha ao falar com a 99Food, com texto pronto para o operador. Nunca carrega o secret nem o token."""

    def __init__(self, mensagem: str, errno: int | None = None):
        super().__init__(mensagem)
        self.errno = errno


class Cliente:
    def __init__(self, app_id: int, app_secret: str, abrir=None):
        if not app_id or not app_secret:
            raise Food99Erro("Informe o Client ID e o Client Secret da 99Food em Configurações › 99Food.")
        try:
            self.app_id = int(str(app_id).strip())
        except ValueError:
            raise Food99Erro("Client ID da 99Food inválido: use só os números do portal.") from None
        self._secret = app_secret
        self._abrir = abrir or urllib.request.urlopen

    # --- transporte -----------------------------------------------------------------------------------------------
    def _chamar(self, metodo: str, caminho: str, consulta: dict | None = None, corpo: dict | None = None) -> dict:
        url = BASE + caminho
        if consulta:
            url += "?" + urllib.parse.urlencode(consulta)
        dados = json.dumps(corpo).encode() if corpo is not None else None
        req = urllib.request.Request(url, method=metodo, data=dados)
        req.add_header("Accept", "application/json")
        if dados is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self._abrir(req, timeout=20) as r:
                bruto = r.read()
        except urllib.error.HTTPError as exc:
            raise Food99Erro(f"A 99Food recusou a chamada (código HTTP {exc.code}).") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise Food99Erro("Sem conexão com a 99Food. Tentaremos de novo.") from None
        try:
            resposta = json.loads(bruto.decode() or "{}")
        except ValueError:
            raise Food99Erro("A 99Food devolveu uma resposta que não entendemos.") from None
        if not isinstance(resposta, dict):
            raise Food99Erro("A 99Food devolveu uma resposta que não entendemos.")
        errno = resposta.get("errno", 0)
        if errno not in (0, None):
            try:
                codigo = int(errno)
            except (TypeError, ValueError):
                codigo = None
            raise Food99Erro(f"A 99Food recusou: {resposta.get('errmsg') or 'erro desconhecido'} (código {errno}).",
                             errno=codigo)
        return resposta

    # --- autorização da loja --------------------------------------------------------------------------------------
    def token_da_loja(self, app_shop_id: str) -> dict:
        """Token da loja (``auth_token``) e a validade. Use uma vez por loja e guarde até expirar."""
        r = self._chamar("GET", "/v1/auth/authtoken/get",
                         consulta={"app_id": self.app_id, "app_secret": self._secret, "app_shop_id": str(app_shop_id)})
        dados = r.get("data") or {}
        if not dados.get("auth_token"):
            raise Food99Erro("A 99Food não devolveu o token da loja.")
        return {"auth_token": dados["auth_token"], "expira_em": dados.get("token_expiration_time")}

    def renovar_token(self, app_shop_id: str) -> bool:
        """Renova o token da loja. A 99Food aceita uma renovação a cada dois minutos por loja: quem chama controla isso."""
        r =self._chamar("GET", "/v1/auth/authtoken/refresh",
                         consulta={"app_id": self.app_id, "app_secret": self._secret, "app_shop_id": str(app_shop_id)})
        return bool(r.get("data"))

    # --- pedido ---------------------------------------------------------------------------------------------------
    def pedido(self, auth_token: str, order_id: int) -> dict:
        r = self._chamar("GET", "/v1/order/order/detail", consulta={"auth_token": auth_token, "order_id": int(order_id)})
        dados = r.get("data")
        if not isinstance(dados, dict):
            raise Food99Erro("A 99Food não devolveu os dados do pedido.")
        return dados

    def confirmar(self, auth_token: str, order_id: int) -> None:
        self._chamar("POST", "/v1/order/order/confirm", corpo={"auth_token": auth_token, "order_id": int(order_id)})

    def cancelar(self, auth_token: str, order_id: int, motivo_id: int, motivo: str = "") -> None:
        try:
            motivo_id = int(motivo_id)
        except (TypeError, ValueError):
            raise Food99Erro("Motivo de cancelamento que a 99Food não aceita.") from None
        if motivo_id not in MOTIVOS_RECUSA:
            raise Food99Erro("Motivo de cancelamento que a 99Food não aceita.")
        corpo = {"auth_token": auth_token, "order_id": int(order_id), "reason_id": motivo_id}
        if motivo:
            corpo["reason"] = motivo[:200]
        self._chamar("POST", "/v1/order/order/cancel", corpo=corpo)

    def pronto(self, auth_token: str, order_id: int) -> None:
        self._chamar("GET", "/v1/order/order/ready", consulta={"auth_token": auth_token, "order_id": int(order_id)})

    def entregue(self, auth_token: str, order_id: int) -> None:
        self._chamar("GET", "/v1/order/order/delivered", consulta={"auth_token": auth_token, "order_id": int(order_id)})

    # --- loja -----------------------------------------------------------------------------------------------------
    def detalhe_da_loja(self, auth_token: str) -> dict:
        r = self._chamar("GET", "/v1/shop/shop/detail", consulta={"auth_token": auth_token})
        dados = r.get("data")
        if not isinstance(dados, dict):
            raise Food99Erro("A 99Food não devolveu os dados da loja.")
        return dados
