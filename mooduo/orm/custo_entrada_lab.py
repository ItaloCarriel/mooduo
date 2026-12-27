"""Fronteira temporária dos documentos de entrada, apenas em laboratório.

Os itens contêm custo, formação de preço, impostos e JSON do cálculo.
Não conceder acesso via atalhos não revisados, mesmo ao grupo de custo.
O serviço interno de importação/cálculo não chama esta guarda.
"""
from .env import AccessError
from .operacoes import modo_lab

MODELOS = frozenset({
    "entrada.nota", "entrada.item", "entrada.parcela",
    "entrada.conferencia", "entrada.conferencia_item",
})
MENSAGEM = "Entrada de mercadoria em revisão de permissões neste laboratório."


def exigir_web(env, *modelos):
    if any(model in MODELOS for model in modelos) and modo_lab(env.conn):
        raise AccessError(MENSAGEM)
