"""Cotador da 99Entrega para a simulação de frete do pedido (interface de ``mooduo_entregas.cotacao``).

Estado em 11/12/2026: a 99Entrega API existe e tem etapa de estimativa antes de criar a entrega (a
documentação pública de erros confirma: 4002 estimativa vencida, 6101 endereço diferente do estimado,
``pickup_info.address``/``dropoff_info.address``, ``vehicle_type``), com autenticação por Client ID/Secret
→ Access Token no domínio ``entrega.99app.com`` (teste e produção, distinguidos pelo Client ID).

O que a documentação pública acessível NÃO confirma: a URL/método do endpoint de estimativa (e do token),
os parâmetros completos e os campos da resposta. Sem inventar endpoint, este módulo nasce instalável e
pronto para receber as credenciais; a chamada de cotação é ligada quando o endpoint for confirmado na
documentação completa, que aparece com a conta empresarial aprovada (ambiente de teste primeiro, produção
com aprovação manual da 99). Portal: https://entrega-api.99app.com/docs/en/
"""

from __future__ import annotations

from ..mooduo_entregas.cotacao import CotacaoErro, OpcaoFrete, PedidoCotacao

CHAVES = ["entrega99.client_id", "entrega99.client_secret"]
ROTULOS = {"entrega99.client_id": "Client ID", "entrega99.client_secret": "Client Secret"}
AVISO = ("A cotação da 99 Entrega ainda não está ligada: o endpoint de estimativa só é confirmado na "
         "documentação completa da conta empresarial aprovada. As credenciais já podem ficar salvas em "
         "Configurações › 99 Entrega; com a conta aprovada, a ligação é o passo seguinte.")


class Cotador99:
    codigo = "99"
    nome = "99 Entrega"
    secao = "99 Entrega"
    aguardando_documentacao = True

    def _valores(self, env) -> dict:
        from ..mooduo_settings.models import get_values

        return {k: str(v or "").strip() for k, v in get_values(env, CHAVES).items()}

    def faltando(self, env) -> list[str]:
        valores = self._valores(env)
        return [ROTULOS[k] for k in CHAVES if not valores[k]]

    def configurado(self, env) -> bool:
        return not self.faltando(env)

    def testar(self, env) -> str:
        # Sem endpoint confirmado não há chamada segura para testar; não inventar.
        raise CotacaoErro(AVISO)

    def cotar(self, env, pedido: PedidoCotacao) -> list[OpcaoFrete]:
        raise CotacaoErro(AVISO)


def criar() -> Cotador99:
    return Cotador99()
