"""Ramo da refrigeração no Serviços: tipo de ativo, tipo de atendimento, situações, agenda, execução, aviso, checklist e
grupos de peças.

Como a oficina: o ramo só existe com o módulo instalado e se registra nas listas do Serviços (sem o Serviços conhecer o
módulo). A criação é idempotente: quem já tem o tipo, as situações, o checklist ou os grupos de peças não é alterado.
"""

from __future__ import annotations

from mooduo.orm import Filter

from ..mooduo_service import checklist_dados as CK
from ..mooduo_service import mensagens as MS
from ..mooduo_service import models as SM
from ..mooduo_service import servico as SV

RAMO = "refrigeracao"

TIPOS_EQUIPAMENTO = ("Geladeira, Freezer, Ar-condicionado split, Ar-condicionado janela, Ar-condicionado cassete, "
                     "Câmara fria, Balcão refrigerado, Expositor, Bebedouro, Máquina de gelo, Outro")
GASES = ("R-22", "R-32", "R-134a", "R-290", "R-404A", "R-407C", "R-410A", "R-600a", "Outro")
TENSOES = "127 V, 220 V, Bivolt, 380 V"

# (chave, rótulo, tipo de dado, obrigatório, opções) — os atributos do equipamento do cliente
ATIVO_REFRIGERACAO = ("refrigeracao", "Equipamento de refrigeração", "Número de série", (
    ("tipo_equipamento", "Tipo de equipamento", "selecao", True, TIPOS_EQUIPAMENTO),
    ("capacidade", "Capacidade (BTU/h ou litros)", "texto", False, ""),
    ("gas", "Gás refrigerante", "selecao", False, ", ".join(GASES)),
    ("tensao", "Tensão", "selecao", False, TENSOES),
    ("local_instalacao", "Local de instalação", "texto", False, ""),
    ("garantia_ate", "Garantia até", "data", False, ""),
))
# (código, nome, tipo de ativo, exige ativo, checklist, aprovação, validade, baixa estoque, comissão, prazo)
TIPO_REFRIGERACAO = (RAMO, "Refrigeração", "refrigeracao", True, False, True, 7, True, True, 5)
FLUXO = (
    (("recebido", "Recebido", "#245c9a", ""), ("diagnostico", "Em diagnóstico", "#245c9a", ""),
     ("aguardando", "Aguardando aprovação", "#9a6b00", "aguarda"), ("aprovada", "Aprovada", "#0b6b57", "aprova"),
     ("reparo", "Em reparo", "#245c9a", ""), ("peca", "Aguardando peça", "#9a6b00", ""),
     ("pronta", "Pronta", "#0b6b57", ""), ("recusada", "Recusada", "#9b2c2c", "recusa")),
    (("recebido", "diagnostico"), ("diagnostico", "aguardando"), ("aguardando", "aprovada"),
     ("aguardando", "recusada"), ("recusada", "diagnostico"), ("aprovada", "reparo"), ("reparo", "peca"),
     ("peca", "reparo"), ("reparo", "pronta")),
)
AGENDA = (True, 120)                                  # instalação e visita técnica marcadas por horário
EXECUCAO = (True, True, True, False)                  # vários técnicos, apontamento, assinatura, foto obrigatória
MENSAGEM_PRONTA = "Olá {cliente}, o seu equipamento (OS {os}) está pronto. {empresa}"
MENUS_FORA = {"Veículos", "Modelos de veículo", "Marcas de veículo", "Fabricantes de veículo", "Equipamentos"}

CHECKLIST = {
    "Recebimento": [
        "Cliente informou o defeito relatado",
        "Tipo, marca, modelo e número de série anotados",
        "Fotos da entrada registradas",
        "Tensão da tomada conferida",
        "Orçamento autorizado pelo cliente",
    ],
    "Diagnóstico": [
        "Equipamento liga normalmente",
        "Compressor parte e desarma corretamente",
        "Corrente do compressor medida",
        "Pressão de sucção e de descarga medidas",
        "Teste de vazamento (espuma ou detector)",
        "Capacitor e relé testados",
        "Termostato ou sensor testado",
        "Ventiladores e motores funcionando",
        "Dreno desobstruído",
    ],
    "Entrega": [
        "Serviço executado conforme a OS",
        "Vácuo e carga de gás registrados",
        "Temperatura de trabalho atingida",
        "Filtros e serpentinas limpos",
        "Peças trocadas devolvidas ao cliente",
        "Cliente orientado sobre garantia e manutenção",
    ],
}

# Grupos de peças: uma linha de produtos e uma sublinha por grupo, para a busca e os relatórios do Catálogo.
LINHA_PECAS = "Refrigeração"
GRUPOS_PECAS = (
    "Compressores", "Gases refrigerantes", "Tubos e conexões de cobre", "Capacitores", "Relés e protetores térmicos",
    "Termostatos e sensores", "Motores e ventiladores", "Filtros secadores", "Placas eletrônicas",
    "Válvulas e capilares", "Isolamento e fitas", "Suportes e acessórios de instalação", "Ferramentas e instrumentos",
)


def registrar_ramo() -> None:
    """O ramo "refrigeracao" passa a existir no Serviços (presets, menus, textos, checklist e OS de ativo)."""
    if not any(x[0] == ATIVO_REFRIGERACAO[0] for x in SV.PRESETS_ATIVO):
        SV.PRESETS_ATIVO.append(ATIVO_REFRIGERACAO)
    if not any(x[0] == RAMO for x in SV.PRESETS_TIPO):
        SV.PRESETS_TIPO.append(TIPO_REFRIGERACAO)
    SV.PRESETS_FLUXO.setdefault(RAMO, FLUXO)
    SV.CONCLUI.add(f"{RAMO}_pronta")
    SV.PRESET_AGENDA.setdefault(RAMO, AGENDA)
    SV.PRESET_EXECUCAO.setdefault(RAMO, EXECUCAO)
    SV.MENUS_FORA.setdefault(RAMO, MENUS_FORA)
    MS.MENSAGENS_PRESET.setdefault(f"{RAMO}_pronta", MENSAGEM_PRONTA)
    SM.ATENDE_PADRAO_RAMO.setdefault(RAMO, "ativo")      # a OS atende o equipamento do cliente (ativo com atributos)
    CK.PADROES_DO_RAMO.setdefault(RAMO, CHECKLIST)


def garantir_checklist(env) -> int:
    """Itens do checklist da refrigeração (recebimento, diagnóstico, entrega). Devolve quantos criou.

    Empresa sem checklist recebe o do ramo pelo Serviços (``checklist_dados.garantir_padroes``). Empresa que já tinha
    outro checklist (ex.: o padrão de veículo) recebe os itens da refrigeração uma vez só: se algum item próprio do ramo
    já existe (ativo ou arquivado), nada é recriado, e quem apagou ou editou não vê voltar."""
    if env.company_id is None:
        return 0
    C = env["svc.checklist"]
    if not C.search_count(Filter.TRUE):
        return CK.garantir_padroes(env)
    comuns = {d for itens in CK.PADRAO.values() for d in itens}         # itens do checklist padrão do Serviços
    proprios = [d for itens in CHECKLIST.values() for d in itens if d not in comuns]
    com_arquivados = Filter.TRUE                          # a busca do ORM não esconde os arquivados
    if C.search_count(Filter.and_(Filter.in_("descricao", proprios), com_arquivados)):
        return 0
    existentes = {c.descricao for c in C.search(com_arquivados, limit=2000)}
    novos = [{"descricao": d, "grupo": g, "ativo": True} for g, itens in CHECKLIST.items() for d in itens
             if d not in existentes]
    if novos:
        C.create_batch(novos)
    return len(novos)


def garantir_grupos_pecas(env) -> int:
    """Linha "Refrigeração" e as sublinhas dos grupos de peças, se ainda não existirem. Devolve quantas criou."""
    if env.company_id is None or "catalogo.linha" not in env:
        return 0
    Linha, Sub = env["catalogo.linha"], env["catalogo.sublinha"]
    linha = Linha.search(Filter.eq("nome", LINHA_PECAS), limit=1)
    criadas = 0
    if not linha:
        linha = Linha.create({"nome": LINHA_PECAS})
        criadas += 1
    existentes = {s.nome for s in Sub.search(Filter.eq("linha_id", linha.id), limit=500)}
    novas = [{"nome": g, "linha_id": linha.id} for g in GRUPOS_PECAS if g not in existentes]
    if novas and not existentes:                       # quem já mexeu nas sublinhas da linha não recebe de novo
        Sub.create_batch(novas)
        criadas += len(novas)
    return criadas


def garantir_servicos(env) -> list:
    """Cria o tipo "Refrigeração" (com o tipo de ativo e as situações) e os grupos de peças. Devolve os tipos."""
    registrar_ramo()
    SV._criar_preset(env, RAMO)
    tipo = env["svc.tipo"].search(Filter.eq("codigo", RAMO), limit=1)
    if tipo and not env["svc.situacao"].search_count(Filter.eq("tipo_id", tipo.id)):
        SV._criar_fluxo(env, tipo)                     # tipo pronto sem situações: recebe o fluxo da refrigeração
    garantir_checklist(env)
    garantir_grupos_pecas(env)
    return list(env["svc.tipo"].search(Filter.eq("codigo", RAMO), limit=10))
