"""Registro do ramo da barbearia no Serviços: fluxo de cada serviço, situação que conclui e criação dos tipos.

Este arquivo é carregado quando o módulo está instalado (o instalador importa ``models`` de cada módulo).
"""

from ..mooduo_service import servico as SV
from ..mooduo_service import sincronizacao as SYNC
from . import servicos as S

S.registrar_fluxos()
SV.GARANTIDORES_RAMO.setdefault("barbearia", []).append(S.garantir_servicos)
SYNC.ATIVIDADES_QUE_SINCRONIZAM.add("servicos.barbearia")        # a empresa deste ramo publica eventos para a nuvem
