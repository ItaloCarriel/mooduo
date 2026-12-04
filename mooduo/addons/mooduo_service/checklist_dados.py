"""Itens de checklist que já vêm cadastrados (recebimento de veículo e de equipamento na oficina).

A carga acontece uma vez por empresa, na primeira vez que a tela de checklist é aberta, e só se a empresa ainda
não tem nenhum item: quem apagou ou editou não vê o cadastro voltar."""

from __future__ import annotations

from mooduo.orm import Filter

# grupo → itens
PADRAO: dict[str, list[str]] = {
    "Recebimento": [
        "Documento do veículo / equipamento conferido",
        "Cliente informou o defeito relatado",
        "Fotos da entrada registradas",
        "Objetos pessoais retirados",
        "Chave e controle entregues",
        "Orçamento autorizado pelo cliente",
    ],
    "Estado geral": [
        "Lataria sem avarias novas",
        "Pintura sem riscos ou amassados",
        "Vidros e retrovisores sem trincas",
        "Pneus e rodas em bom estado",
        "Estepe, macaco e chave de roda presentes",
        "Painel sem luzes de alerta acesas",
        "Nível de combustível anotado",
        "Quilometragem anotada",
    ],
    "Motor e fluidos": [
        "Nível do óleo do motor",
        "Nível do líquido de arrefecimento",
        "Nível do fluido de freio",
        "Nível do fluido da direção",
        "Correias e mangueiras",
        "Vazamentos visíveis",
        "Bateria e terminais",
    ],
    "Freios e suspensão": [
        "Pastilhas e discos de freio",
        "Freio de estacionamento",
        "Amortecedores",
        "Buchas e pivôs",
        "Folga na direção",
    ],
    "Elétrica": [
        "Faróis, lanternas e setas",
        "Luz de freio e de ré",
        "Buzina",
        "Limpador e esguicho do para-brisa",
        "Ar-condicionado",
        "Vidros e travas elétricas",
    ],
    "Equipamento": [
        "Equipamento liga normalmente",
        "Acessórios e cabos recebidos",
        "Número de série conferido",
        "Lacres e selos intactos",
        "Teste de funcionamento antes do reparo",
    ],
    "Entrega": [
        "Serviço executado conforme a OS",
        "Teste final realizado",
        "Peças trocadas devolvidas ao cliente",
        "Veículo / equipamento limpo",
        "Cliente orientado sobre garantia e revisão",
    ],
}


# Pet shop: o checklist de recebimento e entrega do pet (sem veículo, quilometragem, equipamento).
PADRAO_PET: dict[str, list[str]] = {
    "Recebimento": [
        "Tutor informou como o pet está",
        "Vacinas e carteirinha conferidas",
        "Pertences do pet anotados",
        "Fotos da entrada registradas",
        "Atendimento autorizado pelo tutor",
    ],
    "Estado geral": [
        "Pelagem sem nós ou sujeira excessiva",
        "Pele sem feridas ou alterações",
        "Ouvidos e olhos sem alterações",
        "Unhas e patas sem lesões",
        "Presença de pulgas ou carrapatos",
        "Peso anotado",
    ],
    "Entrega": [
        "Serviço executado conforme o atendimento",
        "Pet entregue limpo e seco",
        "Pertences devolvidos ao tutor",
        "Tutor orientado sobre cuidados e retorno",
    ],
}

# Descrições do checklist padrão da oficina: o ramo pet shop não as oferece nem as abre num atendimento.
PADRAO_OFICINA: frozenset[str] = (frozenset(d for itens in PADRAO.values() for d in itens)
                                  - frozenset(d for itens in PADRAO_PET.values() for d in itens))

# Ramo com checklist próprio (sem os itens de veículo da oficina). Os módulos de ramo acrescentam o seu
# (ex.: mooduo_refrigeracao); ramo fora daqui usa o PADRAO.
PADROES_DO_RAMO: dict[str, dict[str, list[str]]] = {"petshop": PADRAO_PET}


def garantir_padroes(env) -> int:
    """Cria os itens padrão da empresa ativa se ela ainda não tem nenhum. Devolve quantos criou (ramo com checklist
    próprio, como o pet shop: o do ramo)."""
    if env.company_id is None:
        return 0
    C = env["svc.checklist"]
    if C.search_count(Filter.TRUE) > 0:
        return 0
    from .servico import ramo

    padrao = PADROES_DO_RAMO.get(ramo(env), PADRAO)
    C.create_batch([{"descricao": d, "grupo": g, "ativo": True} for g, itens in padrao.items() for d in itens])
    return sum(len(v) for v in padrao.values())
