"""Refrigeração: painel inicial do aplicativo (``/refrigeracao``). Só existe com o módulo ``mooduo_refrigeracao`` instalado.

As ordens de serviço e a agenda são as do Serviços (``/servicos`` e ``/servicos/agenda``, com ``?app=refrigeracao``), com
as telas do ramo (``mooduo_refrigeracao/views``). Sem o módulo (ou com ele desligado para a empresa) responde 404.
"""

from .painel_ramo import criar_router

router = criar_router("refrigeracao")
