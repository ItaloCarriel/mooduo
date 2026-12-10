"""Modo desenvolvedor: a baratinha aparece com ?debug=..., fica na sessão, mostra o contexto da tela e só vale para admin."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient


def _client() -> TestClient:
    # o app só importa as telas depois que os modelos existem; o migrate da sessão registra
    from mooduo.web.app import app

    return TestClient(app)


def _login(c: TestClient, user: str) -> None:
    from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD

    c.post("/logout")
    senha = ADMIN_PASSWORD if user == "admin" else DEMO_PASSWORD
    assert c.post("/login", data={"login": user, "senha": senha}).status_code == 200


def test_baratinha_nasce_ligada_no_administrador_e_fica_salva():
    with _client() as c:
        _login(c, "admin")
        assert "o-debug-btn" in c.get("/produtos").text          # o Administrador já nasce com o modo ligado
        assert "o-debug-btn" in c.get("/clientes").text
        assert "Editar filtros" in c.get("/produtos?view=list").text
        assert "Terminal" in c.get("/produtos").text
        assert "o-debug-btn" not in c.get("/produtos?debug=0").text
        assert "o-debug-btn" not in c.get("/produtos").text       # desligar fica salvo
        c.post("/logout")
        _login(c, "admin")
        assert "o-debug-btn" not in c.get("/produtos").text       # no próximo login continua desligado
        assert "o-debug-btn" in c.get("/produtos?debug=1").text
        c.post("/logout")
        _login(c, "admin")
        assert "o-debug-btn" in c.get("/produtos").text           # ligar também fica salvo
        cfg = c.get("/configuracoes").text
        assert "Modo desenvolvedor" in cfg and "form-dev-mode" in cfg
        c.post("/configuracoes/desenvolvedor", data={"developer_mode": "0"})
        assert "o-debug-btn" not in c.get("/produtos").text
        c.post("/configuracoes/desenvolvedor", data={"developer_mode": "1"})
        assert "o-debug-btn" in c.get("/clientes").text


def test_menu_da_lista_e_do_formulario_mostra_modelo_visao_e_registro():
    with _client() as c:
        _login(c, "admin")
        lista = c.get("/produtos?debug=1&view=list").text
        assert "/configuracoes/tecnico/modelos/core.produto" in lista and "Editar lista: visão principal" in lista
        assert "Criar visão herdada" in lista and "/studio/acoes?q=core.produto" in lista
        assert "Metadados" not in lista                                # sem registro aberto
        rid = re.findall(r"/produtos/([0-9a-f-]{36})", lista)[0]
        form = c.get(f"/produtos/{rid}").text
        assert "Metadados" in form and "dlg-dev-meta" in form and "dlg-dev-dados" in form
        assert "Editar formulário: visão principal" in form and "?voltar=" in form and "Permissões de acesso" in form and "Regras de registro" in form
        assert rid in form and "core_produto" in form                  # id e tabela nos metadados


def _ficha_usuario(html: str) -> dict:
    empresa = re.search(r'name="company_id" value="([0-9a-f-]{36})"', html).group(1)
    empresas = re.findall(r'name="company_ids" value="([0-9a-f-]{36})"[^>]*checked', html)
    parceiro = re.search(r'name="parceiro_id" value="([0-9a-f-]{36})"', html).group(1)
    return {"company_id": empresa, "company_ids": empresas or [empresa], "parceiro_id": parceiro}


def test_so_desenvolvedor_ve_a_baratinha_e_o_tecnico():
    with _client() as c:
        _login(c, "ana")
        assert "o-debug-btn" not in c.get("/produtos?debug=1").text
        assert "o-debug-btn" not in c.get("/produtos").text
        cfg = c.get("/configuracoes").text
        assert ">Técnico" not in cfg and "Modo desenvolvedor" not in cfg
        assert c.get("/configuracoes/tecnico/modelos", follow_redirects=False).status_code == 303
        assert c.get("/studio/terminal", follow_redirects=False).status_code == 303
        # o Administrador marca a Ana como desenvolvedora; o modo dela nasce desligado
        _login(c, "admin")
        rid = re.findall(r'href="/configuracoes/usuarios/([0-9a-f-]{36})">Ana', c.get("/configuracoes/usuarios").text)[0]
        ficha = _ficha_usuario(c.get(f"/configuracoes/usuarios/{rid}").text)
        try:
            r = c.post(f"/configuracoes/usuarios/{rid}", data={
                "nome": "Ana (gerente do Empório)", "login": "ana", "is_developer": "1", "ativo": "1", **ficha})
            assert "salvo." in r.text and "Não foi salvo" not in r.text
            _login(c, "ana")
            assert ">Técnico" in c.get("/configuracoes").text
            assert "o-debug-btn" not in c.get("/produtos").text
            c.post("/configuracoes/desenvolvedor", data={"developer_mode": "1"})
            assert "o-debug-btn" in c.get("/produtos").text
            c.post("/logout")
            _login(c, "ana")
            assert "o-debug-btn" in c.get("/clientes").text
        finally:
            _login(c, "admin")
            ficha = _ficha_usuario(c.get(f"/configuracoes/usuarios/{rid}").text)
            c.post(f"/configuracoes/usuarios/{rid}", data={
                "nome": "Ana (gerente do Empório)", "login": "ana", "ativo": "1", **ficha})


def test_terminal_mostra_campos_e_executa():
    with _client() as c:
        _login(c, "admin")
        pagina = c.get("/studio/terminal?model=core.produto").text
        assert 'data-py-editor' in pagina and 'data-py-model="core.produto"' in pagina and "Formatar" in pagina
        campos = c.get("/api/dev/campos?model=core.produto").json()
        nomes = [f["name"] for f in campos["fields"]]
        assert "nome" in nomes and "sku" in nomes
        assert any(n.startswith("i") for n in nomes)
        r = c.post("/studio/terminal", data={"model": "core.produto", "codigo": "for record in self:\n    log(record.nome)\n"})
        assert r.status_code == 200 and "Não rodou" not in r.text and "Café" in r.text
        ruim = c.post("/studio/terminal", data={"model": "core.produto", "codigo": "import os\n"})
        assert "import não é permitido" in ruim.text


def test_baratinha_leva_a_visao_em_uso_e_volta_para_a_tela_de_origem():
    from urllib.parse import quote

    with _client() as c:
        _login(c, "admin")
        rid = re.findall(r"/clientes/([0-9a-f-]{36})", c.get("/clientes?debug=1").text)[0]
        tela = c.get(f"/clientes/{rid}").text
        # a tela de pessoa física é a visão principal do núcleo + a extensão do módulo de clientes: as duas aparecem
        assert "mooduo_core.parceiro_form" in tela and "mooduo_clientes.pessoa_fisica_form" in tela
        assert "Editar formulário: herdada" in tela
        origem = f"/clientes/{rid}"
        r = c.get(f"/studio/visoes/mooduo_clientes.pessoa_fisica_form?voltar={quote(origem, safe='')}")
        assert r.status_code == 200 and "Tela de origem" in r.text and f'href="{origem}"' in r.text
        # editor de código: numeração, cores e validação ao vivo (xml-editor.js) e botão Formatar
        assert "data-xml-editor" in r.text and "/static/xml-editor.js" in r.text and "data-xml-format" in r.text
        # só caminhos internos: endereço externo é ignorado
        r = c.get("/studio/visoes/mooduo_clientes.pessoa_fisica_form?voltar=//evil.example.com")
        assert "Tela de origem" not in r.text and 'href="//evil.example.com"' not in r.text
        assert c.get("/static/xml-editor.js").status_code == 200
