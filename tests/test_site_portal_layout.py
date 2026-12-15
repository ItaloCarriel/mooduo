"""Todos os modelos do Site herdam o mesmo acesso; o tema não implementa sessão."""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.responses import HTMLResponse

from mooduo.addons.mooduo_website import modelos
from mooduo.web import site_portal_layout as P

_TEMPLATES = Path(__file__).resolve().parents[1] / "mooduo/web/templates"


def _render(**data):
    jinja = Environment(loader=FileSystemLoader(_TEMPLATES), autoescape=select_autoescape())
    return jinja.get_template("site_publico.html").render(
        marca="Empresa de teste", css={}, empresa={"linhas": []}, preview=False, videos={}, vitrines={}, **data,
    )


def test_todos_os_modelos_herdam_acesso_na_moldura():
    assert len(modelos.CODIGOS) > 1
    for modelo in modelos.CODIGOS:
        _, _, paginas = modelos.paginas_do_modelo(modelo, "Empresa de teste")
        for pagina in paginas:
            html = _render(arvore=pagina["blocos"], base="/s/empresa", portal_nav=P.nav("/s/empresa"))
            assert html.count('aria-label="Área do Cliente"') == 1, modelo
            assert '<a href="/s/empresa/conta">Entrar</a>' in html, modelo
            assert "Minha Conta" not in html, modelo


def test_conta_ativa_desloga_por_post_e_nunca_e_cache_publico():
    nav = P.nav("", True, "token-teste")
    html = _render(base="", portal_nav=nav)
    assert '<a href="/conta">Minha Conta</a>' in html
    assert '<form action="/conta/sair" method="post">' in html
    assert 'name="csrf" value="token-teste"' in html
    assert '<a href="/conta">Entrar</a>' not in html
    resposta = P.sem_cache(HTMLResponse(html, headers={"Vary": "Accept-Encoding"}))
    assert resposta.headers["Cache-Control"] == "private, no-store"
    assert set(resposta.headers["Vary"].split(", ")) == {"Accept-Encoding", "Cookie"}


def test_login_usa_o_tema_e_mostra_erro_com_escape_sem_repetir_senha():
    html = _render(
        base="/s/empresa", portal_nav=P.nav("/s/empresa"), titulo="Área do Cliente",
        portal={"tela": "login", "csrf": "token-teste", "erro": "<erro>"},
    )
    assert "site-topo" in html and "site-rodape" in html
    assert '<form class="site-portal-form" action="/s/empresa/conta" method="post">' in html
    assert 'autocomplete="current-password"' in html
    assert 'role="alert">&lt;erro&gt;' in html

def test_convite_nao_mostra_token_no_texto_e_separa_do_login():
    html = _render(
        base="", portal_nav=P.nav(""), titulo="Defina sua senha",
        portal={"tela": "convite", "acao_url": "/conta/convite", "csrf": "x", "token": "token-local"},
    )
    assert 'name="token" value="token-local"' in html
    assert html.count("token-local") == 1
    assert 'autocomplete="new-password"' in html
    assert 'autocomplete="current-password"' not in html


def test_painel_apresenta_somente_campos_publicos_e_estados_vazios():
    html = _render(
        base="", portal_nav=P.nav("", True, "x"), titulo="Minha conta",
        portal={"tela": "inicio", "documentos": [
            {"titulo": "<Fatura>", "numero": "100", "total": "R$ 0,00",
             "referencia": "id-privado", "nota_interna": "anotação privada"}]},
    )
    assert "&lt;Fatura&gt;" in html and "R$ 0,00" in html
    assert "id-privado" not in html and "anotação privada" not in html
    vazio = _render(base="", portal_nav=P.nav("", True, "x"), titulo="Minha conta", portal={"tela": "inicio"})
    assert "Nenhum documento disponível" in vazio

def test_apenas_link_de_documento_gerado_no_portal():
    html = _render(
        base="/s/empresa", portal_nav=P.nav("/s/empresa", True, "x"), titulo="Faturas",
        portal={"tela": "secao", "documentos": [
            {"titulo": "Fatura válida", "referencia": "publica-1", "url": "/s/empresa/conta/documentos/publica-1"},
            {"titulo": "Outro documento", "referencia": "publica-2", "url": "https://outro.invalid/publica-2"},
        ]},
    )
    assert 'href="/s/empresa/conta/documentos/publica-1"' in html
    assert "outro.invalid" not in html
