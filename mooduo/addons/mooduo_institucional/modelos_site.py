"""Modelos de página do Site da Mooduo: o ponto de partida. Aplicar um modelo cria as páginas que ainda não existem;
as que já existem não são trocadas. "Restaurar" volta uma página ao conteúdo do modelo (a pessoa confirma antes).

O texto dos modelos é genérico e só afirma o que o sistema faz. Nada aqui é preço, prazo ou número: isso vem dos
planos publicados e da ficha de dados públicos. Sem marcador "[...]": o texto é editado, não preenchido.
"""

from __future__ import annotations

MODELOS: dict[str, dict] = {
    "completo": {
        "rotulo": "Site completo",
        "descricao": "Início com destaque, ramos, planos e contato; página de contato; políticas legais.",
        "paginas": [
            {"caminho": "/", "nome": "Início", "inicial": True, "no_menu": False, "ordem": 10,
             "titulo_seo": "", "descricao_seo": "Gestão completa, do caixa ao contábil, para empresas brasileiras.",
             "blocos": [
                 {"tipo": "hero", "props": {"titulo": "Gestão completa, do caixa ao contábil.",
                                             "texto": "Vendas, estoque, fiscal e financeiro em um só sistema, com apps para o seu ramo.",
                                             "botao": "Ver a demonstração", "link": "/contato",
                                             "rotulo": "Sistema de gestão para empresas brasileiras"}},
                 {"tipo": "imagem", "props": {"imagem": "", "legenda": "Financeiro · DRE"}},
                 {"tipo": "texto", "props": {"titulo": "Um sistema só, organizado como a sua empresa.",
                                              "rotulo": "A Mooduo",
                                              "corpo": "Para quem precisa vender, emitir nota e fechar o mês no mesmo lugar. "
                                                       "Cada ramo liga os apps que usa, e todos compartilham o mesmo cadastro.",
                                              "estilo": "duas-colunas"}},
                 {"tipo": "diferenciais", "props": {"titulo": "",
                                                    "itens": "Apps por ramo | Telas próprias para cada segmento.\n"
                                                             "Fiscal brasileiro | NF-e e NFC-e no mesmo sistema.\n"
                                                             "Do caixa ao contábil | Do lançamento ao fechamento em um só lugar."}},
                 {"tipo": "ramos", "props": {"titulo": "Telas pensadas para cada ramo.",
                                             "intro": "Comece pelo app do seu negócio. Vendas, fiscal e financeiro vêm junto."}},
                 {"tipo": "galeria", "props": {"titulo": "Telas do dia a dia", "imagem_1": "", "imagem_2": "",
                                               "imagem_3": ""}},
                 {"tipo": "integracoes", "props": {"titulo": "Integrações da Mooduo",
                                                  "intro": "Conecte pagamentos, entregas, atendimento e outros serviços. "
                                                           "A disponibilidade depende da configuração de cada empresa."}},
                 {"tipo": "planos", "props": {"titulo": "Escolha como começar.",
                                              "intro": "Os planos e os valores são publicados pela Mooduo."}},
                 {"tipo": "formulario", "props": {"titulo": "Fale com a Mooduo.",
                                                  "intro": "Conte como funciona a sua empresa e mostramos o sistema no seu ramo.",
                                                  "botao": "Enviar"}},
             ]},
            {"caminho": "/solucoes", "nome": "Soluções", "inicial": False, "no_menu": False, "ordem": 15,
             "titulo_seo": "", "descricao_seo": "Soluções por ramo: vendas, fiscal e financeiro em um só sistema.",
             "blocos": [
                 {"tipo": "texto", "props": {"titulo": "Um sistema só, organizado como a sua empresa.",
                                             "corpo": "Cada ramo tem as suas telas. Vendas, compras, estoque, fiscal e "
                                                      "financeiro compartilham o mesmo cadastro.", "estilo": "normal"}},
                 {"tipo": "cards", "props": {"titulo": "Como o sistema organiza o trabalho",
                                             "itens": "Apps por ramo | Restaurante, varejo, loja de roupas e serviços, cada um com telas próprias.\n"
                                                      "Fiscal brasileiro | NF-e e NFC-e, com NCM, CEST e tributação no cadastro do produto.\n"
                                                      "Do caixa ao contábil | Faturas, extrato e conciliação até o DRE e o balanço, com PDF."}},
                 {"tipo": "ramos", "props": {"titulo": "Ramos atendidos", "intro": ""}},
                 {"tipo": "catalogo_modulos", "props": {"titulo": "Módulos e funcionalidades",
                                                       "intro": "Abra cada área para conhecer o que os módulos fazem."}},
                 {"tipo": "chamada", "props": {"titulo": "Quer ver o sistema no seu ramo?",
                                               "texto": "A equipe mostra o sistema com dados de exemplo.",
                                               "botao": "Fale com a Mooduo", "link": "/contato"}},
             ]},
            {"caminho": "/planos", "nome": "Planos", "inicial": False, "no_menu": True, "ordem": 20,
             "titulo_seo": "", "descricao_seo": "Planos e preços.",
             "blocos": [
                 {"tipo": "hero", "props": {"titulo": "Planos e preços",
                                             "texto": "Escolha o plano que cabe no seu negócio.",
                                             "botao": "", "link": ""}},
                 {"tipo": "planos", "props": {"titulo": "", "intro": ""}},
             ]},
            {"caminho": "/contato", "nome": "Contato", "inicial": False, "no_menu": True, "ordem": 30,
             "titulo_seo": "", "descricao_seo": "Fale com a equipe.",
             "blocos": [
                 {"tipo": "hero", "props": {"titulo": "Fale com a gente",
                                             "texto": "Use um dos canais abaixo.", "botao": "", "link": ""}},
                 {"tipo": "contato", "props": {"titulo": "Canais de atendimento", "intro": ""}},
                 {"tipo": "formulario", "props": {"titulo": "Envie uma mensagem",
                                                  "intro": "Respondemos pelo WhatsApp ou pelo e-mail.",
                                                  "botao": "Enviar"}},
             ]},
            {"caminho": "/privacidade", "nome": "Política de privacidade", "inicial": False, "no_menu": True,
             "ordem": 40, "titulo_seo": "", "descricao_seo": "Como tratamos os seus dados.",
             "blocos": [{"tipo": "documento", "props": {"tipo": "privacidade"}}]},
            {"caminho": "/termos", "nome": "Termos de uso", "inicial": False, "no_menu": True, "ordem": 50,
             "titulo_seo": "", "descricao_seo": "Termos de uso do site.",
             "blocos": [{"tipo": "documento", "props": {"tipo": "termos"}}]},
        ],
    },
    "enxuto": {
        "rotulo": "Página única",
        "descricao": "Uma página de apresentação com contato e as políticas legais. Bom para começar.",
        "paginas": [
            {"caminho": "/", "nome": "Início", "inicial": True, "no_menu": False, "ordem": 10,
             "titulo_seo": "", "descricao_seo": "Apresentação e contato.",
             "blocos": [
                 {"tipo": "hero", "props": {"titulo": "Gestão para o seu negócio",
                                             "texto": "Conheça o sistema e fale com a equipe.",
                                             "botao": "Falar com a equipe", "link": "#contato"}},
                 {"tipo": "ramos", "props": {"titulo": "Para quem é", "intro": ""}},
                 {"tipo": "contato", "props": {"titulo": "Contato", "intro": ""}},
                 {"tipo": "formulario", "props": {"titulo": "Fale com a equipe",
                                                  "intro": "", "botao": "Enviar"}},
             ]},
            {"caminho": "/privacidade", "nome": "Política de privacidade", "inicial": False, "no_menu": True,
             "ordem": 40, "titulo_seo": "", "descricao_seo": "Como tratamos os seus dados.",
             "blocos": [{"tipo": "documento", "props": {"tipo": "privacidade"}}]},
            {"caminho": "/termos", "nome": "Termos de uso", "inicial": False, "no_menu": True, "ordem": 50,
             "titulo_seo": "", "descricao_seo": "Termos de uso do site.",
             "blocos": [{"tipo": "documento", "props": {"tipo": "termos"}}]},
        ],
    },
}


def rotulos() -> list[tuple[str, str, str]]:
    return [(codigo, m["rotulo"], m["descricao"]) for codigo, m in MODELOS.items()]


def pagina_do_modelo(codigo: str, caminho: str) -> dict | None:
    for pagina in MODELOS[codigo]["paginas"]:
        if pagina["caminho"] == caminho:
            return pagina
    return None
