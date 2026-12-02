"""Ramo da oficina no Serviços: tipo de ativo "Veículo", tipo de atendimento "Oficina", situações, agenda, execução e aviso.

Antes isso morava no próprio Serviços; agora só existe com o módulo da oficina instalado (como salão, barbearia e
pet shop). Criação idempotente: quem já tem o tipo ou as situações não é alterado.
"""

from __future__ import annotations

from mooduo.orm import Filter

from ..mooduo_service import mensagens as MS
from ..mooduo_service import models as SM
from ..mooduo_service import servico as SV

ATIVO_VEICULO = ("veiculo", "Veículo", "Placa", (
    ("combustivel", "Combustível", "selecao", False, "Gasolina, Etanol, Flex, Diesel, Elétrico"),
    ("cor", "Cor", "texto", False, ""),
    ("quilometragem", "Quilometragem", "numero", False, ""),
))
# (código, nome, tipo de ativo, exige ativo, checklist, aprovação, validade, baixa estoque, comissão, prazo)
TIPO_OFICINA = ("oficina", "Oficina", "veiculo", True, False, True, 15, True, True, 5)
FLUXO = (
    (("orcamento", "Orçamento", "#245c9a", ""), ("aguardando", "Aguardando aprovação", "#9a6b00", "aguarda"),
     ("aprovada", "Aprovada", "#0b6b57", "aprova"), ("execucao", "Em execução", "#245c9a", ""),
     ("peca", "Aguardando peça", "#9a6b00", ""), ("pronta", "Pronta", "#0b6b57", ""),
     ("recusada", "Recusada", "#9b2c2c", "recusa")),
    (("orcamento", "aguardando"), ("aguardando", "aprovada"), ("aguardando", "recusada"), ("recusada", "orcamento"),
     ("aprovada", "execucao"), ("execucao", "peca"), ("peca", "execucao"), ("execucao", "pronta")),
)
AGENDA = (True, 60)                                   # usa agenda, duração padrão (min)
EXECUCAO = (True, True, False, False)                 # vários técnicos, apontamento, assinatura, foto obrigatória
MENSAGEM_PRONTA = "Olá {cliente}, o seu veículo (OS {os}) está pronto para retirada. {empresa}"


def registrar_ramo() -> None:
    """O ramo "oficina" passa a existir no Serviços (configuração Tipo de atendimento, presets e textos)."""
    if not any(x[0] == "veiculo" for x in SV.PRESETS_ATIVO):
        SV.PRESETS_ATIVO.insert(0, ATIVO_VEICULO)
    if not any(x[0] == "oficina" for x in SV.PRESETS_TIPO):
        SV.PRESETS_TIPO.insert(0, TIPO_OFICINA)
    SV.PRESETS_FLUXO.setdefault("oficina", FLUXO)
    SV.CONCLUI.add("oficina_pronta")
    SV.PRESET_AGENDA.setdefault("oficina", AGENDA)
    SV.PRESET_EXECUCAO.setdefault("oficina", EXECUCAO)
    SV.MENUS_FORA.setdefault("oficina", {"Equipamentos"})
    MS.MENSAGENS_PRESET.setdefault("oficina_pronta", MENSAGEM_PRONTA)
    SM.ATENDE_PADRAO_RAMO.setdefault("oficina", "veiculo")


def garantir_servicos(env) -> list:
    """Cria o tipo "Oficina" (com o tipo de ativo Veículo e as situações), se ainda não existir. Devolve os tipos."""
    registrar_ramo()
    SV._criar_preset(env, "oficina")
    tipo = env["svc.tipo"].search(Filter.eq("codigo", "oficina"), limit=1)
    if tipo and not env["svc.situacao"].search_count(Filter.eq("tipo_id", tipo.id)):
        SV._criar_fluxo(env, tipo)                     # tipo pronto sem situações: recebe o fluxo da oficina
    return list(env["svc.tipo"].search(Filter.eq("codigo", "oficina"), limit=10))
