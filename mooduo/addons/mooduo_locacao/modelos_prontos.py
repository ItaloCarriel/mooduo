"""Modelos de contrato prontos (impressora, veículo e equipamento), com as seções e cláusulas que eles usam.

São textos de partida, não parecer jurídico: cada modelo leva o aviso de revisão pelo contador ou advogado. Os valores
em branco (______) a empresa preenche ao editar a cláusula. Cláusulas e seções que servem a mais de um modelo são uma
linha só (``codigo`` igual), ligadas a cada modelo pela ordem.

A garantia ``garantir_modelos`` cria, na empresa, o que ainda não existe pelo código. Não mexe no que já existe: uma
cláusula editada, um modelo arquivado ou uma seção tirada de um modelo continuam como a empresa deixou.
"""

from __future__ import annotations

import logging

from mooduo.orm import Filter

log = logging.getLogger(__name__)

AVISO = ("MODELO DE PARTIDA, não é parecer jurídico. Revise com o contador ou advogado antes de usar, preencha os valores "
         "em branco (______) e ajuste as cláusulas à sua operação.")

# codigo: (titulo, texto). Variáveis: {cliente}, {bem}, {inicio}, {fim} e {numero}.
CLAUSULAS = {
    "cl_objeto": ("Objeto da locação",
                  "O LOCADOR cede a {cliente}, em locação, o bem {bem}, nas condições deste contrato ({numero})."),
    "cl_prazo": ("Prazo",
                 "A locação vale de {inicio} a {fim}. Qualquer prorrogação depende de acordo por escrito antes do vencimento."),
    "cl_entrega": ("Entrega e retirada",
                   "A retirada e a devolução são feitas no local combinado, com o checklist preenchido pelas partes. "
                   "O LOCATÁRIO confere o bem na retirada e aponta ali qualquer defeito."),
    "cl_avarias": ("Avarias e responsabilidade",
                   "O LOCATÁRIO responde pelo bem da retirada até a devolução, inclusive por perda, furto ou dano causado "
                   "por uso indevido. O desgaste normal de uso não é cobrado."),
    "cl_multa_pagamento": ("Multa por atraso no pagamento",
                           "O pagamento em atraso sujeita o LOCATÁRIO a multa de 2% sobre o valor em aberto e a juros de "
                           "1% ao mês, contados do vencimento até o pagamento."),
    "cl_atraso_devolucao": ("Devolução fora do prazo",
                            "Se o bem não for devolvido na data prevista, o período excedente é cobrado proporcionalmente, "
                            "pelas tarifas deste contrato, até a devolução efetiva."),
    "cl_alteracoes": ("Alterações",
                      "Qualquer alteração deste contrato deve ser feita por escrito e assinada pelas partes."),
    "cl_comunicacoes": ("Comunicações",
                        "Os avisos entre as partes são válidos quando enviados aos contatos informados no cadastro."),
    "cl_foro": ("Foro",
                "Para dirimir dúvidas deste contrato, fica eleito o foro da comarca da sede do LOCADOR."),
    # impressora
    "cl_imp_mensalidade": ("Mensalidade",
                           "O LOCATÁRIO paga ao LOCADOR a mensalidade de R$ ________ (________), com vencimento todo dia "
                           "____ de cada mês."),
    "cl_imp_franquia": ("Franquia e excedente",
                        "Cada mês inclui franquia de ________ páginas impressas. As páginas que passarem da franquia são "
                        "cobradas a R$ ________ cada uma, na mensalidade seguinte."),
    "cl_imp_uso": ("Uso da impressora",
                   "O LOCATÁRIO usa a impressora só para o fim contratado, com suprimentos originais ou aprovados pelo "
                   "LOCADOR, e não a abre nem faz manutenção por conta própria."),
    "cl_imp_leitura": ("Leitura do medidor na devolução",
                       "Na devolução, o LOCATÁRIO informa a leitura final do medidor. Essa leitura fecha a franquia e o "
                       "excedente do período."),
    # veículo
    "cl_vei_tarifas": ("Diária, semana e mês",
                       "O veículo é cobrado pelo período contratado: diária de R$ ________, semanal de R$ ________ ou "
                       "mensal de R$ ________, conforme a escolha feita no contrato."),
    "cl_vei_caucao": ("Caução (opcional)",
                      "Quando houver caução, de R$ ________, ela é paga na retirada e devolvida em até ____ dias após a "
                      "devolução do veículo, sem avarias, multas de trânsito ou valores em aberto."),
    "cl_vei_uso": ("Uso do veículo",
                   "O LOCATÁRIO conduz o veículo com habilitação válida, não o sublocará nem o levará para fora da área "
                   "autorizada, e responde pelas multas e pedágios do período."),
    "cl_vei_devolucao": ("Devolução do veículo",
                         "O veículo é devolvido limpo, com o mesmo nível de combustível da retirada, os documentos, a chave "
                         "e o estepe. O checklist da devolução registra o estado."),
    # equipamento
    "cl_equ_valor": ("Valor por período",
                     "O equipamento é cobrado por período de ________ (mensal ou de ____ dias), no valor de R$ ________ "
                     "por período, pago na data combinada."),
    "cl_equ_uso": ("Uso do equipamento",
                   "O LOCATÁRIO usa o equipamento para o fim contratado, segue as instruções do fabricante e não o cede a "
                   "terceiros sem autorização por escrito."),
    "cl_equ_devolucao": ("Devolução do equipamento",
                         "O equipamento é devolvido completo, com os acessórios listados no checklist, funcionando e no "
                         "estado da retirada, salvo o desgaste normal."),
}

# codigo: (nome, [códigos das cláusulas, na ordem])
SECOES = {
    "sec_objeto": ("Objeto", ["cl_objeto"]),
    "sec_prazo": ("Prazo", ["cl_prazo"]),
    "sec_entrega": ("Entrega e retirada", ["cl_entrega"]),
    "sec_avarias": ("Avarias e responsabilidade", ["cl_avarias"]),
    "sec_atraso": ("Atraso e multa", ["cl_multa_pagamento", "cl_atraso_devolucao"]),
    "sec_gerais": ("Disposições gerais", ["cl_alteracoes", "cl_comunicacoes"]),
    "sec_foro": ("Foro", ["cl_foro"]),
    "sec_imp_preco": ("Preço e pagamento", ["cl_imp_mensalidade", "cl_imp_franquia"]),
    "sec_imp_uso": ("Uso e conservação", ["cl_imp_uso"]),
    "sec_imp_devolucao": ("Devolução", ["cl_imp_leitura"]),
    "sec_vei_preco": ("Preço e pagamento", ["cl_vei_tarifas", "cl_vei_caucao"]),
    "sec_vei_uso": ("Uso e conservação", ["cl_vei_uso"]),
    "sec_vei_devolucao": ("Devolução", ["cl_vei_devolucao"]),
    "sec_equ_preco": ("Preço e pagamento", ["cl_equ_valor"]),
    "sec_equ_uso": ("Uso e conservação", ["cl_equ_uso"]),
    "sec_equ_devolucao": ("Devolução", ["cl_equ_devolucao"]),
}

# Ordem das seções, igual para os três, com as de cada tipo de bem no lugar dela.
_ORDEM_BASE = ["sec_objeto", "sec_{tipo}_preco", "sec_prazo", "sec_entrega", "sec_{tipo}_uso", "sec_avarias",
               "sec_{tipo}_devolucao", "sec_atraso", "sec_gerais", "sec_foro"]

# codigo: (nome, [códigos das seções, na ordem])
MODELOS = {
    "locacao_impressora": ("Locação de impressora", "imp"),
    "locacao_veiculo": ("Locação de veículo", "vei"),
    "locacao_equipamento": ("Locação de equipamento", "equ"),
}


def _secoes_do_modelo(tipo: str) -> list[str]:
    return [s.replace("{tipo}", tipo) for s in _ORDEM_BASE]


def _existe(env, model: str, codigo: str):
    achados = list(env[model].search(Filter.eq("codigo", codigo), limit=1))
    return achados[0] if achados else None


def _clausula(env, codigo: str, feitos: dict):
    achada = _existe(env, "loc.clausula", codigo)
    if achada:
        return achada
    titulo, texto = CLAUSULAS[codigo]
    feitos["clausulas"] += 1
    return env["loc.clausula"].create({"codigo": codigo, "titulo": titulo, "texto": texto})


def _secao(env, codigo: str, feitos: dict):
    achada = _existe(env, "loc.secao", codigo)
    if achada:
        return achada
    nome, clausulas = SECOES[codigo]
    secao = env["loc.secao"].create({"codigo": codigo, "nome": nome})
    feitos["secoes"] += 1
    for ordem, cl_codigo in enumerate(clausulas, 1):
        cl = _clausula(env, cl_codigo, feitos)
        env["loc.secao_clausula"].create({"secao_id": secao.id, "clausula_id": cl.id, "ordem": ordem})
    return secao


def garantir_modelos(env) -> dict:
    """Cria na empresa ativa os modelos prontos que ainda não existem. Devolve quantos modelos, seções e cláusulas criou.

    Idempotente: rodar de novo não cria nada. Quem já tem um código não é alterado (texto, seções, ativo, nome). Tudo
    ou nada: se a criação falhar no meio (por exemplo, o usuário não pode criar seções), nada fica pela metade.
    """
    feitos = {"modelos": 0, "secoes": 0, "clausulas": 0}
    if not env.company_id:
        return feitos
    if all(_existe(env, "loc.modelo", codigo) for codigo in MODELOS):      # caminho rápido: já está tudo na empresa
        return feitos
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"loc_modelos_prontos:{str(env.company_id).lower()}",))
    with env.conn.transaction():                                             # savepoint: o que falhar desfaz tudo
        for codigo, (nome, tipo) in MODELOS.items():
            if _existe(env, "loc.modelo", codigo):
                continue
            modelo = env["loc.modelo"].create({"codigo": codigo, "nome": nome, "observacao": AVISO})
            feitos["modelos"] += 1
            for ordem, secao_codigo in enumerate(_secoes_do_modelo(tipo), 1):
                secao = _secao(env, secao_codigo, feitos)
                env["loc.modelo_secao"].create({"modelo_id": modelo.id, "secao_id": secao.id, "ordem": ordem})
    if any(feitos.values()):
        log.info("modelos de contrato prontos criados na empresa: %s", feitos)
    return feitos
