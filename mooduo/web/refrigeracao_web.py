"""Refrigeração: painel inicial do aplicativo (``/refrigeracao``). Só existe com o módulo ``mooduo_refrigeracao`` instalado.

As ordens de serviço e a agenda são as do Serviços (``/servicos`` e ``/servicos/agenda``, com ``?app=refrigeracao``), com
as telas do ramo (``mooduo_refrigeracao/views``). Sem o módulo (ou com ele desligado para a empresa) responde 404.

Aqui também ficam os textos da tela que não estão numa visão (título, migalhas, botões do topo da ficha), por ramo
(``records.RAMO_CFG``), como o pet shop e o salão fazem: só valem na empresa do ramo refrigeração.
"""

from .painel_ramo import criar_router

router = criar_router("refrigeracao")


def _ligar_ramo() -> None:
    """Equipamento do cliente: título e migalhas "Equipamentos dos clientes" e, no topo da ficha, só Imprimir e Arquivar
    (com o pet shop instalado, os botões do pet valem para toda ficha de ativo; aqui eles saem). OS sem placa."""
    from .busca_avancada import CAMPOS_FORA_RAMO
    from .records import RAMO_CFG

    RAMO_CFG.setdefault("refrigeracao", {})["svc.ativo"] = {
        "title": "Equipamentos dos clientes", "one": "equipamento do cliente", "plural": "equipamentos dos clientes",
        "female": False, "new_title": "Novo equipamento", "new_label": "Cadastrar equipamento",
        "empty_title": "Nenhum equipamento cadastrado ainda.",
        "empty_text": "O que o cliente traz para o conserto: geladeira, freezer, ar-condicionado, câmara fria…",
        "flow_buttons": None,
    }
    # a OS da refrigeração não tem placa: sai também das sugestões da busca, do filtro personalizado e da exportação
    CAMPOS_FORA_RAMO.setdefault("refrigeracao", {})["svc.ordem"] = frozenset({"placa"})


_ligar_ramo()
