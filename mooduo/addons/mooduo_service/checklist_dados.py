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


def garantir_padroes(env) -> int:
    """Cria os itens padrão da empresa ativa se ela ainda não tem nenhum. Devolve quantos criou."""
    if env.company_id is None:
        return 0
    C = env["svc.checklist"]
    if C.search_count(Filter.TRUE) > 0:
        return 0
    C.create_batch([{"descricao": d, "grupo": g, "ativo": True} for g, itens in PADRAO.items() for d in itens])
    return sum(len(v) for v in PADRAO.values())
