"""Barbearia: painel inicial do aplicativo (``/barbearia``). Só existe com o módulo ``mooduo_barbearia`` instalado."""

from .painel_ramo import criar_router

router = criar_router("barbearia")
