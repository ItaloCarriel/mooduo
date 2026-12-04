"""Refrigeração: liga o ramo no Serviços quando o módulo está instalado (o instalador importa ``models``).

Não há tabela nem coluna deste módulo. O equipamento do cliente é um ``svc.ativo`` com o tipo "Equipamento de
refrigeração" (atributos em ``svc_ativo.atributos``); o gás é atributo do equipamento e a carga é a quantidade do item de
gás na OS (que já baixa o estoque e entra na nota). A solução aplicada é da OS do Serviços (``svc_ordem.solucao``).
"""

from __future__ import annotations

from ..mooduo_service import servico as SV
from . import servicos as S


def _ligar() -> None:
    S.registrar_ramo()
    if S.garantir_servicos not in SV.GARANTIDORES_RAMO.setdefault(S.RAMO, []):
        SV.GARANTIDORES_RAMO[S.RAMO].append(S.garantir_servicos)


_ligar()
