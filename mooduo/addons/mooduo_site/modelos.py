"""Modelos prontos do sistema (globais): mercado, serviços e varejo.

Cada modelo é um conjunto de páginas com blocos da biblioteca. Ao aplicar, as páginas são copiadas para o site da
empresa (não apagam o que já existe) e ficam como rascunho: a empresa troca textos, fotos e cores e publica.

Referências usadas para a estrutura (não copiamos imagens nem textos delas):
* Mercado: Freshmart (Orbix Studio, Behance): busca e seções no topo, grade de produtos, retirada e entrega.
* Serviços: Cleaning Service Website (MD Sumon Mia, Behance): oferta de serviços em cards, pedido de orçamento direto.
* Varejo: Calypsea (SoftDoes, Behance): editorial, poucas cores, fotografia grande, informação prática à vista.
  A referência original é um hotel; a estrutura foi adaptada para loja.
"""

from __future__ import annotations

from mooduo.orm import Filter

# Tema visual de cada modelo, tirado das referências (ver capturas do Behance): cores, fonte, cantos e topo.
FONTES = [("sistema", "Sistema (limpa)"), ("serifada", "Serifada"), ("condensada", "Condensada, em maiúsculas"),
          ("caps", "Caixa alta, espaçada")]
CANTOS = [("arredondado", "Arredondado"), ("reto", "Reto")]
HEROS = [("solido", "Cor sólida"), ("gradiente", "Degradê")]

PERGUNTAS = {
    "produtos": "Vai vender produtos pelo site? (mostra a página de produtos e a vitrine)",
    "agendamento": "Recebe agendamento de horário pelo site?",
    "orcamento": "Recebe pedido de orçamento pelo site?",
    "whatsapp": "Mostra o botão de WhatsApp no site?",
}
PERGUNTAS_POR_MODELO = {
    "mercado": ["produtos", "whatsapp"],
    "servicos": ["orcamento", "agendamento", "whatsapp"],
    "varejo": ["produtos", "whatsapp"],
}

TEMAS = {
    "mercado": {"cor_principal": "#1F5A3D", "cor_apoio": "#EAF6D9", "cor_destaque": "#B7E35A", "cor_fundo": "#FFFFFF",
                "cor_texto": "#16281E", "fonte": "serifada", "cantos": "arredondado", "hero": "gradiente"},
    "servicos": {"cor_principal": "#F5D90A", "cor_apoio": "#E4F0E8", "cor_destaque": "#1A1A1A", "cor_fundo": "#FFFFFF",
                 "cor_texto": "#111111", "fonte": "condensada", "cantos": "reto", "hero": "solido"},
    "varejo": {"cor_principal": "#1B2A3A", "cor_apoio": "#E9EDF2", "cor_destaque": "#5B7A99", "cor_fundo": "#F7F8FA",
               "cor_texto": "#1B2A3A", "fonte": "caps", "cantos": "reto", "hero": "solido"},
}

MODELOS = [
    {
        "codigo": "mercado",
        "nome": "Mercado e mercearia",
        "segmento": "varejo",
        "descricao": "Vitrine de produtos, seções do mercado, retirada e entrega.",
        "paginas": [
            {"titulo": "Início", "slug": "inicio", "blocos": [
                {"tipo": "cabecalho", "colunas": 1, "conteudo": {
                    "titulo": "Compras do dia a dia, fresquinhas e perto de você",
                    "subtitulo": "Hortifruti, padaria, laticínios e mercearia. Veja o que chegou hoje.",
                    "botao_texto": "Ver produtos", "botao_link": "produtos"}},
                {"tipo": "cards", "colunas": 4, "conteudo": {"titulo": "Seções", "itens": [
                    {"icone": "🥬", "titulo": "Hortifruti", "texto": "Frutas e legumes escolhidos a cada manhã."},
                    {"icone": "🥖", "titulo": "Padaria", "texto": "Pão quentinho e itens de confeitaria."},
                    {"icone": "🧀", "titulo": "Laticínios", "texto": "Queijos, iogurtes, leite e manteiga."},
                    {"icone": "🛒", "titulo": "Mercearia", "texto": "Arroz, feijão, massas e itens de despensa."}]}},
                {"tipo": "produtos", "colunas": 4, "conteudo": {"titulo": "Destaques da semana", "quantidade": 8}},
                {"tipo": "texto", "colunas": 1, "conteudo": {"titulo": "Entrega e retirada",
                    "texto": "Entregamos no seu bairro e você também pode retirar na loja. Consulte as condições ao fazer o pedido."}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
            {"titulo": "Produtos", "slug": "produtos", "blocos": [
                {"tipo": "produtos", "colunas": 4, "conteudo": {"titulo": "Produtos", "quantidade": 24}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
            {"titulo": "Contato", "slug": "contato", "blocos": [
                {"tipo": "contato", "colunas": 1, "conteudo": {"titulo": "Fale com a loja",
                    "texto": "Tire dúvidas sobre produtos, encomendas e entregas.",
                    "sucesso": "Recebemos sua mensagem. Em breve respondemos."}},
                {"tipo": "mapa_contato", "colunas": 1, "conteudo": {"titulo": "Onde estamos",
                    "horario": "Segunda a sábado, das 7h às 21h. Domingo, das 8h às 13h."}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
        ],
    },
    {
        "codigo": "servicos",
        "nome": "Serviços (limpeza, manutenção, oficina)",
        "segmento": "servicos",
        "descricao": "Oferta de serviços em cards e pedido de orçamento direto pelo site.",
        "paginas": [
            {"titulo": "Início", "slug": "inicio", "blocos": [
                {"tipo": "cabecalho", "colunas": 1, "conteudo": {
                    "titulo": "Serviço profissional para sua casa ou empresa",
                    "subtitulo": "Equipe treinada, materiais adequados e agendamento simples.",
                    "botao_texto": "Pedir orçamento", "botao_link": "contato"}},
                {"tipo": "cards", "colunas": 3, "conteudo": {"titulo": "Nossos serviços", "itens": [
                    {"icone": "🏠", "titulo": "Residencial", "texto": "Limpeza e manutenção de casas e apartamentos."},
                    {"icone": "🏢", "titulo": "Comercial", "texto": "Escritórios, lojas e consultórios, em horário combinado."},
                    {"icone": "🔧", "titulo": "Pós-obra", "texto": "Retirada de resíduos e limpeza fina após a reforma."}]}},
                {"tipo": "texto", "colunas": 1, "conteudo": {"titulo": "Como funciona",
                    "texto": "Você conta o que precisa. Fazemos a visita ou o orçamento e combinamos a data. Sem surpresa no preço."}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
            {"titulo": "Serviços", "slug": "servicos", "blocos": [
                {"tipo": "texto", "colunas": 1, "conteudo": {"titulo": "O que fazemos",
                    "texto": "Trabalhamos com contrato pontual ou recorrente. Conte o tamanho do espaço e o tipo de serviço."}},
                {"tipo": "cards", "colunas": 2, "conteudo": {"itens": [
                    {"icone": "🧽", "titulo": "Limpeza residencial", "texto": "Faxina geral, cozinha, banheiros e vidros."},
                    {"icone": "🪟", "titulo": "Escritórios e lojas", "texto": "Rotina semanal ou diária, fora do horário de pico."},
                    {"icone": "🛋️", "titulo": "Estofados e tapetes", "texto": "Higienização com equipamento próprio."},
                    {"icone": "🏗️", "titulo": "Pós-obra", "texto": "Remoção de poeira, resíduo e manchas de tinta."}]}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
            {"titulo": "Contato", "slug": "contato", "blocos": [
                {"tipo": "contato", "colunas": 1, "conteudo": {"titulo": "Peça seu orçamento",
                    "texto": "Conte o tipo de serviço e o endereço. Respondemos em até um dia útil.",
                    "sucesso": "Recebemos seu pedido de orçamento. Em breve entramos em contato."}},
                {"tipo": "mapa_contato", "colunas": 1, "conteudo": {"titulo": "Atendimento",
                    "horario": "Segunda a sexta, das 8h às 18h."}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
        ],
    },
    {
        "codigo": "varejo",
        "nome": "Loja (varejo)",
        "segmento": "varejo",
        "descricao": "Editorial e sóbrio: destaques, a loja, a história da marca e troca fácil.",
        "paginas": [
            {"titulo": "Início", "slug": "inicio", "blocos": [
                {"tipo": "cabecalho", "colunas": 1, "conteudo": {
                    "titulo": "Peças escolhidas com cuidado",
                    "subtitulo": "Coleção atual, lançamentos e atendimento de quem conhece o produto.",
                    "botao_texto": "Ver a loja", "botao_link": "loja"}},
                {"tipo": "produtos", "colunas": 4, "conteudo": {"titulo": "Lançamentos", "quantidade": 8}},
                {"tipo": "texto", "colunas": 1, "conteudo": {"titulo": "Troca fácil",
                    "texto": "Trocas em até 30 dias, com nota fiscal e a peça sem uso."}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
            {"titulo": "Loja", "slug": "loja", "blocos": [
                {"tipo": "produtos", "colunas": 4, "conteudo": {"titulo": "Todos os produtos", "quantidade": 24}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
            {"titulo": "Sobre", "slug": "sobre", "blocos": [
                {"tipo": "imagem_texto", "colunas": 1, "conteudo": {"titulo": "Nossa história", "posicao": "direita",
                    "texto": "Uma loja pequena, com estoque escolhido a dedo e um atendimento que lembra o nome das pessoas."}},
                {"tipo": "galeria", "colunas": 3, "conteudo": {"titulo": "Na loja", "itens": []}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
            {"titulo": "Contato", "slug": "contato", "blocos": [
                {"tipo": "contato", "colunas": 1, "conteudo": {"titulo": "Fale com a loja",
                    "texto": "Dúvidas sobre tamanhos, estoque e entregas.",
                    "sucesso": "Recebemos sua mensagem. Respondemos em breve."}},
                {"tipo": "mapa_contato", "colunas": 1, "conteudo": {"titulo": "Visite a loja",
                    "horario": "Terça a sábado, das 10h às 19h."}},
                {"tipo": "rodape", "colunas": 1, "conteudo": {"texto": "Todos os direitos reservados."}},
            ]},
        ],
    },
]


def garantir(env) -> int:
    """Cria os modelos que ainda não existem (idempotente). Devolve quantos foram criados agora."""
    criados = 0
    with env.acesso.sistema():
        for m in MODELOS:
            dados = {"paginas": m["paginas"], "tema": TEMAS[m["codigo"]]}
            existente = env["site.modelo"].search(Filter.eq("codigo", m["codigo"]), limit=1)
            if existente:
                if existente.dados != dados:                   # modelo antigo (sem tema) ou página revista: atualiza
                    existente.write({"dados": dados})
                continue
            env["site.modelo"].create({"codigo": m["codigo"], "nome": m["nome"], "segmento": m["segmento"],
                                       "descricao": m["descricao"], "dados": dados})
            criados += 1
    return criados
