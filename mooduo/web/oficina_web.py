"""Oficina: painel inicial do aplicativo (``/oficina``). Só existe com o módulo ``mooduo_oficina`` instalado.

Os veículos e os cadastros de veículo usam as telas genéricas (``/servicos/veiculos…``, em ``records.py``); o endereço
pertence ao aplicativo Oficina, então sem o módulo (ou com ele desligado para a empresa) responde 404.
"""

from .painel_ramo import criar_router

router = criar_router("oficina")
