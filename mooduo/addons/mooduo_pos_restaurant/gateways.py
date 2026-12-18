"""Gateways de Pix. A conta só conhece a interface; trocar de gateway não mexe na comanda.

``Mock`` serve aos testes e ao uso sem gateway contratado. ``MercadoPago`` fala com a API de pagamentos
(``POST /v1/payments`` com ``payment_method_id: pix``): não foi exercitado contra a API real, só contra respostas simuladas.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from decimal import Decimal


class GatewayErro(RuntimeError):
    """Falha ao falar com o gateway, com texto pronto para o operador."""


class GatewayPix(ABC):
    @abstractmethod
    def criar(self, valor: Decimal, descricao: str, referencia: str) -> dict:
        """Gera a cobrança. Devolve ``{"id", "copia_cola"}``. A mesma ``referencia`` não pode cobrar duas vezes."""

    @abstractmethod
    def pago(self, cobranca_id: str) -> bool:
        """Pergunta ao gateway (nunca confia no aviso recebido) se a cobrança foi paga."""


class Mock(GatewayPix):
    cobrancas: dict[str, dict] = {}

    def criar(self, valor, descricao, referencia):
        for cid, c in self.cobrancas.items():
            if c["referencia"] == referencia:
                return {"id": cid, "copia_cola": c["copia_cola"]}
        cid = f"mock-{len(self.cobrancas) + 1}-{referencia[:8]}"
        copia = f"00020126MOCK{cid}5303986540{valor}"
        self.cobrancas[cid] = {"referencia": referencia, "copia_cola": copia, "valor": valor, "pago": False}
        return {"id": cid, "copia_cola": copia}

    def pago(self, cobranca_id):
        return bool(self.cobrancas.get(cobranca_id, {}).get("pago"))

    @classmethod
    def marcar_pago(cls, cobranca_id: str) -> None:
        cls.cobrancas[cobranca_id]["pago"] = True


class MercadoPago(GatewayPix):
    URL = "https://api.mercadopago.com"

    def __init__(self, token: str, email_pagador: str, abrir=None):
        if not token:
            raise GatewayErro("Informe o token do Mercado Pago em Configurações › Restaurante.")
        if not email_pagador:
            raise GatewayErro("Informe o e-mail do pagador padrão em Configurações › Restaurante.")
        self.token, self.email = token, email_pagador
        self._abrir = abrir or urllib.request.urlopen

    def _chamar(self, metodo: str, caminho: str, corpo: dict | None = None, chave: str | None = None) -> dict:
        req = urllib.request.Request(self.URL + caminho, method=metodo,
                                     data=json.dumps(corpo).encode() if corpo is not None else None)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Content-Type", "application/json")
        if chave:
            req.add_header("X-Idempotency-Key", chave)
        try:
            with self._abrir(req, timeout=15) as r:
                dados = json.loads(r.read().decode() or "{}")
        except ValueError:      # JSON inválido ou corpo que não é UTF-8
            raise GatewayErro("O Mercado Pago devolveu uma resposta inválida. Tente de novo.") from None
        except urllib.error.HTTPError as exc:
            raise GatewayErro(f"O Mercado Pago recusou a cobrança (código {exc.code}).") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise GatewayErro("Sem conexão com o Mercado Pago. Tente de novo.") from None
        if not isinstance(dados, dict):
            raise GatewayErro("O Mercado Pago devolveu uma resposta inválida. Tente de novo.")
        return dados

    def criar(self, valor, descricao, referencia):
        r = self._chamar("POST", "/v1/payments", {
            "transaction_amount": float(valor), "description": descricao[:120], "payment_method_id": "pix",
            "payer": {"email": self.email}, "external_reference": referencia,
        }, chave=referencia)
        dados = ((r.get("point_of_interaction") or {}).get("transaction_data") or {})
        if not r.get("id") or not dados.get("qr_code"):
            raise GatewayErro("O Mercado Pago não devolveu o código Pix.")
        return {"id": str(r["id"]), "copia_cola": dados["qr_code"]}

    def pago(self, cobranca_id):
        return self._chamar("GET", f"/v1/payments/{cobranca_id}").get("status") == "approved"


def do_ambiente(env, abrir=None) -> GatewayPix | None:
    """O gateway escolhido na empresa; ``None`` quando o Pix está desligado."""
    from ..mooduo_settings.models import get_value

    qual = get_value(env, "restaurante.pix_gateway") or "nenhum"
    if qual == "mercadopago":
        return MercadoPago(get_value(env, "restaurante.pix_token") or "", get_value(env, "restaurante.pix_email") or "", abrir)
    return None
