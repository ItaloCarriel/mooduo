"""Termos padrão do sistema: modelos prontos para pet shop e clínica, criados junto com o módulo.

Usam os campos do sistema ({cliente}, {cpf}, {pet}, {empresa}, {data}), preenchidos na emissão.
Base consultada: Resolução CFMV nº 1321/2020 (termos da clínica), termos de banho e tosa de redes de pet shop
(política publicada pela Petz), CDC art. 14 (responsabilidade do fornecedor) e LGPD (Lei 13.709/2018, arts. 7º e 18).

São modelos. Antes de usar com clientes, a empresa deve revisar o texto com o seu advogado.
"""

from __future__ import annotations

from mooduo.orm import Filter

TERMOS = [
    {"nome": "Termo de responsabilidade e autorização do banho e tosa", "categoria": "termo", "texto": """
TERMO DE RESPONSABILIDADE E AUTORIZAÇÃO PARA BANHO E TOSA

Eu, {cliente}, CPF {cpf}, tutor(a) do(a) {pet}, autorizo a {empresa} a realizar o banho e/ou a tosa do animal na data de {data}.

1. Estado do animal. Declaro que informei ao atendimento as condições de saúde do animal, alergias, medicamentos em uso,
doenças conhecidas, cirurgias recentes e comportamento. Comprometo-me a manter essas informações atualizadas.

2. Riscos do serviço. Estou ciente de que o banho e a tosa podem causar, mesmo com cuidado da equipe, estresse, agitação,
pequenos cortes na pele, irritação com produtos, queda de pelos e desconforto em animais idosos, filhotes ou com doença.

3. Animais com condições de saúde. Se o animal tiver problema de pele, doença cardíaca, respiratória ou articular, ou estiver
em tratamento, a equipe pode recusar, adiar ou adaptar o serviço, e eu aceito essa decisão.

4. Comportamento. Se o animal apresentar agressividade ou medo intenso, a equipe pode interromper o serviço para proteger
o animal e a equipe, e eu serei comunicado(a) imediatamente.

5. Emergências. Em caso de intercorrência, a equipe acionará o veterinário de confiança indicado por mim ou um veterinário
disponível, e eu responderei pelos custos do atendimento de emergência.

6. Limites. A empresa não responde por doenças ou lesões preexistentes que não tenham sido informadas no cadastro do animal,
nem por danos decorrentes da omissão dessas informações. Os direitos previstos no Código de Defesa do Consumidor são preservados.

7. Retirada. Declaro que retirei o animal no horário combinado e conferi seu estado no momento da entrega.

{empresa}, {data}.
"""},
    {"nome": "Autorização de vacinação e ciência de reações", "categoria": "consentimento", "texto": """
AUTORIZAÇÃO DE VACINAÇÃO

Eu, {cliente}, CPF {cpf}, tutor(a) do(a) {pet}, autorizo a aplicação da vacina indicada no atendimento da {empresa}, em {data}.

1. Declaro que as informações sobre vacinas anteriores, reações, alergias e o estado de saúde do animal estão corretas.
2. Estou ciente de que, após a vacinação, podem ocorrer reações leves e temporárias, como sonolência, febre baixa, dor ou
inchaço no local. Reações graves são raras, mas exigem atendimento veterinário imediato.
3. Entendo que a eficácia da vacina depende do calendário seguido e das doses de reforço indicadas.
4. Autorizo que a empresa me avise, por WhatsApp ou e-mail, quando a próxima dose estiver para vencer.
"""},
    {"nome": "Termo de consentimento para tratamento de dados do tutor (LGPD)", "categoria": "consentimento", "texto": """
CONSENTIMENTO PARA TRATAMENTO DE DADOS PESSOAIS

Eu, {cliente}, CPF {cpf}, declaro que fui informado(a) pela {empresa}, em {data}, sobre o tratamento dos meus dados pessoais,
conforme a Lei Geral de Proteção de Dados (Lei 13.709/2018).

1. Dados tratados: nome, CPF, telefone, e-mail e endereço do tutor; nome, espécie, raça, idade, peso, vacinas e observações
do animal.
2. Finalidades: cadastro, agendamento e execução dos serviços; emissão de documentos fiscais; registro das vacinas e dos
atendimentos; avisos sobre vacinas, pacotes e aniversários do animal.
3. Base legal: execução do serviço contratado e cumprimento de obrigação legal, quando aplicável. Mensagens de divulgação
dependem de autorização específica, que posso dar ou retirar a qualquer momento.
4. Compartilhamento: apenas com quem é necessário para a prestação do serviço (por exemplo, o veterinário responsável
e o contador) e com as autoridades quando a lei exigir.
5. Direitos: confirmar o tratamento, acessar, corrigir, pedir a anonimização ou a exclusão dos dados, e revogar este
consentimento, nos termos do art. 18 da LGPD. Os pedidos são feitos pelo contato da empresa.
6. Guarda: os dados são guardados pelo tempo necessário ao serviço e às obrigações legais.
"""},
    {"nome": "Autorização de uso de imagem do animal", "categoria": "consentimento", "texto": """
AUTORIZAÇÃO DE USO DE IMAGEM

Eu, {cliente}, CPF {cpf}, autorizo a {empresa} a usar fotos e vídeos do(a) {pet}, tirados durante os atendimentos, em
redes sociais e no site da empresa, sem fins de constrangimento ao animal ou ao tutor.

A autorização é gratuita e pode ser revogada a qualquer momento, pedindo a retirada das publicações pelo contato da empresa.
Data: {data}.
"""},
    {"nome": "Termo de ciência de riscos para animal idoso ou com condição de saúde", "categoria": "termo", "texto": """
TERMO DE CIÊNCIA DE RISCOS

Eu, {cliente}, CPF {cpf}, tutor(a) do(a) {pet}, declaro estar ciente de que o animal, por ser idoso ou por apresentar
condição de saúde (informada no cadastro), tem maior risco de complicações durante banho, tosa, contenção e manejo,
como estresse cardíaco e respiratório, queda de pressão, desidratação e fraturas em casos de fragilidade.

Autorizo a execução do serviço com os cuidados adaptados pela equipe, reconhecendo que a empresa pode recusar o serviço
caso avalie que há risco não aceitável. Em caso de intercorrência, autorizo o encaminhamento ao veterinário indicado
por mim ou ao plantão mais próximo.

{empresa}, {data}.
"""},
    {"nome": "Termo de internação e tratamento clínico (CFMV 1321/2020)", "categoria": "termo", "texto": """
TERMO DE INTERNAÇÃO E TRATAMENTO CLÍNICO OU PÓS-CIRÚRGICO

Eu, {cliente}, CPF {cpf}, responsável pelo(a) {pet}, declaro que fui informado(a) pelo médico-veterinário da {empresa}, em
{data}, sobre o estado de saúde do animal, o diagnóstico provisório, o plano de tratamento e a necessidade de internação.

1. Autorizo a internação e o tratamento clínico ou pós-cirúrgico, com os exames e medicamentos indicados.
2. Estou ciente de que a evolução pode não ser a esperada e de que o tratamento pode gerar custos adicionais, que serão
informados antes da realização.
3. Autorizo a equipe a agir em emergência para salvar a vida do animal, comunicando-me assim que possível.
4. Estou ciente dos horários de visita e de retirada e das condições de alta.
"""},
    {"nome": "Termo de consentimento para procedimento anestésico ou cirúrgico (CFMV 1321/2020)", "categoria": "termo", "texto": """
TERMO DE CONSENTIMENTO LIVRE E ESCLARECIDO PARA PROCEDIMENTO ANESTÉSICO OU CIRÚRGICO

Eu, {cliente}, CPF {cpf}, responsável pelo(a) {pet}, autorizo a realização do procedimento indicado pelo médico-veterinário
da {empresa}, em {data}, após ter sido esclarecido(a) sobre:

1. Riscos da anestesia: reações adversas a fármacos, depressão respiratória e cardiovascular, hipotermia e, em casos raros,
óbito, sobretudo em animais idosos, obesos, braquicefálicos ou com doenças prévias.
2. Riscos cirúrgicos: sangramento, infecção, deiscência de sutura e necessidade de nova intervenção.
3. Exames pré-anestésicos: a realização deles reduz os riscos; a recusa deve ser registrada por escrito e isenta a clínica
das consequências previsíveis dela.
4. Em emergência, o médico-veterinário poderá ampliar o procedimento para salvar a vida do animal.

Declaro que todas as minhas dúvidas foram esclarecidas e que assino este termo livremente.
"""},
]


def garantir_termos_padrao(env) -> int:
    """Cria os termos padrão da empresa (uma vez só). Termos já existentes com o mesmo nome não são alterados."""
    criados = 0
    for t in TERMOS:
        if env["petshop.termo"].search(Filter.eq("nome", t["nome"]), limit=1):
            continue
        env["petshop.termo"].create({**t, "padrao": True, "ativo": True})
        criados += 1
    return criados
