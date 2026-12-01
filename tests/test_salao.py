"""Salão de beleza (mooduo_salao): ramo, tipos de atendimento, fluxo, perfis e isolamento por empresa."""

import datetime as dt

import pytest

from mooduo.addons.mooduo_core import segmentos as S
from mooduo.addons.mooduo_salao import acesso as AC
from mooduo.addons.mooduo_salao import models as _models  # noqa: F401  (registra o ramo no Serviços)
from mooduo.addons.mooduo_salao import servicos as SA
from mooduo.addons.mooduo_service import servico as SV
from mooduo.addons.mooduo_service.servico import OsErro, termos_do_ramo
from mooduo.orm import Filter


def test_mapa_de_ramos_do_salao():
    assert S.validar_mapa() == []
    assert "mooduo_salao" in S.OPCIONAIS
    assert S.ATIVIDADE["servicos.salao"]["ramo_servicos"] == "salao"
    assert S.modulos_da_atividade("servicos.salao") == ["mooduo_service", "mooduo_salao"]
    # barbearia é outro ramo, com o módulo próprio (e sem o do salão)
    assert S.modulos_da_atividade("servicos.barbearia") == ["mooduo_service", "mooduo_barbearia"]


def test_ramo_salao_aceito_e_textos_de_atendimento():
    assert "salao" in SV.PRESETS_FLUXO
    assert termos_do_ramo("OS 2026/1 fechada", "salao").startswith("Atendimento 2026/1")


def test_garantir_servicos_cria_tipos_com_agenda_e_fluxo(make_env):
    with make_env("A") as env:
        tipos = SA.garantir_servicos(env)
        assert len(tipos) == len(SA.SERVICOS)
        corte = env["svc.tipo"].search(Filter.eq("codigo", "salao_corte_feminino"), limit=1)
        assert corte.usa_agenda and corte.duracao_min == 60 and not corte.exige_ativo
        sits = env["svc.situacao"].search(Filter.eq("tipo_id", corte.id), limit=10)
        assert len(sits) == 4
        concluida = [s for s in sits if s.ao_concluir]
        assert len(concluida) == 1 and concluida[0].codigo == "salao_corte_feminino_concluido"


def test_garantir_servicos_e_idempotente(make_env):
    with make_env("A") as env:
        SA.garantir_servicos(env)
        antes = env["svc.tipo"].search_count(Filter.in_("codigo", [c for c, _n, _d in SA.SERVICOS]))
        SA.garantir_servicos(env)
        depois = env["svc.tipo"].search_count(Filter.in_("codigo", [c for c, _n, _d in SA.SERVICOS]))
        assert antes == depois == len(SA.SERVICOS)


def test_agenda_do_salao_nao_aceita_choque_de_profissional(make_env):
    with make_env("A") as env:
        SA.garantir_servicos(env)
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "salao_escova"), limit=1)
        prof = env["core.parceiro"].create({"nome": "Ana Cabeleireira"})
        ini = dt.datetime(2030, 3, 4, 10, 0)
        env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": prof.id, "inicio": ini,
                                       "fim": ini + dt.timedelta(minutes=45)})
        with pytest.raises(OsErro, match="Choque de horário"):
            env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": prof.id,
                                           "inicio": ini + dt.timedelta(minutes=15),
                                           "fim": ini + dt.timedelta(minutes=60)})


def test_tipos_do_salao_nao_vazam_para_outra_empresa(make_env):
    with make_env("A") as env:
        SA.garantir_servicos(env)
    with make_env("B") as env:
        assert env["svc.tipo"].search_count(Filter.eq("codigo", "salao_escova")) == 0


def test_perfis_do_salao_sao_criados_uma_vez(conn):
    from mooduo.addons.mooduo_settings import acesso_padrao as AP

    with conn.transaction(force_rollback=True):
        AP.garantir(conn, [("servicos", "Serviços")])        # grupos Usuário/Administrador do Serviços (base)
        AC.garantir(conn)                                  # cria (ou já existem, se outro teste criou)
        segunda = AC.garantir(conn)
        assert segunda["perfis"] == []                     # a segunda chamada não recria nada
        nomes = {r[0] for r in conn.execute("SELECT nome FROM acesso_grupo WHERE categoria = 'salao'").fetchall()}
        assert set(AC.PAPEIS) <= nomes                     # os três perfis (o app também ganha Usuário e Administrador)
        gerente = conn.execute("SELECT id FROM acesso_grupo WHERE categoria='salao' AND nome='Gerente'").fetchone()[0]
        perms = conn.execute("SELECT count(*) FROM acesso_permissao WHERE grupo_id=%s", (gerente,)).fetchone()[0]
        assert perms == len(AC.MODELOS_SERVICOS)


# ----------------------------------------------------------------------------- aplicativo "Salão de beleza" na grade
def test_aplicativo_do_salao_esta_registrado_com_icone_e_menus():
    from mooduo.web import app as A

    app = next(a for a in A.APPS if a["key"] == "salao")
    assert app["module"] == "mooduo_salao" and app["name"] == "Salão de beleza"
    assert app["href"] == "/servicos/agenda?app=salao"            # abre dentro do aplicativo do salão, não do Serviços
    rotulos = [m[0] for m in app["menus"]]
    assert {"Agenda", "Atendimentos", "Clientes", "Relatórios"} <= set(rotulos)
    prontos = {a["key"]: a["ready"] for a in A.apps_for({"mooduo_salao", "mooduo_service"})}
    assert prontos["salao"] is True
    assert {a["key"]: a["ready"] for a in A.apps_for({"mooduo_service"})}["salao"] is False   # sem instalar, não abre
    # os menus que apontam para o Serviços levam ?app=salao e o contexto do salão se mantém
    com_app = A._menus_no_app(app)
    assert ("Agenda", "/servicos/agenda?app=salao") in com_app
    ui = (__import__("pathlib").Path(A.__file__).parent / "templates" / "_ui.html").read_text(encoding="utf-8")
    assert "'salao': (" in ui                                     # ícone próprio (não cai no genérico de Apps)


@pytest.fixture(scope="module")
def web():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


def test_tela_inicial_mostra_o_salao_para_empresa_de_salao(web, conn, companies):
    from mooduo.seed import ADMIN_PASSWORD

    c = companies["C"]
    try:
        with conn.transaction():
            S.ajustar(conn, c, {"mooduo_service", "mooduo_salao"})
        S.limpar_cache()
        assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        home = web.get("/").text
        assert 'href="/servicos/agenda?app=salao"' in home and "Salão de beleza" in home
        # empresa sem o módulo ligado não vê o aplicativo
        with conn.transaction():
            S.ajustar(conn, c, {"mooduo_service"})
        S.limpar_cache()
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        assert 'href="/servicos/agenda?app=salao"' not in web.get("/").text
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (c,))
        S.limpar_cache()
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})
