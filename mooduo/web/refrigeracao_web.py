"""Refrigeração: painel inicial do aplicativo (``/refrigeracao``). Só existe com o módulo ``mooduo_refrigeracao`` instalado.

As ordens de serviço e a agenda são as do Serviços (``/servicos`` e ``/servicos/agenda``, com ``?app=refrigeracao``), com
as telas do ramo (``mooduo_refrigeracao/views``). Sem o módulo (ou com ele desligado para a empresa) responde 404.

Aqui também ficam os ajustes da tela que não estão numa visão, por ramo, como o pet shop e o salão fazem: só valem na
empresa do ramo refrigeração.
"""

from .painel_ramo import criar_router

router = criar_router("refrigeracao")


def _ligar_ramo() -> None:
    """OS sem placa."""
    from .busca_avancada import CAMPOS_FORA_RAMO

    # a OS da refrigeração não tem placa: sai também das sugestões da busca, do filtro personalizado e da exportação
    CAMPOS_FORA_RAMO.setdefault("refrigeracao", {})["svc.ordem"] = frozenset({"placa"})


_ligar_ramo()
