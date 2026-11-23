"""Atendimentos do pet: consulta veterinária e banho e tosa, registrados como ordem de serviço do pet.

* **Banho e tosa** usa o tipo de atendimento "petshop" do Serviços (criado se faltar).
* **Consulta** é um tipo próprio, "consulta", criado aqui com o fluxo: Agendada → Em consulta → Concluída.
* Produto marcado como **vacina** (campo "Tipo na clínica" no produto), quando lançado numa OS de pet, vira a vacina
  aplicada na ficha do pet, com a data de hoje. A próxima dose o usuário preenche na ficha.
"""

from __future__ import annotations

from mooduo import clock
from mooduo.orm import Filter
from mooduo.orm.registry import post_write_hooks

from ..mooduo_service import servico as SV
from ..mooduo_service import models as _servico  # noqa: F401

FLUXO_CONSULTA = (
    (("agendada", "Agendada", "#245c9a", ""), ("em_consulta", "Em consulta", "#9a6b00", ""),
     ("concluida", "Concluída", "#0b6b57", "")),
    (("agendada", "em_consulta"), ("em_consulta", "concluida")),
)
TIPO_CONSULTA = {"codigo": "consulta", "nome": "Consulta veterinária", "exige_ativo": True, "baixa_estoque": True,
                 "usa_comissao": True, "prazo": 0, "agenda": (True, 30), "execucao": (False, False, False, False)}


def _fluxo_consulta_na_tabela() -> None:
    """O fluxo da consulta entra na tabela do Serviços, para o criador de fluxo achá-lo."""
    SV.PRESETS_FLUXO.setdefault("consulta", FLUXO_CONSULTA)
    SV.PRESET_AGENDA.setdefault("consulta", TIPO_CONSULTA["agenda"])
    SV.PRESET_EXECUCAO.setdefault("consulta", TIPO_CONSULTA["execucao"])


def garantir_tipo_consulta(env):
    """Cria o tipo "Consulta veterinária" (uma vez). Devolve o tipo."""
    _fluxo_consulta_na_tabela()
    tipo = env["svc.tipo"].search(Filter.eq("codigo", "consulta"), limit=1)
    if tipo:
        return tipo
    ativo_tipo = env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=1)
    if not ativo_tipo:
        SV._criar_preset(env, "petshop")                 # cria o tipo de ativo "Pet" junto com o banho e tosa
        ativo_tipo = env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=1)
    tipo = env["svc.tipo"].create({
        "codigo": "consulta", "nome": TIPO_CONSULTA["nome"], "tipo_ativo_id": ativo_tipo.id if ativo_tipo else None,
        "exige_ativo": True, "exige_checklist": False, "exige_aprovacao": False, "baixa_estoque": True,
        "usa_comissao": True, "prazo_dias": 0, "usa_agenda": True, "duracao_min": 30,
        "multi_tecnico": False, "usa_apontamento": False, "exige_assinatura": False, "exige_anexo": False,
    })
    SV._criar_fluxo(env, tipo)
    return tipo


def garantir_tipo_banho(env):
    tipo = env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=1)
    if not tipo:
        SV._criar_preset(env, "petshop")
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=1)
    return tipo


def registrar(env, pet, tipo_codigo: str):
    """Abre a ordem de serviço do pet para a consulta ou o banho e tosa. Devolve a ordem."""
    if tipo_codigo not in ("consulta", "banho"):
        raise ValueError("Escolha consulta ou banho e tosa.")
    if not pet or not pet.cliente_id:
        raise ValueError("O pet precisa ter um tutor cadastrado antes de registrar o atendimento.")
    tipo = garantir_tipo_consulta(env) if tipo_codigo == "consulta" else garantir_tipo_banho(env)
    if not tipo:
        raise ValueError("Tipo de atendimento não encontrado.")
    nome_tipo = "Consulta" if tipo_codigo == "consulta" else "Banho e tosa"
    return env["svc.ordem"].create({
        "parceiro_id": pet.cliente_id, "ativo_id": pet.id, "tipo": "servico", "atende": "ativo",
        "tipo_id": tipo.id, "defeito": f"{nome_tipo} de {pet.nome or 'pet'}",
    })


def _vacina_aplicada(records, action) -> None:
    """Item de produto marcado como vacina, numa OS de pet: registra a vacina aplicada na ficha do pet."""
    if getattr(records, "_name", "") != "svc.item" or action != "criado":
        return
    env = records.env
    for item in records:
        r = item._records[0]
        if not r.get("produto_id") or not r.get("ordem_id"):
            continue
        produto = env["core.produto"].browse([r["produto_id"]])
        if not produto or getattr(produto, "farmaco", "") != "vacina":
            continue
        ordem = env["svc.ordem"].browse([r["ordem_id"]])
        if not ordem or not ordem.ativo_id:
            continue
        env["petshop.vacina"].create({"ativo_id": ordem.ativo_id, "nome": produto.nome,
                                      "aplicada_em": clock.now().date(), "lote": None,
                                      "observacao": f"Aplicada na OS {ordem.nome or ''}".strip()})


if _vacina_aplicada not in post_write_hooks:
    post_write_hooks.append(_vacina_aplicada)
