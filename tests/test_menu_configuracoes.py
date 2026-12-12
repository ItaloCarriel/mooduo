"""Barra do app Configurações enxuta: Configurações Gerais, Usuários e Empresas (admin), Operação (Pagamentos, Balanças
e Sincronização), Comunicação (e-mail, admin) e Técnico (desenvolvedor). Minha segurança sai da barra e fica na página
Configurações Gerais. As rotas não mudam."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from mooduo import db
from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)

TODOS = {"mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_estoque", "mooduo_catalogo"}
BARRA = ["Configurações Gerais", "Usuários e Empresas", "Operação", "Comunicação", "Técnico"]
ROTAS_ANTIGAS = [
    "/configuracoes", "/conta/seguranca",
    "/configuracoes/usuarios", "/configuracoes/grupos", "/configuracoes/empresas", "/configuracoes/modulos-empresa",
    "/configuracoes/formas-pagamento", "/configuracoes/condicoes-pagamento",
    "/configuracoes/email", "/configuracoes/email/servidores", "/configuracoes/email/mensagens",
    "/configuracoes/email/modelos", "/configuracoes/email/descadastros",
    "/configuracoes/balancas", "/configuracoes/balancas/log",
    "/sincronizacao?ver=pendentes", "/sincronizacao?ver=todos",
    "/configuracoes/sequencias", "/configuracoes/layout", "/configuracoes/tecnico/modelos",
    "/configuracoes/tecnico/campos", "/studio/visoes", "/configuracoes/tecnico/regras",
    "/configuracoes/tecnico/direitos", "/studio/acoes", "/studio/agendadas", "/studio/automacoes",
    "/studio/auditoria", "/configuracoes/tecnico/logs",
]


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def _conf(A):
    return next(a for a in A._apps_dentro_de_outro(A.apps_for(TODOS)) if a["key"] == "configuracoes")


def test_barra_tem_no_maximo_cinco_itens_e_operacao_junta_os_grupos():
    A = _web()
    conf = _conf(A)
    rotulos = [m[0] for m in conf["menus"]]
    assert rotulos == BARRA and len(rotulos) <= 5
    operacao = dict(conf["menus"])["Operação"]
    hrefs = [h for _l, h in operacao]
    assert hrefs == ["/configuracoes/formas-pagamento", "/configuracoes/condicoes-pagamento", "/configuracoes/balancas",
                     "/configuracoes/balancas/log", "/sincronizacao?ver=pendentes", "/sincronizacao?ver=todos"]
    assert A.ADMIN_MENUS == {"Usuários e Empresas", "Comunicação", "Métodos de entrega"} and A.DEV_MENUS == {"Técnico"}


def test_sem_operacao_a_vista_a_sincronizacao_cria_o_grupo_antes_de_comunicacao():
    A = _web()
    apps = A.apps_for(TODOS)
    apps = [{**a, "menus": [m for m in a["menus"] if m[0] != "Operação"]} if a["key"] == "configuracoes" else a
            for a in apps]                       # o acesso da pessoa tirou Pagamentos e Balanças
    conf = next(a for a in A._apps_dentro_de_outro(apps) if a["key"] == "configuracoes")
    rotulos = [m[0] for m in conf["menus"]]
    assert rotulos.index("Operação") + 1 == rotulos.index("Comunicação") and "Sincronização" not in rotulos
    assert [h for _l, h in dict(conf["menus"])["Operação"]] == ["/sincronizacao?ver=pendentes",
                                                               "/sincronizacao?ver=todos"]


def test_todos_os_links_antigos_continuam_no_menu():
    A = _web()
    links = {h for _l, h in A.flat_menus(_conf(A)["menus"])}
    assert set(ROTAS_ANTIGAS) - {"/conta/seguranca"} <= links


def _barra(html):
    nav = re.search(r'<nav class="o-menu-sections".*?</nav>', html, re.S).group(0)
    return re.findall(r'<a href="[^"]*"[^>]*>([^<]+)</a>|<summary>([^<]+?)\s*<', nav)


def _rotulos_da_barra(c):
    return [(a or s).strip() for a, s in _barra(c.get("/configuracoes").text)]


def _entrar(c, login, senha):
    assert c.post("/login", data={"login": login, "senha": senha}).status_code == 200


def test_rotas_antigas_respondem_e_barra_do_admin_desenvolvedor():
    with TestClient(_web().app) as c:
        _entrar(c, "admin", ADMIN_PASSWORD)
        assert _rotulos_da_barra(c) == BARRA
        cfg = c.get("/configuracoes").text
        assert 'href="/conta/seguranca"' in cfg and "Minha segurança" in cfg       # bloco Minha conta da página
        assert re.search(r'class="o-setting-box" data-search="[^"]*segurança', cfg)  # a busca da página acha
        for url in ROTAS_ANTIGAS:
            r = c.get(url)
            assert r.status_code == 200 and r.url.path != "/login", url


def _papel(login, *, admin, dev):
    with db.init_pool().connection() as conn:
        conn.execute("UPDATE core_user SET is_admin=%s, is_developer=%s WHERE login=%s", (admin, dev, login))


def test_sem_admin_nao_ve_usuarios_nem_comunicacao_e_sem_dev_nao_ve_tecnico():
    with TestClient(_web().app) as c:
        _entrar(c, "ana", DEMO_PASSWORD)
        barra = _rotulos_da_barra(c)
        assert "Usuários e Empresas" not in barra and "Comunicação" not in barra and "Técnico" not in barra
        assert barra == ["Configurações Gerais", "Operação"]
        assert "Minha segurança" in c.get("/configuracoes").text
    with db.init_pool().connection() as conn:
        antes = conn.execute("SELECT is_admin, is_developer FROM core_user WHERE login='ana'").fetchone()
    _papel("ana", admin=True, dev=False)
    try:
        with TestClient(_web().app) as c:
            _entrar(c, "ana", DEMO_PASSWORD)
            barra = _rotulos_da_barra(c)
            assert "Usuários e Empresas" in barra and "Comunicação" in barra and "Técnico" not in barra
    finally:
        _papel("ana", admin=antes[0], dev=antes[1])
