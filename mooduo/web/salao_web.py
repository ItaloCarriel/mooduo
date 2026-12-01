"""Salão de beleza: painel inicial do aplicativo (``/salao``). Só existe com o módulo ``mooduo_salao`` instalado."""

from .painel_ramo import criar_router

router = criar_router("salao")
