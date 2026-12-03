"""Catálogo de serviços do salão: cada um vira um tipo de atendimento do Serviços (agenda, comanda, comissão).

Criação idempotente: roda ao escolher o ramo "Salão de beleza" e ao instalar o módulo. Quem já tem o tipo não é alterado.
"""

from __future__ import annotations

from mooduo.orm import Filter

from ..mooduo_service import servico as SV

# (código, nome, duração padrão em minutos)
SERVICOS = (
    ("salao_corte_feminino", "Corte feminino", 60),
    ("salao_escova", "Escova", 45),
    ("salao_coloracao", "Coloração", 120),
    ("salao_mechas", "Mechas e luzes", 150),
    ("salao_progressiva", "Progressiva e alisamento", 180),
    ("salao_hidratacao", "Hidratação", 60),
    ("salao_penteado", "Penteado e maquiagem", 90),
    ("salao_manicure", "Manicure", 45),
    ("salao_pedicure", "Pedicure", 60),
    ("salao_alongamento", "Alongamento de unhas", 120),
    ("salao_sobrancelha", "Design de sobrancelha", 30),
    ("salao_depilacao", "Depilação", 30),
)

# Situações de cada serviço (mesma forma do pet shop): a última conclui a comanda.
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
    """Cria os tipos de atendimento do salão que ainda não existem. Devolve os tipos da empresa."""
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
            SV._criar_fluxo(env, tipo)                      # tipo pronto sem situações: recebe o fluxo do salão
    return list(Tipo.search(Filter.in_("codigo", [c for c, _n, _d in SERVICOS]), limit=200))
