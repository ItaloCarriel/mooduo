"""Refrigeração: liga o ramo no Serviços quando o módulo está instalado (o instalador importa ``models``).

Não há tabela nem coluna deste módulo. O equipamento do cliente é um ``svc.ativo`` com o tipo "Equipamento de
refrigeração" (atributos em ``svc_ativo.atributos``); o gás é atributo do equipamento e a carga é a quantidade do item de
gás na OS (que já baixa o estoque e entra na nota). A solução aplicada é da OS do Serviços (``svc_ordem.solucao``).
"""

from __future__ import annotations

from ..mooduo_service import servico as SV
from . import servicos as S


def preparar_ordem_refrigeracao(env, vals, rec) -> None:
    """OS nova da refrigeração atende o equipamento do cliente (``atende = "ativo"``).

    A tela da refrigeração esconde "OS de" (``mooduo_refrigeracao.ordem_form_ramo``), então o formulário não manda o
    campo. Sem isto a conferência do Serviços leria "nenhum" e deixaria passar a OS sem o equipamento. Só na criação e
    só quando ninguém informou o campo: a OS que já existe não muda, e os outros ramos não passam por aqui."""
    if rec or vals.get("atende") or SV.ramo(env) != S.RAMO:
        return
    vals["atende"] = "ativo"


def _ligar() -> None:
    S.registrar_ramo()
    if S.garantir_servicos not in SV.GARANTIDORES_RAMO.setdefault(S.RAMO, []):
        SV.GARANTIDORES_RAMO[S.RAMO].append(S.garantir_servicos)
    if preparar_ordem_refrigeracao not in SV.PREPARADORES_ORDEM:
        SV.PREPARADORES_ORDEM.append(preparar_ordem_refrigeracao)


_ligar()
