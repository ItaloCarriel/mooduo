"""Catálogo de serviços da barbearia: cada um vira um tipo de atendimento do Serviços (agenda, comanda, comissão).

Criação idempotente: roda ao escolher o ramo "Barbearia" e ao instalar o módulo. Quem já tem o tipo não é alterado.
"""

from __future__ import annotations

from mooduo.orm import Filter

from ..mooduo_service import servico as SV

# (código, nome, duração padrão em minutos)
SERVICOS = (
    ("barbearia_corte", "Corte masculino", 30),
    ("barbearia_barba", "Barba", 30),
    ("barbearia_corte_barba", "Corte e barba", 60),
    ("barbearia_navalha", "Barba na navalha com toalha quente", 45),
    ("barbearia_pezinho", "Pezinho e acabamento", 15),
    ("barbearia_sobrancelha", "Sobrancelha", 15),
    ("barbearia_pigmentacao", "Pigmentação de barba e cabelo", 45),
    ("barbearia_hidratacao", "Hidratação capilar", 30),
    ("barbearia_luzes", "Luzes e platinado", 120),
    ("barbearia_progressiva", "Progressiva masculina", 90),
    ("barbearia_limpeza_pele", "Limpeza de pele", 30),
)

# Situações de cada serviço (mesma forma do salão e do pet shop): a última conclui a comanda.
FLUXO = (
    (("agendado", "Agendado", "#245c9a", ""), ("chegou", "Cliente chegou", "#9a6b00", ""),
     ("atendimento", "Em atendimento", "#245c9a", ""), ("concluido", "Concluído", "#0b6b57", "")),
    (("agendado", "chegou"), ("chegou", "atendimento"), ("atendimento", "concluido")),
)


def registrar_fluxos() -> None:
    """O fluxo de cada serviço entra na tabela do Serviços, para a criação de situações achar o seu."""
    for codigo, _nome, _dur in SERVICOS:
        SV.PRESETS_FLUXO.setdefault(codigo, FLUXO)
        SV.CONCLUI.add(f"{codigo}_concluido")


def garantir_servicos(env) -> list:
    """Cria os tipos de atendimento da barbearia que ainda não existem. Devolve os tipos da empresa."""
    registrar_fluxos()
    Tipo = env["svc.tipo"]
    for codigo, nome, duracao in SERVICOS:
        tipo = Tipo.search(Filter.eq("codigo", codigo), limit=1)
        if not tipo:
            tipo = Tipo.create({
                "codigo": codigo, "nome": nome, "exige_ativo": False, "exige_checklist": False,
                "exige_aprovacao": False, "baixa_estoque": True, "usa_comissao": True, "prazo_dias": 0,
                "usa_agenda": True, "duracao_min": duracao, "multi_tecnico": False, "usa_apontamento": False,
                "exige_assinatura": False, "exige_anexo": False,
            })
        if not env["svc.situacao"].search_count(Filter.eq("tipo_id", tipo.id)):
            SV._criar_fluxo(env, tipo)                      # tipo pronto sem situações: recebe o fluxo da barbearia
    return list(Tipo.search(Filter.in_("codigo", [c for c, _n, _d in SERVICOS]), limit=200))
