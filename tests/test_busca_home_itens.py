"""Busca de apps e menus da home (etapa 1): a lista de ``itens_busca`` respeita módulo, ramo, grupos, perfil,
personalização e ``dentro_de``, e é igual, item a item, à barra de cada app (fonte única)."""

from __future__ import annotations

import html as _html
import json
import re

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _login(web, login):
    web.post("/logout")
    senha = ADMIN_PASSWORD if login == "admin" else DEMO_PASSWORD
    assert web.post("/login", data={"login": login, "senha": senha}).status_code == 200


def _contexto(web, url="/") -> dict:
    """ctx e apps que o render() entregou ao template (os mesmos da grade e da barra)."""
    import mooduo.web.app as W

    capt: dict = {}
    original = W.templates.TemplateResponse

    def guardar(request, name, data, *a, **k):
        capt.setdefault("data", data)
        return original(request, name, data, *a, **k)

    W.templates.TemplateResponse = guardar
    try:
        r = web.get(url)
    finally:
        W.templates.TemplateResponse = original
    assert r.status_code == 200, (url, r.status_code)
    return capt["data"]


def _itens(ctx, apps):
    import mooduo.web.app as W

    return W.templates.env.globals["itens_busca"](ctx, apps)   # o global do template, como a home vai chamar


def _menus(itens):
    return [i for i in itens if i["tipo"] == "menu"]


def _nav(html: str) -> list[tuple[str, str]]:
    m = re.search(r'<nav class="o-menu-sections".*?</nav>', html, re.S)
    if not m:
        return []
    return [(_html.unescape(h), _html.unescape(re.sub(r"<[^>]+>", "", t)).strip())
            for h, t in re.findall(r'<a\b[^>]*\bhref="([^"]*)"[^>]*>(.*?)</a>', m.group(0), re.S)]


@pytest.fixture()
def grupos_da_ana():
    """Troca os grupos da Ana no teste e devolve os originais no fim."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        uid = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
        antes = [r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))]

    def trocar(*grupos: tuple[str, str]):
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
                for cat, nome in grupos:
                    g = conn.execute("SELECT id FROM acesso_grupo WHERE categoria=%s AND nome=%s", (cat, nome)).fetchone()
                    assert g, (cat, nome)
                    conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g[0], uid))

    yield trocar
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
            for g in antes:
                conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g, uid))


# 1 ----------------------------------------------------------------------------------------------------------------
def test_app_de_modulo_nao_instalado_e_em_breve_ficam_fora(web):
    import mooduo.web.app as W
    from mooduo import db

    _login(web, "admin")
    d = _contexto(web)
    itens = _itens(d["ctx"], d["apps"])
    assert {"tipo", "key", "nome", "caminho", "href"} == set(itens[0])
    assert itens[0]["tipo"] == "app" and all(i["tipo"] == "menu" for i in itens[len([a for a in itens if a["tipo"] == "app"]):])
    assert {i["key"] for i in itens if i["tipo"] == "app"} == {a["key"] for a in d["apps"] if a.get("ready") and a.get("href")}
    assert len(json.dumps(itens, ensure_ascii=False)) > 0
    with db.init_pool().connection() as conn:
        instalados = W.installed_modules(conn)
        apps = W.apps_for(instalados - {"mooduo_frete"}, conn)           # Frete sem o módulo: vira "Em breve"
    assert not next(a for a in apps if a["key"] == "frete")["ready"]
    sem = _itens(d["ctx"], apps)
    assert "frete" not in {i["key"] for i in sem}
    assert not any(i["href"].startswith("/frete") for i in sem)
    assert all(a["ready"] for a in apps if a["key"] in {i["key"] for i in sem})
    assert _itens(d["ctx"], [{**a, "ready": False} for a in apps]) == []                 # tudo "Em breve": nada


# 2 ----------------------------------------------------------------------------------------------------------------
def test_ramo_da_empresa_vale_na_busca(web, conn, companies, monkeypatch):
    import mooduo.web.app as W
    from mooduo.addons.mooduo_core import segmentos as S

    c = companies["C"]
    original = W.company_setting
    monkeypatch.setattr(W, "company_setting",
                        lambda ctx, key: "barbearia" if key == "servicos.tipo_padrao" else original(ctx, key))
    try:
        with conn.transaction():
            S.ajustar(conn, c, {"mooduo_service", "mooduo_barbearia"})
        S.limpar_cache()
        _login(web, "admin")
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        d = _contexto(web)
        itens = _itens(d["ctx"], d["apps"])
        apps = {i["key"] for i in itens if i["tipo"] == "app"}
        assert "barbearia" in apps and "servicos" not in apps and "salao" not in apps
        caminhos = [i["caminho"] for i in _menus(itens)]
        assert ["Barbearia", "Cadastros", "Cadeiras"] in caminhos
        assert ["Barbearia", "Agenda"] in caminhos
        assert not any(c_[0] == "Serviços" for c_ in caminhos)
        agenda = next(i for i in _menus(itens) if i["caminho"] == ["Barbearia", "Agenda"])
        assert agenda["href"] == "/servicos/agenda?app=barbearia"                  # fica no app do ramo, como na barra
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (c,))
        S.limpar_cache()
        web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})


# 3 ----------------------------------------------------------------------------------------------------------------
def test_sem_grupo_nao_ve_o_app_nem_o_cadastro(web, grupos_da_ana):
    import types

    import mooduo.web.app as W
    from mooduo import db
    from mooduo.orm.acesso import Acesso

    grupos_da_ana(("vendas", "Usuário"))
    _login(web, "ana")
    d = _contexto(web)
    itens = _itens(d["ctx"], d["apps"])
    assert "vendas" in {i["key"] for i in itens if i["tipo"] == "app"}
    assert "compras" not in {i["key"] for i in itens}
    assert not any(i["href"].startswith("/compras") for i in itens)
    base = W._hrefs_por_modelo()
    with db.init_pool().connection() as conn:
        ac = Acesso(types.SimpleNamespace(conn=conn, user_id=d["ctx"]["user"]["id"]))
        for i in _menus(itens):
            modelo = base.get(i["href"].partition("?")[0])
            assert modelo is None or ac.pode(modelo, "read"), i
        proibidos = {h for h, m in base.items() if not ac.pode(m, "read")}
    assert proibidos                                                     # há cadastros que ela não pode ler…
    assert not any(i["href"].partition("?")[0] in proibidos for i in itens)   # …e nenhum aparece na busca


# 4 ----------------------------------------------------------------------------------------------------------------
def test_menus_de_administrador_e_desenvolvedor(web):
    _login(web, "admin")
    d = _contexto(web)
    ctx = d["ctx"]

    def com(is_admin, is_dev):
        c = {**ctx, "user": {**ctx["user"], "is_admin": is_admin, "is_developer": is_dev}}
        return {tuple(i["caminho"][:2]) for i in _menus(_itens(c, d["apps"]))}

    tudo = com(True, True)
    assert ("Configurações", "Usuários e Empresas") in tudo and ("Configurações", "Técnico") in tudo
    assert ("Configurações", "Comunicação") in tudo
    assert ("Apps", "Técnico") not in tudo           # o Técnico do app Apps repetia Configurações › Técnico e saiu
    nem = com(False, False)
    assert not any(c[1] in ("Usuários e Empresas", "Comunicação", "Técnico") for c in nem if len(c) > 1)
    so_admin = com(True, False)
    assert ("Configurações", "Usuários e Empresas") in so_admin and ("Configurações", "Técnico") not in so_admin


# 5 ----------------------------------------------------------------------------------------------------------------
def test_item_oculto_some_e_renomeado_aparece_com_o_novo_nome(web):
    _login(web, "admin")
    h = web.get("/conta/menus?app=frete").text
    dados = {"app": "frete"}
    for n, chave in re.findall(r'name="k-(\d+)" value="([^"]+)"', h):
        dados.update({"k-" + n: _html.unescape(chave), "p-" + n: n, "r-" + n: ""})
        if chave != "/frete/veiculos":
            dados["v-" + n] = "1"
        if chave == "/frete/condutores":
            dados["r-" + n] = "Motoristas"
    try:
        assert web.post("/conta/menus", data=dados, follow_redirects=False).status_code == 303
        d = _contexto(web)
        menus = _menus(_itens(d["ctx"], d["apps"]))
        assert not any(i["href"] == "/frete/veiculos" for i in menus)
        cond = next(i for i in menus if i["href"] == "/frete/condutores")
        assert cond["nome"] == "Motoristas" and cond["caminho"] == ["Frete", "Cadastros", "Motoristas"]
    finally:
        web.post("/conta/menus/restaurar", data={"app": "frete"})
    d = _contexto(web)
    assert any(i["href"] == "/frete/veiculos" for i in _itens(d["ctx"], d["apps"]))


# 6 ----------------------------------------------------------------------------------------------------------------
def test_app_dentro_de_outro_aparece_no_caminho_do_destino(web):
    _login(web, "admin")
    d = _contexto(web)
    itens = _itens(d["ctx"], d["apps"])
    assert "estoque" not in {i["key"] for i in itens if i["tipo"] == "app"}
    saldo = next(i for i in _menus(itens) if i["href"] == "/estoque")
    assert saldo["caminho"] == ["Catálogo", "Estoque", "Saldo"] and saldo["key"] == "catalogo"
    assert ["Catálogo", "Estoque", "Movimentos"] in [i["caminho"] for i in _menus(itens)]


# 7 ----------------------------------------------------------------------------------------------------------------
def test_parte_contabil_some_para_quem_nao_e_da_contabilidade(web, grupos_da_ana):
    import mooduo.web.app as W

    _login(web, "admin")
    adm = _contexto(web)
    hrefs_adm = {i["href"] for i in _itens(adm["ctx"], adm["apps"])}
    assert W.MENUS_CONTABEIS <= hrefs_adm                                  # o administrador vê tudo
    grupos_da_ana(("financeiro", "Usuário"))
    _login(web, "ana")
    d = _contexto(web)
    itens = _itens(d["ctx"], adm["apps"])                                  # mesmos apps, perfil da Ana
    hrefs = {i["href"] for i in itens}
    assert not (W.MENUS_CONTABEIS & hrefs)
    assert "/financeiro/relatorios/caixa" in hrefs and "/financeiro/lancamentos?f=comissao" in hrefs
    assert not ({"/catalogo/ncm", "/clientes/paises"} & hrefs)              # tabelas só de administrador do app


# 8 ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("login", ["admin", "ana"])
def test_lista_igual_a_barra_de_cada_app(web, login):
    """Fonte única: para cada app, os menus da busca são os links da barra daquele app aberto, na mesma ordem."""
    _login(web, login)
    d = _contexto(web)
    itens = _itens(d["ctx"], d["apps"])
    conferidos = []
    for app in [i for i in itens if i["tipo"] == "app"]:
        r = web.get(app["href"])
        assert r.status_code == 200, app
        aberto = re.search(r'<body class="[^"]*"(?: data-app="([^"]*)")?', r.text)
        if not aberto or aberto.group(1) != app["key"]:
            continue                                                     # a tela inicial abre em outro app
        barra, vistos = [], set()
        for h, t in _nav(r.text):
            if h not in vistos:
                vistos.add(h)
                barra.append((h, t))
        busca = [(i["href"], i["nome"]) for i in _menus(itens) if i["key"] == app["key"]]
        assert busca == barra, (app["key"], busca, barra)
        conferidos.append(app["key"])
    assert len(conferidos) >= (10 if login == "admin" else 1), conferidos
    if login == "admin":
        assert {"catalogo", "financeiro", "configuracoes", "frete"} <= set(conferidos)


# custo --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("login", ["admin", "ana"])
def test_busca_faz_no_maximo_tres_consultas(web, login, monkeypatch):
    import psycopg

    _login(web, login)
    d = _contexto(web)
    n = {"q": 0}
    original = psycopg.Cursor.execute

    def contar(self, *a, **k):
        n["q"] += 1
        return original(self, *a, **k)

    monkeypatch.setattr(psycopg.Cursor, "execute", contar)
    itens = _itens(d["ctx"], d["apps"])
    monkeypatch.undo()
    assert itens and n["q"] <= 3, n
