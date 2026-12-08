"""Busca da home (etapa 2): digitar com a tela em foco ou Ctrl+K abre a caixa com apps e menus, como no Odoo.

A lista vem do servidor (``busca_menus.itens_busca``, conferida em tests/test_busca_home_itens.py) e vai embutida na
home; o comportamento do ``home_busca.js`` (texto parcial, acento, setas, Enter, Ctrl+Enter, Esc) é conferido com
node num DOM mínimo (tests/home_busca_harness.js)."""

from __future__ import annotations

import html as _html
import json
import pathlib
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD

RAIZ = pathlib.Path(__file__).resolve().parents[1]
JS = RAIZ / "mooduo" / "web" / "static" / "home_busca.js"
HARNESS = pathlib.Path(__file__).resolve().parent / "home_busca_harness.js"


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _login(web, login):
    web.post("/logout")
    senha = ADMIN_PASSWORD if login == "admin" else DEMO_PASSWORD
    assert web.post("/login", data={"login": login, "senha": senha}).status_code == 200


def _itens_da_home(web) -> list[dict]:
    r = web.get("/")
    assert r.status_code == 200
    m = re.search(r'<script type="application/json" id="o-home-busca-dados">(.*?)</script>', r.text, re.S)
    assert m, "a home precisa trazer a lista da busca"
    return json.loads(m.group(1))


@pytest.fixture()
def ana_so_vendas():
    """A Ana só com o grupo Vendas / Usuário; devolve os grupos originais no fim."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        uid = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
        antes = [r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))]
        with conn.transaction():
            conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
            g = conn.execute("SELECT id FROM acesso_grupo WHERE categoria='vendas' AND nome='Usuário'").fetchone()
            conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g[0], uid))
    yield
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
            for g in antes:
                conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g, uid))


def _rodar(itens: list[dict], passos: list[dict], tmp_path) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node não está instalado")
    cen = tmp_path / "cenario.json"
    cen.write_text(json.dumps({"itens": itens, "passos": passos}, ensure_ascii=False), encoding="utf-8")
    out = subprocess.run([node, str(HARNESS), str(JS), str(cen)], capture_output=True, text=True, encoding="utf-8",
                         timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# Lista fixa para os testes do script (a real é conferida nos testes de servidor abaixo)
ITENS = [
    {"tipo": "app", "key": "financeiro", "nome": "Financeiro", "caminho": ["Financeiro"], "href": "/financeiro/painel"},
    {"tipo": "app", "key": "configuracoes", "nome": "Configurações", "caminho": ["Configurações"], "href": "/configuracoes"},
    {"tipo": "menu", "key": "financeiro", "nome": "Caixa", "caminho": ["Financeiro", "Relatórios", "Caixa"],
     "href": "/financeiro/relatorios/caixa"},
    {"tipo": "menu", "key": "financeiro", "nome": "DRE", "caminho": ["Financeiro", "Relatórios", "DRE"],
     "href": "/financeiro/relatorios/dre"},
    {"tipo": "menu", "key": "configuracoes", "nome": "Usuários", "caminho": ["Configurações", "Usuários e Empresas", "Usuários"],
     "href": "/configuracoes/usuarios"},
    {"tipo": "menu", "key": "x", "nome": "Ruim", "caminho": ["Ruim"], "href": "javascript:alert(1)"},
    {"tipo": "menu", "key": "x", "nome": "Fora", "caminho": ["Fora"], "href": r"/\exemplo.com/x"},
    {"tipo": "menu", "key": "x", "nome": "Fora2", "caminho": ["Fora2"], "href": "//exemplo.com/x"},
]


# servidor --------------------------------------------------------------------------------------------------------------
def test_home_traz_a_caixa_a_lista_e_o_script(web):
    import mooduo.web.app as W

    _login(web, "admin")
    r = web.get("/")
    assert '<dialog id="o-home-busca" class="o-modal o-cmd"' in r.text
    assert re.search(r'<script src="/static/home_busca\.js\?v=[^"]*"></script>', r.text)
    assert 'data-cmd-icone="financeiro"' in r.text                       # ícone do app para os resultados
    itens = _itens_da_home(web)
    assert itens and itens[0]["tipo"] == "app"
    assert any(i["tipo"] == "menu" and len(i["caminho"]) >= 2 for i in itens)
    assert web.get("/static/home_busca.js").status_code == 200
    # a lista embutida é a do gerador único (a mesma da barra de cada app)
    capt: dict = {}
    original = W.templates.TemplateResponse

    def guardar(request, name, data, *a, **k):
        capt.setdefault("data", data)
        return original(request, name, data, *a, **k)

    W.templates.TemplateResponse = guardar
    try:
        web.get("/")
    finally:
        W.templates.TemplateResponse = original
    assert itens == W.templates.env.globals["itens_busca"](capt["data"]["ctx"], capt["data"]["apps"])


def test_tela_sem_acesso_nao_aparece_e_toda_tela_listada_abre(web, ana_so_vendas):
    _login(web, "admin")
    adm = {i["href"] for i in _itens_da_home(web)}
    assert any(h.startswith("/compras") for h in adm)                      # a tela existe para quem tem acesso…
    assert any(h.startswith("/configuracoes/tecnico") for h in adm)
    _login(web, "ana")
    itens = _itens_da_home(web)
    hrefs = {i["href"] for i in itens}
    assert "vendas" in {i["key"] for i in itens if i["tipo"] == "app"}
    assert not any(h.startswith("/compras") for h in hrefs)                 # …e não aparece para quem não tem
    assert not any(h.startswith("/configuracoes/tecnico") for h in hrefs)  # nem o menu técnico (só administrador)
    for h in sorted(hrefs):                                                  # tudo o que aparece ela consegue abrir
        r = web.get(h, follow_redirects=True)
        assert r.status_code == 200, (h, r.status_code)
        assert "/login" not in str(r.url), h


def test_lista_vai_escapada_no_html(web):
    _login(web, "admin")
    bruto = web.get("/").text
    m = re.search(r'id="o-home-busca-dados">(.*?)</script>', bruto, re.S)
    assert "<" not in m.group(1) and _html.unescape(m.group(1)) == m.group(1)


# script ----------------------------------------------------------------------------------------------------------------
def test_digitar_abre_com_o_texto_e_busca_parcial_sem_acento(tmp_path):
    out = _rodar(ITENS, [
        {"tecla": "r", "alvo": "body"}, {"estado": True},
        {"digitar": "relatorios CAIXA"}, {"estado": True},
        {"digitar": "configuraçoes"}, {"estado": True},
        {"digitar": "financ"}, {"estado": True},
        {"digitar": "zzz"}, {"estado": True},
    ], tmp_path)
    e1, e2, e3, e4, e5 = out["estados"]
    assert e1["aberto"] and e1["valor"] == "r" and e1["foco"] == "q"
    assert [(x["grupo"], x["texto"]) for x in e2["linhas"]] == [("Menus", "Financeiro / Relatórios / Caixa")]
    assert e3["linhas"][0] == {"grupo": "Aplicativos", "texto": "Configurações", "href": "/configuracoes", "ativo": True}
    assert ("Menus", "Configurações / Usuários e Empresas / Usuários") in [(x["grupo"], x["texto"]) for x in e3["linhas"]]
    assert [x["grupo"] for x in e4["linhas"]] == ["Aplicativos", "Menus", "Menus"]       # apps primeiro, depois menus
    assert e4["linhas"][0]["texto"] == "Financeiro"
    assert e5["linhas"] == [] and e5["vazio"]
    assert not any("javascript" in (x["href"] or "") for e in out["estados"] for x in e["linhas"])


def test_ctrl_k_abre_vazio_com_tudo_e_esc_fecha(tmp_path):
    out = _rodar(ITENS, [
        {"tecla": "k", "ctrl": True, "alvo": "body"}, {"estado": True},
        {"tecla": "k", "ctrl": True}, {"estado": True},
        {"tecla": "Escape"}, {"estado": True},
        {"tecla": "k", "meta": True, "alvo": "body"}, {"estado": True},
    ], tmp_path)
    aberto, de_novo, fechado, mac = out["estados"]
    assert aberto["aberto"] and aberto["valor"] == "" and len(aberto["linhas"]) == 5     # links fora do Mooduo não entram
    assert de_novo["aberto"] and de_novo["foco"] == "q"                     # Ctrl+K de novo fica na caixa
    assert not fechado["aberto"] and fechado["valor"] == ""
    assert mac["aberto"]
    assert out["navegou"] == []


def test_setas_e_enter_abrem_a_rota_certa(tmp_path):
    out = _rodar(ITENS, [
        {"tecla": "f", "alvo": "body"}, {"digitar": "financeiro"},
        {"tecla": "ArrowDown"}, {"estado": True},
        {"tecla": "Enter"}, {"estado": True},
    ], tmp_path)
    antes, depois = out["estados"]
    assert [x["href"] for x in antes["linhas"] if x["ativo"]] == ["/financeiro/relatorios/caixa"]
    assert out["navegou"] == ["/financeiro/relatorios/caixa"]
    assert not depois["aberto"]


def test_enter_no_primeiro_e_ctrl_enter_em_nova_aba(tmp_path):
    out = _rodar(ITENS, [
        {"tecla": "d", "alvo": "body"}, {"digitar": "dre"}, {"tecla": "Enter", "ctrl": True}, {"estado": True},
        {"tecla": "ArrowUp"}, {"tecla": "Enter"},
    ], tmp_path)
    assert out["novaAba"] == [["/financeiro/relatorios/dre", "_blank"]]
    assert out["estados"][0]["aberto"]                                       # nova aba: a caixa fica aberta
    assert out["navegou"] == ["/financeiro/relatorios/dre"]                  # um resultado só: a seta volta nele


def test_nao_abre_digitando_num_campo_nem_com_atalho_do_navegador(tmp_path):
    out = _rodar(ITENS, [
        {"tecla": "a", "alvo": "campo"}, {"estado": True},
        {"tecla": "c", "ctrl": True, "alvo": "body"}, {"estado": True},
        {"tecla": " ", "alvo": "body"}, {"estado": True},
        {"tecla": "Tab", "alvo": "body"}, {"estado": True},
    ], tmp_path)
    assert not any(e["aberto"] for e in out["estados"])
