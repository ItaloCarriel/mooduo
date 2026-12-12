"""Cotador dos Correios para a simulação de frete do pedido (interface de ``mooduo_entregas.cotacao``)."""

from __future__ import annotations

from ..mooduo_entregas.cotacao import CotacaoErro, OpcaoFrete, PedidoCotacao
from .cliente import Cliente

CHAVES = ["correios.usuario", "correios.codigo_acesso", "correios.cartao_postagem",
          "correios.contrato", "correios.dr", "correios.servicos", "correios.ambiente"]
OBRIGATORIAS = CHAVES[:3]
ROTULOS = {
    "correios.usuario": "Usuário idCorreios",
    "correios.codigo_acesso": "Código de acesso às APIs",
    "correios.cartao_postagem": "Cartão de postagem",
}


class CotadorCorreios:
    codigo = "correios"
    nome = "Correios"
    secao = "Correios"          # seção em Configurações onde as credenciais são informadas

    def _config(self, env) -> dict:
        from ..mooduo_settings.models import get_values

        return {k: str(v or "").strip() for k, v in get_values(env, CHAVES).items()}

    def faltando(self, env) -> list[str]:
        """Rótulos dos campos obrigatórios ainda vazios, para a tela dizer exatamente o que falta."""
        config = self._config(env)
        return [ROTULOS[k] for k in OBRIGATORIAS if not config[k]]

    def configurado(self, env) -> bool:
        return not self.faltando(env)

    def testar(self, env) -> str:
        """Confere as credenciais com a chamada leve de token. Devolve texto pronto para o operador."""
        faltam = self.faltando(env)
        if faltam:
            raise CotacaoErro("Faltam credenciais dos Correios: " + ", ".join(faltam) +
                              f". Preencha em Configurações › {self.secao}.")
        config = self._config(env)
        Cliente(config["correios.usuario"], config["correios.codigo_acesso"], config["correios.cartao_postagem"],
                contrato=config["correios.contrato"], dr=config["correios.dr"],
                ambiente=config["correios.ambiente"] or "producao").testar_conexao()
        return "Credenciais dos Correios aceitas. A cotação já pode ser usada na simulação do pedido."

    def cotar(self, env, pedido: PedidoCotacao) -> list[OpcaoFrete]:
        if len(pedido.origem.cep_limpo) != 8:
            raise CotacaoErro("Informe o CEP da empresa no cadastro da empresa para cotar nos Correios.")
        if len(pedido.destino.cep_limpo) != 8:
            raise CotacaoErro("Informe o CEP de destino com 8 números para cotar nos Correios.")
        config = self._config(env)
        cliente = Cliente(
            config["correios.usuario"], config["correios.codigo_acesso"], config["correios.cartao_postagem"],
            contrato=config["correios.contrato"], dr=config["correios.dr"],
            servicos=config["correios.servicos"].split(","),
            ambiente=config["correios.ambiente"] or "producao")
        return cliente.cotar(pedido)


def criar() -> CotadorCorreios:
    return CotadorCorreios()
