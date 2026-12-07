"""SM-55, etapa 2: o aplicativo Refrigeração separado do Serviços (como salão, barbearia e oficina).

Confere o registro do app (tile, ícone, rotas, ramo), o menu fixo (Painel, Ordens de serviço, Agenda e o Cadastros só do
gerente e do administrador, sem Relatórios), os perfis, e a tela inicial de uma empresa do ramo refrigeração: o tile
Refrigeração aparece e o Serviços some; o /servicos continua dentro do app; sem o módulo, /refrigeracao responde 404.
"""

from __future__ import annotations

import pathlib
import uuid

import pytest

from mooduo.addons.mooduo_core import segmentos as S
from mooduo.addons.mooduo_refrigeracao import acesso as AC
from mooduo.addons.mooduo_settings import acesso_padrao as AP

MENU_ESPERADO = ["Painel", "Ordens de serviço", "Agenda", "Cadastros"]


def _app():
    from mooduo.web import app as A

    return next(a for a in A.APPS if a["key"] == "refrigeracao")


# --------------------------------------------------------------------------- registro do aplicativo
def test_app_refrigeracao_registrado_antes_de_servicos_com_menu_fixo():
    from mooduo.web import app as A

    chaves = [a["key"] for a in A.APPS]
    assert chaves.index("oficina") < chaves.index("refrigeracao") < chaves.index("servicos")
    app = _app()
    assert app["name"] == "Refrigeração" and app["href"] == "/refrigeracao" and app["module"] == "mooduo_refrigeracao"
    assert [m[0] for m in app["menus"]] == MENU_ESPERADO
    assert "Relatórios" not in [m[0] for m in app["menus"]]
    menus = dict(app["menus"])
    assert menus["Painel"] == "/refrigeracao" and menus["Ordens de serviço"] == "/servicos"
    assert menus["Agenda"] == "/servicos/agenda"
    cad = dict(menus["Cadastros"])
    assert {"Tipos de atendimento", "Situações", "Checklist", "Recursos da agenda", "Equipamentos dos clientes"} <= set(cad)
    assert cad["Equipamentos dos clientes"] == "/servicos/ativos" and cad["Checklist"] == "/servicos/checklist"
    assert not app.get("custom")                                    # ícone próprio (APP_SVG), não o pictograma de linha
    assert ("Agenda", "/servicos/agenda?app=refrigeracao") in A._menus_no_app(app)
    assert {a["key"]: a["ready"] for a in A.apps_for({"mooduo_refrigeracao", "mooduo_service"})}["refrigeracao"] is True
    assert {a["key"]: a["ready"] for a in A.apps_for({"mooduo_service"})}["refrigeracao"] is False


def test_rotas_ramo_painel_e_icone_do_app():
    from mooduo.web import app as A
    from mooduo.web import guarda_modulos as G
    from mooduo.web import painel_ramo as PR

    assert A.ROTAS_SOB_DEMANDA["mooduo_refrigeracao"] == ["refrigeracao_web"]
    assert A.RAMOS_DOS_MODULOS["mooduo_refrigeracao"] == ("varejo.refrigeracao", "refrigeracao")
    assert S.ATIVIDADE["varejo.refrigeracao"]["ramo_servicos"] == "refrigeracao"
    assert PR.RAMOS["refrigeracao"] == {"nome": "Refrigeração", "profissional": "Técnico", "profissionais": "técnicos"}
    assert G.modulo_do_caminho("/refrigeracao", A.APPS) == "mooduo_refrigeracao"
    assert G.modulo_do_caminho("/servicos/agenda", A.APPS) == "mooduo_service"      # OS e agenda continuam do Serviços
    assert A.current_app("/servicos/123")["key"] == "servicos"
    ui = (pathlib.Path(A.__file__).parent / "templates" / "_ui.html").read_text(encoding="utf-8")
    assert "'refrigeracao': 'refrigeracao'" in ui                    # ícones v2: desenho do pacote (07/12)
    assert (pathlib.Path(A.__file__).parent / "templates" / "icones" / "apps" / "refrigeracao.svg").is_file()


# --------------------------------------------------------------------------- Cadastros só do gerente/admin
def test_cadastros_so_para_gerente_e_admin():
    app = _app()
    assert [m[0] for m in AC.menus_do_papel(app["menus"], True)] == MENU_ESPERADO
    assert [m[0] for m in AC.menus_do_papel(app["menus"], False)] == ["Painel", "Ordens de serviço", "Agenda"]


def _usuario(conn, cid, login):
    uid = uuid.uuid4()
    conn.execute("INSERT INTO core_user (id, login, nome, password_hash, company_id) VALUES (%s,%s,%s,%s,%s)",
                 (uid, login, login, "x", cid))
    conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s,%s)", (uid, cid))
    return uid


def test_quem_e_gerente_da_refrigeracao(conn, companies):
    a = companies["A"]
    with conn.transaction(force_rollback=True):
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(a) + "}",))
        AP.garantir(conn, [("servicos", "Serviços")])
        AC.garantir(conn)
        comum = _usuario(conn, a, "refrig_comum")
        assert AC.e_gerente(conn, comum, a, True) is True                           # administrador do sistema
        assert AC.e_gerente(conn, comum, a, False) is False                         # sem papel e sem grupo de gerente
        grupo = conn.execute("SELECT id FROM acesso_grupo WHERE categoria = 'refrigeracao' AND nome = 'Gerente'").fetchone()
        conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (grupo[0], comum))
        assert AC.e_gerente(conn, comum, a, False) is True                          # grupo Gerente da refrigeração
        outro = _usuario(conn, a, "refrig_gerente_svc")
        conn.execute("INSERT INTO svc_papel (id, company_id, user_id, papel, ativo) VALUES (%s,%s,%s,'gerente',true)",
                     (uuid.uuid4(), a, outro))
        assert AC.e_gerente(conn, outro, a, False) is True                          # papel gerente do Serviços


def test_perfis_da_refrigeracao_criados_uma_vez(conn):
    with conn.transaction(force_rollback=True):
        AP.garantir(conn, [("servicos", "Serviços")])
        AC.garantir(conn)
        segunda = AC.garantir(conn)
        assert segunda["perfis"] == []
        nomes = {r[0] for r in conn.execute("SELECT nome FROM acesso_grupo WHERE categoria = 'refrigeracao'")}
        assert {"Balcão", "Técnico", "Gerente"} <= nomes
        gerente = conn.execute("SELECT id FROM acesso_grupo WHERE categoria='refrigeracao' AND nome='Gerente'").fetchone()[0]
        perms = conn.execute("SELECT count(*) FROM acesso_permissao WHERE grupo_id=%s", (gerente,)).fetchone()[0]
        assert perms == len(AC.MODELOS_SERVICOS)


# --------------------------------------------------------------------------- tela inicial e menu na web
@pytest.fixture()
def web_refrig(conn, companies, monkeypatch):
    from fastapi.testclient import TestClient

    import mooduo.web.app as W
    from mooduo.seed import ADMIN_PASSWORD

    original = W.company_setting
    ramo = {"valor": "refrigeracao"}
    monkeypatch.setattr(W, "company_setting",
                        lambda ctx, key: ramo["valor"] if key == "servicos.tipo_padrao" else original(ctx, key))
    a = companies["A"]
    with TestClient(W.app) as cli:
        try:
            with conn.transaction():
                S.ajustar(conn, a, {"mooduo_service", "mooduo_refrigeracao"})
            S.limpar_cache()
            yield cli, a, ramo, ADMIN_PASSWORD
        finally:
            with conn.transaction():
                conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (a,))
            S.limpar_cache()


def test_tela_inicial_da_refrigeracao_tem_o_tile_e_esconde_servicos(web_refrig):
    web, a, _ramo, senha = web_refrig
    assert web.post("/login", data={"login": "admin", "senha": senha}).status_code == 200
    web.post("/empresa", data={"company_id": str(a), "modo": ""})
    home = web.get("/").text
    assert 'href="/refrigeracao"' in home and "Refrigeração" in home
    assert 'href="/servicos"' not in home
    svg = pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates" / "icones" / "apps" / "refrigeracao.svg"
    assert svg.read_text(encoding="utf-8").strip() in home                        # ícone próprio do app (v2)
    painel = web.get("/refrigeracao")
    assert painel.status_code == 200
    for item in ("/servicos?app=refrigeracao", "/servicos/agenda?app=refrigeracao", "/servicos/tipos?app=refrigeracao"):
        assert item in painel.text                                                # Cadastros aparece para o admin
    assert "/servicos/relatorios" not in painel.text                              # sem Relatórios
    lista = web.get("/servicos").text                                             # /servicos sem ?app= fica no app
    assert 'href="/refrigeracao' in lista and "/servicos/tipos?app=refrigeracao" in lista


def test_menu_sem_cadastros_para_quem_nao_e_gerente(web_refrig):
    web, a, _ramo, _senha = web_refrig
    assert web.post("/login", data={"login": "ana", "senha": "mooduo"}).status_code == 200
    web.post("/empresa", data={"company_id": str(a), "modo": ""})
    painel = web.get("/refrigeracao")
    assert painel.status_code == 200
    assert "/servicos?app=refrigeracao" in painel.text and "/servicos/agenda?app=refrigeracao" in painel.text
    assert "/servicos/tipos?app=refrigeracao" not in painel.text and "Cadastros" not in painel.text


def test_sem_o_modulo_nao_ha_tile_nem_painel(web_refrig, conn):
    web, a, ramo, senha = web_refrig
    with conn.transaction():
        S.ajustar(conn, a, {"mooduo_service"})
    S.limpar_cache()
    web.post("/login", data={"login": "admin", "senha": senha})
    web.post("/empresa", data={"company_id": str(a), "modo": ""})
    assert 'href="/refrigeracao"' not in web.get("/").text
    assert web.get("/refrigeracao").status_code == 404
