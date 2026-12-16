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
             "titulo_seo": "", "descricao_seo": "Gestão para o seu negócio, com planos e suporte.",
             "blocos": [
                 {"tipo": "hero", "props": {"titulo": "A gestão do seu negócio em um só lugar",
                                             "texto": "Vendas, estoque, caixa e atendimento no mesmo sistema. "
                                                      "Escolha o ramo do seu negócio e conheça os planos.",
                                             "botao": "Ver planos", "link": "/planos"}},
                 {"tipo": "ramos", "props": {"titulo": "Soluções por ramo",
                                             "intro": "Cada ramo começa com o que o seu negócio mais usa."}},
                 {"tipo": "planos", "props": {"titulo": "Planos", "intro": "Preços em reais, sem surpresas."}},
                 {"tipo": "chamada", "props": {"titulo": "Quer conversar antes de começar?",
                                               "texto": "Fale com a equipe pelo WhatsApp.",
                                               "botao": "Chamar no WhatsApp", "link": "whatsapp"}},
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
