"""Cotador do Uber Direct para a simulação de frete do pedido (interface de ``mooduo_entregas.cotacao``)."""

from __future__ import annotations

from ..mooduo_entregas.cotacao import CotacaoErro, OpcaoFrete, PedidoCotacao
from .cliente import Cliente

CHAVES = ["uber.customer_id", "uber.client_id", "uber.client_secret"]
ROTULOS = {"uber.customer_id": "Customer ID", "uber.client_id": "Client ID", "uber.client_secret": "Client Secret"}


class CotadorUber:
    codigo = "uber"
    nome = "Uber Direct"
    secao = "Uber Direct"

    def _credenciais(self, env) -> dict:
        from ..mooduo_settings.models import get_values

        return {k: str(v or "").strip() for k, v in get_values(env, CHAVES).items()}

    def faltando(self, env) -> list[str]:
        cred = self._credenciais(env)
        return [ROTULOS[k] for k in CHAVES if not cred[k]]

    def configurado(self, env) -> bool:
        return not self.faltando(env)

    def testar(self, env) -> str:
        faltam = self.faltando(env)
        if faltam:
            raise CotacaoErro("Faltam credenciais do Uber Direct: " + ", ".join(faltam) +
                              f". Preencha em Configurações › {self.secao}.")
        cred = self._credenciais(env)
        Cliente(cred["uber.customer_id"], cred["uber.client_id"], cred["uber.client_secret"]).testar_conexao()
        return ("Credenciais do Uber Direct aceitas (Client ID e Client Secret). O Customer ID só é conferido "
                "na primeira cotação.")

    def cotar(self, env, pedido: PedidoCotacao) -> list[OpcaoFrete]:
        if not pedido.destino.logradouro.strip() or not pedido.destino.cidade.strip():
            raise CotacaoErro("O Uber Direct precisa do endereço completo do cliente "
                              "(logradouro, cidade e CEP), não só do CEP. Complete o cadastro do cliente.")
        cred = self._credenciais(env)
        cliente = Cliente(cred["uber.customer_id"], cred["uber.client_id"], cred["uber.client_secret"])
        return cliente.cotar(pedido)


def criar() -> CotadorUber:
    return CotadorUber()
