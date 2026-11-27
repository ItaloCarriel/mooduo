"""Modelos de um clique, um por segmento da empresa.

Cada segmento é um dicionário de conteúdo; ``_montar`` transforma esse conteúdo em páginas de blocos.
As cores não ficam aqui: o site usa as cores da empresa (Configurações › Layout de documentos).
"""

from __future__ import annotations

from mooduo.uuid7 import uuid7


def _id() -> str:
    return str(uuid7())


def bloco(tipo: str, props: dict | None = None, filhos: list | None = None) -> dict:
    return {"id": _id(), "tipo": tipo, "props": props or {}, "filhos": filhos or []}


# --------------------------------------------------------------------------- atalhos de bloco
def secao(filhos, fundo="fundo", espaco="m", borda="nenhuma"):
    return bloco("secao", {"fundo": fundo, "espaco": espaco, "borda": borda}, filhos)


def titulo(texto):
    return bloco("texto", {"texto": texto, "estilo": "titulo"})


def lead(texto):
    return bloco("texto", {"texto": texto, "estilo": "destaque"})


def texto(texto_):
    return bloco("texto", {"texto": texto_})


def banner(titulo_, subtitulo, *, estilo="cheio", selo="", botao="", url="", botao2="", url2=""):
    return bloco("banner", {"titulo": titulo_, "subtitulo": subtitulo, "estilo": estilo, "selo": selo,
                            "botao": botao, "url": url, "botao2": botao2, "url2": url2})


def destaques(titulo_, itens, estilo="lista"):
    return bloco("destaques", {"titulo": titulo_, "estilo": estilo,
                               "itens": [{"titulo": t, "texto": x} for t, x in itens]})


def depoimentos(titulo_, itens):
    return bloco("depoimentos", {"titulo": titulo_,
                                 "itens": [{"texto": t, "autor": a, "detalhe": d} for t, a, d in itens]})


def galeria(titulo_, legendas, colunas=3):
    return bloco("galeria", {"titulo": titulo_, "colunas": colunas,
                             "itens": [{"midia_id": "", "legenda": legenda} for legenda in legendas]})


def servicos(titulo_, itens, botao="", url=""):
    return bloco("servicos", {"titulo": titulo_, "botao": botao, "url": url,
                              "itens": [{"nome": n, "descricao": d, "preco": p, "duracao": t} for n, d, p, t in itens]})


def formulario(titulo_, botao, modo="contato", opcoes=(), texto_=""):
    return bloco("formulario", {"titulo": titulo_, "botao": botao, "modo": modo, "opcoes": list(opcoes),
                                "texto": texto_})


def vitrine(titulo_, fonte="catalogo.produto", limite=8, estilo="cards"):
    return bloco("vitrine", {"titulo": titulo_, "fonte": fonte, "limite": limite, "estilo": estilo})


def contato(horario):
    return bloco("contato", {"titulo": "Onde estamos", "horario": horario})


def whatsapp(titulo_, texto_, rotulo, mensagem):
    return bloco("whatsapp", {"titulo": titulo_, "texto": texto_, "rotulo": rotulo, "mensagem": mensagem,
                              "estilo": "faixa"})


# --------------------------------------------------------------------------- conteúdo por segmento
HORARIO_COMERCIO = "Segunda a sexta, 8h às 18h\nSábado, 8h às 13h"

SEGMENTOS: dict[str, dict] = {
    "varejo": {
        "rotulo": "Varejo",
        "hero": {"estilo": "dividido", "selo": "Novidades toda semana",
                 "sub": "Tudo o que você precisa, com preço justo e atendimento de perto.",
                 "botao": "Ver produtos", "url": "/produtos"},
        "destaques": [("Retire na loja", "Compre pelo WhatsApp e retire no mesmo dia."),
                      ("Entrega no bairro", "Levamos até você no horário combinado."),
                      ("Troca sem complicação", "Até 30 dias, com a nota da compra.")],
        "vitrine": {"pagina": "Produtos", "slug": "produtos", "titulo": "Mais procurados"},
        "galeria": ["Fachada da loja", "Corredor principal", "Vitrine da semana", "Balcão de atendimento",
                    "Mostruário", "Equipe"],
        "sobre": ("Uma loja feita para o bairro",
                  "Começamos pequenos, atendendo vizinhos pelo nome. Hoje o mix é maior, mas o jeito de atender continua o mesmo: "
                  "a gente ajuda a escolher, separa o pedido e avisa quando chega o que você procura.",
                  [("Preço justo", "Compramos direto e repassamos a diferença."),
                   ("Atendimento de perto", "Quem atende conhece o que vende."),
                   ("Estoque de verdade", "Se está no site, está na prateleira.")]),
        "depoimentos": [("Sempre encontro o que preciso e, quando não tem, eles avisam quando chega.", "Mariana S.", "Cliente há 4 anos"),
                        ("Pedi pelo WhatsApp de manhã e retirei na hora do almoço.", "Carlos E.", "Cliente"),
                        ("Atendimento atencioso e preço melhor que o do shopping.", "Patrícia L.", "Cliente")],
        "whats": ("Não achou o que procura?", "Mande uma mensagem. A gente confere o estoque e separa para você.",
                  "Falar no WhatsApp", "Olá! Vi o site e queria saber se vocês têm"),
    },
    "restaurante": {
        "rotulo": "Restaurante",
        "hero": {"estilo": "cheio", "selo": "Cozinha aberta todos os dias",
                 "sub": "Comida feita na hora, com ingrediente fresco e tempero da casa.",
                 "botao": "Ver o cardápio", "url": "/cardapio", "botao2": "Reservar mesa", "url2": "/reservas"},
        "destaques": [("Feito na hora", "Nada fica esperando no balcão."),
                      ("Delivery próprio", "Entregamos quente, sem taxa de aplicativo."),
                      ("Ambiente para família", "Espaço kids aos fins de semana.")],
        "vitrine": {"pagina": "Cardápio", "slug": "cardapio", "titulo": "Os mais pedidos", "fonte": "rest.item",
                    "estilo": "lista"},
        "agenda": {"pagina": "Reservas", "slug": "reservas", "modo": "reserva", "titulo": "Reserve sua mesa",
                   "texto": "Confirmamos pelo WhatsApp em até 30 minutos.",
                   "opcoes": ["2 pessoas", "3 a 4 pessoas", "5 a 8 pessoas", "Mais de 8 pessoas"],
                   "botao": "Pedir reserva"},
        "galeria": ["Salão principal", "Prato da casa", "Cozinha", "Sobremesas", "Varanda", "Bar"],
        "sobre": ("Receitas de família, cozinha de bairro",
                  "A casa nasceu de receitas que passaram de geração em geração. O cardápio muda com a estação, "
                  "mas os clássicos ficam: quem vem uma vez sempre volta pelo mesmo prato.",
                  [("Ingrediente local", "Compramos de produtores da região."),
                   ("Cozinha à vista", "Você vê o seu prato sendo feito."),
                   ("Porção honesta", "Ninguém sai com fome.")]),
        "depoimentos": [("O melhor almoço da região. A porção é generosa e chega rápido.", "Fernanda M.", "Almoça toda semana"),
                        ("Pedimos o delivery no aniversário e chegou tudo quente e caprichado.", "Rafael T.", "Delivery"),
                        ("Ambiente agradável para ir com as crianças.", "Juliana P.", "Cliente")],
        "whats": ("Pede pelo WhatsApp", "Mande o pedido e a gente avisa o tempo de entrega.",
                  "Pedir agora", "Olá! Quero fazer um pedido:"),
    },
    "servicos": {
        "rotulo": "Serviços",
        "b2b": True,
        "hero": {"estilo": "dividido", "selo": "Atendimento para empresas",
                 "sub": "Resolvemos o problema do começo ao fim, com prazo combinado e relatório de cada visita.",
                 "botao": "Pedir orçamento", "url": "#orcamento"},
        "passos": [("Conte o que precisa", "Você descreve a demanda pelo formulário ou WhatsApp."),
                   ("Receba a proposta", "Visita técnica e orçamento detalhado em até 48 horas."),
                   ("Acompanhe a execução", "Relatório com fotos ao final de cada etapa.")],
        "servicos": {"pagina": "Serviços", "slug": "servicos", "titulo": "O que fazemos",
                     "itens": [("Manutenção preventiva", "Visitas programadas com checklist e relatório.", "Sob consulta", "Mensal"),
                               ("Manutenção corretiva", "Atendimento a chamados com prazo de resposta em contrato.", "Sob consulta", "Até 24h"),
                               ("Visita técnica", "Levantamento no local e diagnóstico.", "Sem custo", "1 a 2h"),
                               ("Projetos e adequações", "Planejamento, execução e documentação técnica.", "Sob consulta", "Por projeto")]},
        "agenda": {"pagina": "Orçamento", "slug": "orcamento", "modo": "orcamento", "titulo": "Peça um orçamento",
                   "texto": "Respondemos em até um dia útil.",
                   "opcoes": ["Manutenção preventiva", "Manutenção corretiva", "Visita técnica", "Projeto"],
                   "botao": "Enviar pedido"},
        "sobre": ("Equipe técnica própria, processo claro",
                  "Atendemos empresas que não podem parar. Cada cliente tem um responsável, um contrato com prazos "
                  "definidos e o histórico de todos os atendimentos à disposição.",
                  [("Responsável único", "Você sempre sabe com quem falar."),
                   ("Prazo em contrato", "Tempo de resposta definido por escrito."),
                   ("Histórico completo", "Relatórios de todas as visitas.")]),
        "depoimentos": [("Reduzimos as paradas não programadas desde que começamos o contrato.", "Roberto A.", "Gerente de operações"),
                        ("Proposta clara, prazo cumprido e relatório com fotos.", "Luciana F.", "Administradora predial"),
                        ("Atendem rápido quando precisamos e avisam antes de cada visita.", "Marcos V.", "Diretor")],
        "whats": ("Precisa de atendimento agora?", "Chame no WhatsApp e fale direto com a equipe técnica.",
                  "Falar com a equipe", "Olá! Preciso de um atendimento:"),
    },
    "petshop": {
        "rotulo": "Pet shop",
        "hero": {"estilo": "dividido", "selo": "Ração, banho e tosa",
                 "sub": "Ração das melhores marcas, acessórios e banho e tosa com hora marcada.",
                 "botao": "Ver produtos", "url": "/produtos", "botao2": "Agendar banho", "url2": "/agendamento"},
        "destaques": [("Entrega de ração", "Pediu até 15h, chega no mesmo dia."),
                      ("Banho e tosa", "Com hora marcada e busca em casa."),
                      ("Ajuda para escolher", "A ração certa para a idade e o porte do seu pet.")],
        "vitrine": {"pagina": "Produtos", "slug": "produtos", "titulo": "Rações e acessórios"},
        "servicos": {"pagina": "Banho e tosa", "slug": "banho-e-tosa", "titulo": "Banho e tosa",
                     "itens": [("Banho", "Shampoo neutro, secagem e perfume.", "a partir de R$ 45", "1h"),
                               ("Banho e tosa higiênica", "Banho completo com aparo das áreas sensíveis.", "a partir de R$ 60", "1h30"),
                               ("Tosa completa", "Na máquina ou na tesoura, do jeito que você pedir.", "a partir de R$ 80", "2h"),
                               ("Hidratação", "Para pelos ressecados e com nós.", "a partir de R$ 35", "30 min")],
                     "botao": "Agendar horário", "url": "/agendamento"},
        "agenda": {"pagina": "Agendamento", "slug": "agendamento", "modo": "agendamento", "titulo": "Agende o banho",
                   "texto": "Confirmamos o horário pelo WhatsApp.",
                   "opcoes": ["Banho", "Banho e tosa higiênica", "Tosa completa", "Hidratação"],
                   "botao": "Pedir horário"},
        "sobre": ("Gente que gosta de bicho",
                  "Somos uma loja de bairro especializada em nutrição animal. Ajudamos a escolher a ração certa, "
                  "entregamos em casa e cuidamos do banho e da tosa com calma, sem pressa e sem susto.",
                  [("Marcas de confiança", "Só trabalhamos com fornecedores oficiais."),
                   ("Entrega rápida", "Ração pesada não precisa ir no braço."),
                   ("Cuidado sem pressa", "Um pet por vez na mesa de banho.")]),
        "depoimentos": [("Peço a ração pelo WhatsApp e chega no mesmo dia. Facilita demais.", "Ana Paula R.", "Tutora do Thor"),
                        ("A tosa ficou perfeita e o atendimento é muito carinhoso.", "Bruno C.", "Tutor da Mel"),
                        ("Me ajudaram a trocar a ração do meu gato idoso. Ele se adaptou bem.", "Sônia M.", "Tutora do Fred")],
        "whats": ("Acabou a ração?", "Mande a marca e o peso. A gente entrega hoje.",
                  "Pedir pelo WhatsApp", "Olá! Quero pedir ração:"),
    },
    "salao": {
        "rotulo": "Salão e estética",
        "hero": {"estilo": "cheio", "selo": "Cabelo, unhas e estética",
                 "sub": "Hora marcada, profissionais experientes e um tempo só para você.",
                 "botao": "Agendar horário", "url": "/agendamento", "botao2": "Ver serviços", "url2": "/servicos"},
        "destaques": [("Hora marcada", "Sem espera na recepção."),
                      ("Produtos profissionais", "Linhas usadas pelos melhores salões."),
                      ("Ambiente tranquilo", "Café, wi-fi e atendimento sem pressa.")],
        "servicos": {"pagina": "Serviços", "slug": "servicos", "titulo": "Serviços",
                     "itens": [("Corte feminino", "Lavagem, corte e finalização.", "a partir de R$ 90", "1h"),
                               ("Coloração", "Raiz ou global, com produto profissional.", "a partir de R$ 150", "2h"),
                               ("Escova", "Modelada ou lisa.", "a partir de R$ 55", "45 min"),
                               ("Manicure e pedicure", "Cutilagem e esmaltação.", "a partir de R$ 60", "1h"),
                               ("Design de sobrancelha", "Com ou sem henna.", "a partir de R$ 40", "30 min"),
                               ("Limpeza de pele", "Higienização, extração e máscara.", "a partir de R$ 140", "1h15")],
                     "botao": "Agendar horário", "url": "/agendamento"},
        "agenda": {"pagina": "Agendamento", "slug": "agendamento", "modo": "agendamento", "titulo": "Agende seu horário",
                   "texto": "Escolha o serviço e o melhor dia. Confirmamos pelo WhatsApp.",
                   "opcoes": ["Corte", "Coloração", "Escova", "Manicure e pedicure", "Sobrancelha", "Limpeza de pele"],
                   "botao": "Pedir horário"},
        "galeria": ["Antes e depois: coloração", "Corte", "Penteado", "Unhas", "Salão", "Equipe"],
        "sobre": ("Beleza com calma",
                  "O salão nasceu para ser um respiro na semana. Cada atendimento começa com uma conversa: "
                  "a gente entende o que você quer antes de pegar a tesoura.",
                  [("Profissionais experientes", "Equipe com formação contínua."),
                   ("Atendimento pontual", "Respeitamos o seu horário."),
                   ("Higiene rigorosa", "Material esterilizado a cada cliente.")]),
        "depoimentos": [("Finalmente achei quem entende o meu cabelo cacheado.", "Larissa N.", "Cliente"),
                        ("Pontuais, cuidadosos e o resultado sempre fica lindo.", "Camila G.", "Cliente há 2 anos"),
                        ("A limpeza de pele é a melhor que já fiz.", "Renata O.", "Cliente")],
        "whats": ("Prefere marcar pelo WhatsApp?", "Mande o serviço e o dia. A gente encaixa você.",
                  "Agendar no WhatsApp", "Olá! Quero agendar um horário para"),
    },
    "clinica": {
        "rotulo": "Clínica e saúde",
        "hero": {"estilo": "centro", "selo": "Consultas e exames",
                 "sub": "Atendimento humano, agenda organizada e resultado com explicação.",
                 "botao": "Agendar consulta", "url": "/agendamento", "botao2": "Especialidades", "url2": "/especialidades"},
        "destaques": [("Agenda em até 7 dias", "Para a maioria das especialidades."),
                      ("Convênios e particular", "Consulte os planos aceitos."),
                      ("Lembrete por WhatsApp", "Você recebe a confirmação um dia antes.")],
        "servicos": {"pagina": "Especialidades", "slug": "especialidades", "titulo": "Especialidades",
                     "itens": [("Clínica geral", "Consulta, check-up e encaminhamentos.", "", "30 min"),
                               ("Cardiologia", "Consulta e eletrocardiograma.", "", "40 min"),
                               ("Dermatologia", "Clínica e estética.", "", "30 min"),
                               ("Pediatria", "Do recém-nascido ao adolescente.", "", "30 min"),
                               ("Nutrição", "Plano alimentar e acompanhamento.", "", "50 min"),
                               ("Fisioterapia", "Ortopédica e respiratória.", "", "50 min")],
                     "botao": "Agendar consulta", "url": "/agendamento"},
        "agenda": {"pagina": "Agendamento", "slug": "agendamento", "modo": "agendamento", "titulo": "Agende sua consulta",
                   "texto": "Informe a especialidade e o melhor período. A recepção confirma com você.",
                   "opcoes": ["Clínica geral", "Cardiologia", "Dermatologia", "Pediatria", "Nutrição", "Fisioterapia"],
                   "botao": "Pedir agendamento"},
        "sobre": ("Cuidado que começa na recepção",
                  "Somos uma clínica multiprofissional. Os profissionais conversam entre si e o seu histórico fica num só "
                  "lugar, para que cada consulta continue de onde a anterior parou.",
                  [("Equipe integrada", "Especialistas que trabalham juntos."),
                   ("Prontuário único", "Seu histórico em um só lugar."),
                   ("Acessibilidade", "Estrutura adaptada e estacionamento.")]),
        "depoimentos": [("Consegui consulta na mesma semana e o médico explicou tudo com calma.", "Helena B.", "Paciente"),
                        ("Recepção atenciosa e sem atraso no horário marcado.", "José R.", "Paciente"),
                        ("Levo meus filhos na pediatria há anos. Confiança total.", "Priscila D.", "Mãe de pacientes")],
        "whats": ("Dúvidas sobre convênio ou preparo de exame?", "A recepção responde pelo WhatsApp em horário comercial.",
                  "Falar com a recepção", "Olá! Tenho uma dúvida sobre"),
    },
    "oficina": {
        "rotulo": "Oficina e auto",
        "hero": {"estilo": "dividido", "selo": "Mecânica geral e revisão",
                 "sub": "Diagnóstico honesto, orçamento antes de mexer e peça com garantia.",
                 "botao": "Agendar revisão", "url": "/agendamento", "botao2": "Ver serviços", "url2": "/servicos"},
        "destaques": [("Orçamento aprovado por você", "Nada é feito sem a sua autorização."),
                      ("Fotos do serviço", "Você vê a peça trocada pelo WhatsApp."),
                      ("Garantia por escrito", "Peças e mão de obra garantidas.")],
        "servicos": {"pagina": "Serviços", "slug": "servicos", "titulo": "Serviços",
                     "itens": [("Revisão completa", "Óleo, filtros e checklist de 40 itens.", "a partir de R$ 250", "3h"),
                               ("Freios", "Pastilhas, discos e fluido.", "a partir de R$ 180", "2h"),
                               ("Suspensão", "Amortecedores, buchas e alinhamento.", "Sob orçamento", "4h"),
                               ("Injeção eletrônica", "Diagnóstico por scanner e limpeza de bicos.", "a partir de R$ 150", "2h"),
                               ("Ar-condicionado", "Higienização e recarga de gás.", "a partir de R$ 200", "2h"),
                               ("Troca de óleo", "Com filtro, enquanto você espera.", "a partir de R$ 120", "40 min")],
                     "botao": "Agendar serviço", "url": "/agendamento"},
        "agenda": {"pagina": "Agendamento", "slug": "agendamento", "modo": "agendamento", "titulo": "Agende o serviço",
                   "texto": "Informe o carro e o problema. Confirmamos o horário pelo WhatsApp.",
                   "opcoes": ["Revisão", "Freios", "Suspensão", "Injeção eletrônica", "Ar-condicionado", "Troca de óleo", "Outro"],
                   "botao": "Pedir horário"},
        "galeria": ["Fachada", "Box de serviço", "Elevador", "Diagnóstico", "Equipe", "Recepção"],
        "sobre": ("Oficina de confiança",
                  "Trabalhamos com transparência: mostramos o problema, explicamos o conserto e só executamos o que "
                  "você aprovar. Equipe treinada e equipamento de diagnóstico atualizado.",
                  [("Transparência", "Orçamento detalhado antes de começar."),
                   ("Equipamento atual", "Scanner para todas as marcas."),
                   ("Garantia", "Por escrito, peça e serviço.")]),
        "depoimentos": [("Me mandaram foto de tudo pelo WhatsApp antes de trocar. Confiança total.", "Diego S.", "Cliente"),
                        ("Preço justo e o carro ficou pronto no horário combinado.", "Vanessa A.", "Cliente"),
                        ("Resolveram um problema que outras oficinas não acharam.", "Paulo H.", "Cliente há 5 anos")],
        "whats": ("Carro com barulho estranho?", "Mande um vídeo pelo WhatsApp. A gente já adianta o diagnóstico.",
                  "Mandar no WhatsApp", "Olá! Meu carro está com"),
    },
    "academia": {
        "rotulo": "Academia",
        "hero": {"estilo": "cheio", "selo": "Aula experimental grátis",
                 "sub": "Musculação, aulas coletivas e acompanhamento para você não desistir no primeiro mês.",
                 "botao": "Agendar aula grátis", "url": "/aula-experimental", "botao2": "Ver planos", "url2": "/planos"},
        "destaques": [("Aberto das 6h às 23h", "Treine no seu horário."),
                      ("Professores no salão", "Ajuda em todos os horários."),
                      ("Avaliação física", "Inclusa em todos os planos.")],
        "servicos": {"pagina": "Planos", "slug": "planos", "titulo": "Planos",
                     "itens": [("Mensal", "Musculação e aulas coletivas.", "R$ 119/mês", "Sem fidelidade"),
                               ("Trimestral", "Musculação, aulas e avaliação a cada mês.", "R$ 99/mês", "3 meses"),
                               ("Anual", "Tudo do trimestral e 2 meses de congelamento.", "R$ 79/mês", "12 meses"),
                               ("Aulas coletivas", "Spinning, funcional, dança e pilates de solo.", "Incluso", "Grade semanal")],
                     "botao": "Agendar aula grátis", "url": "/aula-experimental"},
        "agenda": {"pagina": "Aula experimental", "slug": "aula-experimental", "modo": "agendamento",
                   "titulo": "Agende sua aula grátis", "texto": "Venha conhecer. Um professor acompanha o seu primeiro treino.",
                   "opcoes": ["Musculação", "Funcional", "Spinning", "Dança", "Pilates de solo"],
                   "botao": "Agendar aula"},
        "galeria": ["Salão de musculação", "Sala de spinning", "Funcional", "Aula de dança", "Vestiários", "Recepção"],
        "sobre": ("Treino que cabe na rotina",
                  "Montamos a academia para quem tem pouco tempo e quer resultado. Professores no salão, treino revisado "
                  "todo mês e uma comunidade que ajuda a manter o ritmo.",
                  [("Treino revisado", "Ajuste mensal com o professor."),
                   ("Equipamentos novos", "Manutenção semanal."),
                   ("Comunidade", "Desafios e eventos entre alunos.")]),
        "depoimentos": [("Perdi 12 kg em seis meses com o acompanhamento dos professores.", "Thiago L.", "Aluno"),
                        ("As aulas de funcional são o melhor horário do meu dia.", "Aline F.", "Aluna"),
                        ("Primeira academia em que não desisti depois do primeiro mês.", "Gustavo P.", "Aluno há 1 ano")],
        "whats": ("Quer conhecer antes de fechar?", "Agende a aula experimental pelo WhatsApp.",
                  "Falar com a recepção", "Olá! Quero agendar uma aula experimental"),
    },
    "construcao": {
        "rotulo": "Construção e materiais",
        "hero": {"estilo": "dividido", "selo": "Do básico ao acabamento",
                 "sub": "Material de construção com entrega na obra e orçamento pelo WhatsApp.",
                 "botao": "Pedir orçamento", "url": "/orcamento", "botao2": "Ver produtos", "url2": "/produtos"},
        "destaques": [("Entrega na obra", "Caminhão próprio, com hora combinada."),
                      ("Orçamento em 1 hora", "Mande a lista pelo WhatsApp."),
                      ("Corte e mistura", "Corte de madeira e tinta na cor certa.")],
        "vitrine": {"pagina": "Produtos", "slug": "produtos", "titulo": "Produtos em destaque"},
        "servicos": {"pagina": "Serviços", "slug": "servicos", "titulo": "Serviços da loja",
                     "itens": [("Entrega na obra", "Caminhão com munck para cargas pesadas.", "Consulte o frete", "Mesmo dia"),
                               ("Corte de madeira", "Na medida do seu projeto.", "a partir de R$ 5 o corte", "Na hora"),
                               ("Tintas sob medida", "Máquina de cores com mais de 2 mil tons.", "Sem custo", "15 min"),
                               ("Lista de material", "Levantamento a partir do projeto.", "Sem custo", "1 dia útil")],
                     "botao": "Pedir orçamento", "url": "/orcamento"},
        "agenda": {"pagina": "Orçamento", "slug": "orcamento", "modo": "orcamento", "titulo": "Mande sua lista",
                   "texto": "Cole a lista de material ou descreva a obra. Respondemos com preço e prazo de entrega.",
                   "opcoes": ["Obra nova", "Reforma", "Acabamento", "Hidráulica", "Elétrica"],
                   "botao": "Pedir orçamento"},
        "sobre": ("Parceira da obra",
                  "Atendemos o morador que está reformando e o construtor com várias obras ao mesmo tempo. "
                  "Estoque grande, entrega própria e atendimento que entende de obra.",
                  [("Estoque grande", "Do cimento ao porcelanato."),
                   ("Entrega própria", "Sem depender de terceiros."),
                   ("Atendimento técnico", "Ajuda para calcular a quantidade certa.")]),
        "depoimentos": [("Mandei a lista de manhã e o material chegou na obra à tarde.", "Edson M.", "Mestre de obras"),
                        ("Preço bom e ajudaram a calcular a quantidade certa de piso.", "Cláudia R.", "Reformando a casa"),
                        ("Compro para as minhas obras há anos. Nunca falharam na entrega.", "Ricardo B.", "Construtor")],
        "whats": ("Tem uma lista de material?", "Mande uma foto da lista pelo WhatsApp. O orçamento sai em 1 hora.",
                  "Mandar a lista", "Olá! Quero um orçamento para a seguinte lista:"),
    },
    "industria": {
        "rotulo": "Indústria e B2B",
        "b2b": True,
        "hero": {"estilo": "dividido", "selo": "Fornecimento para empresas",
                 "sub": "Fabricação com padrão de qualidade, lote mínimo flexível e entrega programada.",
                 "botao": "Solicitar cotação", "url": "#orcamento"},
        "passos": [("Envie a especificação", "Desenho, amostra ou referência do produto."),
                   ("Receba a cotação", "Preço, lote mínimo e prazo em até 2 dias úteis."),
                   ("Entrega programada", "Lotes no ritmo da sua produção.")],
        "vitrine": {"pagina": "Produtos", "slug": "produtos", "titulo": "Linha de produtos"},
        "agenda": {"pagina": "Cotação", "slug": "cotacao", "modo": "orcamento", "titulo": "Solicite uma cotação",
                   "texto": "Informe o produto, a quantidade e o prazo. Um consultor comercial responde em até 2 dias úteis.",
                   "opcoes": ["Produto da linha", "Fabricação sob medida", "Revenda", "Outro"],
                   "botao": "Enviar solicitação"},
        "sobre": ("Fabricação com processo",
                  "Produzimos com controle de qualidade em cada lote, rastreabilidade de matéria-prima e equipe "
                  "comercial dedicada a cada cliente.",
                  [("Qualidade controlada", "Inspeção por lote com laudo."),
                   ("Capacidade", "Produção que acompanha o seu crescimento."),
                   ("Atendimento dedicado", "Um consultor para a sua conta.")]),
        "depoimentos": [("Fornecedor que cumpre o prazo de entrega. Raro no mercado.", "Sérgio K.", "Comprador industrial"),
                        ("O desenvolvimento sob medida resolveu um gargalo da nossa linha.", "Adriana T.", "Engenharia de produto"),
                        ("Cotação rápida e laudo de qualidade em todo lote.", "Fábio N.", "Gerente de suprimentos")],
        "whats": ("Fale com o comercial", "Atendimento a empresas em horário comercial.",
                  "Falar com o comercial", "Olá! Gostaria de uma cotação para"),
    },
}

CODIGOS = tuple(SEGMENTOS)
ROTULOS = [(codigo, dados["rotulo"]) for codigo, dados in SEGMENTOS.items()]


# --------------------------------------------------------------------------- montagem
def _pagina(nome, slug, blocos, origem=None):
    return {"nome": nome, "slug": slug, "origem": origem or f"modelo:{slug}", "blocos": blocos}


def _faixa_whats(seg):
    t, x, rotulo, msg = seg["whats"]
    return whatsapp(t, x, rotulo, msg)


def _inicio(seg, nome):
    h = seg["hero"]
    blocos = [banner(nome, h["sub"], estilo=h["estilo"], selo=h["selo"], botao=h["botao"], url=h["url"],
                     botao2=h.get("botao2", ""), url2=h.get("url2", ""))]
    if seg.get("b2b"):
        blocos.append(secao([destaques("Como funciona", seg["passos"], "passos")], espaco="l"))
        if seg.get("servicos"):
            blocos.append(secao([servicos(seg["servicos"]["titulo"], seg["servicos"]["itens"])], fundo="superficie", espaco="l"))
        elif seg.get("vitrine"):
            blocos.append(secao([vitrine(seg["vitrine"]["titulo"], limite=8)], fundo="superficie", espaco="l"))
        blocos.append(secao([depoimentos("Quem já trabalha com a gente", seg["depoimentos"])], espaco="l"))
        ag = seg["agenda"]
        blocos.append(secao([bloco("grade", {"colunas": 2}, [
            bloco("secao", {"fundo": "fundo", "espaco": "s", "borda": "nenhuma"}, [
                titulo("Vamos conversar"), lead(ag["texto"])]),
            formulario(ag["titulo"], ag["botao"], ag["modo"], ag["opcoes"]),
        ])], fundo="superficie", espaco="l"))
        return blocos
    blocos.append(secao([destaques("", seg["destaques"])], espaco="m"))
    if seg.get("vitrine"):
        v = seg["vitrine"]
        blocos.append(secao([vitrine(v["titulo"], v.get("fonte", "catalogo.produto"), 8, v.get("estilo", "cards"))],
                            espaco="l"))
    if seg.get("servicos"):
        s = seg["servicos"]
        blocos.append(secao([servicos(s["titulo"], s["itens"][:3], "Ver todos", "/" + s["slug"])],
                            fundo="superficie", espaco="l"))
    blocos.append(secao([depoimentos("O que dizem os clientes", seg["depoimentos"])], espaco="l"))
    blocos.append(_faixa_whats(seg))
    return blocos


def _montar(codigo: str, nome: str):
    seg = SEGMENTOS[codigo]
    paginas = [_pagina("Início", "", _inicio(seg, nome), "modelo:inicio")]
    if seg.get("vitrine"):
        v = seg["vitrine"]
        paginas.append(_pagina(v["pagina"], v["slug"], [
            banner(v["pagina"], "O que está disponível agora.", estilo="centro"),
            secao([vitrine("", v.get("fonte", "catalogo.produto"), 24, v.get("estilo", "cards"))], espaco="l"),
            _faixa_whats(seg),
        ]))
    if seg.get("servicos"):
        s = seg["servicos"]
        paginas.append(_pagina(s["pagina"], s["slug"], [
            banner(s["pagina"], "Valores de referência. O preço final é confirmado no atendimento.", estilo="centro"),
            secao([servicos("", s["itens"], s.get("botao", ""), s.get("url", ""))], espaco="l"),
        ]))
    if seg.get("agenda"):
        ag = seg["agenda"]
        paginas.append(_pagina(ag["pagina"], ag["slug"], [
            banner(ag["titulo"], ag["texto"], estilo="centro"),
            secao([formulario(ag["titulo"], ag["botao"], ag["modo"], ag["opcoes"])], espaco="l"),
        ]))
    if seg.get("galeria"):
        paginas.append(_pagina("Galeria", "galeria", [
            banner("Galeria", "Um pouco do nosso dia a dia.", estilo="centro"),
            secao([galeria("", seg["galeria"])], espaco="l"),
        ]))
    t, x, valores = seg["sobre"]
    paginas.append(_pagina("Sobre", "sobre", [
        banner("Sobre nós", nome, estilo="centro"),
        secao([bloco("grade", {"colunas": 2}, [
            bloco("secao", {"fundo": "fundo", "espaco": "s", "borda": "nenhuma"}, [titulo(t), lead(x)]),
            bloco("imagem", {"midia_id": "", "alt": "Foto da empresa"}),
        ])], espaco="l"),
        secao([destaques("O que nos move", valores)], fundo="superficie", espaco="l"),
    ]))
    paginas.append(_pagina("Depoimentos", "depoimentos", [
        banner("Depoimentos", "Quem já conhece, recomenda.", estilo="centro"),
        secao([depoimentos("", seg["depoimentos"])], espaco="l"),
    ]))
    paginas.append(_pagina("Contato", "contato", [
        banner("Contato", "Fale com a gente pelo canal que preferir.", estilo="centro"),
        secao([bloco("grade", {"colunas": 2}, [
            contato(seg.get("horario", HORARIO_COMERCIO)),
            formulario("Mande uma mensagem", "Enviar", "contato"),
        ])], espaco="l"),
    ]))
    return [], [], paginas


def catalogo() -> list[dict]:
    """Modelos para a galeria da tela do site: código, nome, frase e as páginas que ele cria."""
    saida = []
    for codigo, seg in SEGMENTOS.items():
        nomes = ["Início"]
        for chave in ("vitrine", "servicos", "agenda"):
            if seg.get(chave):
                nomes.append(seg[chave]["pagina"])
        if seg.get("galeria"):
            nomes.append("Galeria")
        nomes += ["Sobre", "Depoimentos", "Contato"]
        saida.append({"codigo": codigo, "rotulo": seg["rotulo"], "frase": seg["hero"]["sub"],
                      "b2b": bool(seg.get("b2b")), "paginas": nomes})
    return saida


def _compat(codigo: str) -> str:
    return codigo if codigo in SEGMENTOS else "varejo"


def paginas_do_modelo(codigo: str, nome: str):
    """Cabeçalho, rodapé e páginas. A primeira página é a inicial.

    O cabeçalho (marca, menu, WhatsApp) e o rodapé (dados da empresa) saem do próprio site_publico.html;
    por isso as listas de cabeçalho e rodapé do modelo vêm vazias.
    """
    return _montar(_compat(codigo), nome)
