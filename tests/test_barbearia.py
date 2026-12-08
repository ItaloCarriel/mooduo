"""Barbearia (mooduo_barbearia): ramo, tipos de atendimento, fluxo, perfis, aplicativo na grade e isolamento por empresa."""

import datetime as dt

import pytest

from mooduo.addons.mooduo_barbearia import acesso as AC
from mooduo.addons.mooduo_barbearia import models as _models  # noqa: F401  (registra o ramo no Serviços)
from mooduo.addons.mooduo_barbearia import servicos as SB
from mooduo.addons.mooduo_core import segmentos as S
from mooduo.addons.mooduo_salao import models as _models_salao  # noqa: F401
from mooduo.addons.mooduo_salao import servicos as SA
from mooduo.addons.mooduo_service import servico as SV
from mooduo.addons.mooduo_service.servico import OsErro, termos_do_ramo
from mooduo.orm import Filter


def test_mapa_de_ramos_da_barbearia():
    assert S.validar_mapa() == []
    assert "mooduo_barbearia" in S.OPCIONAIS
    assert S.ATIVIDADE["servicos.barbearia"]["ramo_servicos"] == "barbearia"
    assert S.modulos_da_atividade("servicos.barbearia") == ["mooduo_service", "mooduo_barbearia"]
    # o salão continua com o módulo dele, sem o da barbearia (módulos separados)
    assert S.modulos_da_atividade("servicos.salao") == ["mooduo_service", "mooduo_salao"]


def test_ramos_dos_modulos_batem_com_o_mapa():
    from mooduo.web.app import RAMOS_DOS_MODULOS

    assert set(RAMOS_DOS_MODULOS) == {"mooduo_salao", "mooduo_barbearia", "mooduo_oficina",
                                      "mooduo_refrigeracao"}
    for modulo, (atividade, ramo) in RAMOS_DOS_MODULOS.items():
        assert S.ATIVIDADE[atividade]["ramo_servicos"] == ramo
        assert modulo in S.ATIVIDADE[atividade]["modulos"]


def test_ramo_barbearia_aceito_e_textos_de_atendimento():
    assert "barbearia" in SV.PRESETS_FLUXO
    assert termos_do_ramo("OS 2026/1 fechada", "barbearia").startswith("Atendimento 2026/1")


def test_garantir_servicos_cria_tipos_com_agenda_e_fluxo(make_env):
    with make_env("A") as env:
        tipos = SB.garantir_servicos(env)
        assert len(tipos) == len(SB.SERVICOS)
        barba = env["svc.tipo"].search(Filter.eq("codigo", "barbearia_barba"), limit=1)
        assert barba.usa_agenda and barba.duracao_min == 30 and not barba.exige_ativo
        sits = env["svc.situacao"].search(Filter.eq("tipo_id", barba.id), limit=10)
        assert len(sits) == 4
        concluida = [s for s in sits if s.ao_concluir]
        assert len(concluida) == 1 and concluida[0].codigo == "barbearia_barba_concluido"


def test_garantir_servicos_e_idempotente(make_env):
    codigos = [c for c, _n, _d in SB.SERVICOS]
    with make_env("A") as env:
        SB.garantir_servicos(env)
        antes = env["svc.tipo"].search_count(Filter.in_("codigo", codigos))
        SB.garantir_servicos(env)
        assert antes == env["svc.tipo"].search_count(Filter.in_("codigo", codigos)) == len(SB.SERVICOS)


def test_salao_e_barbearia_convivem_sem_colidir_codigos(make_env):
    with make_env("A") as env:
        SA.garantir_servicos(env)
        SB.garantir_servicos(env)
        assert env["svc.tipo"].search_count(Filter.in_("codigo", [c for c, _n, _d in SA.SERVICOS])) == len(SA.SERVICOS)
        assert env["svc.tipo"].search_count(Filter.in_("codigo", [c for c, _n, _d in SB.SERVICOS])) == len(SB.SERVICOS)
    assert not ({c for c, _n, _d in SA.SERVICOS} & {c for c, _n, _d in SB.SERVICOS})


def test_agenda_da_barbearia_nao_aceita_choque_de_barbeiro(make_env):
    with make_env("A") as env:
        SB.garantir_servicos(env)
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "barbearia_corte"), limit=1)
        barbeiro = env["core.parceiro"].create({"nome": "Rafael Barbeiro"})
        ini = dt.datetime(2030, 3, 4, 10, 0)
        env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": barbeiro.id, "inicio": ini,
                                       "fim": ini + dt.timedelta(minutes=30)})
        with pytest.raises(OsErro, match="Choque de horário"):
            env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": barbeiro.id,
                                           "inicio": ini + dt.timedelta(minutes=10),
                                           "fim": ini + dt.timedelta(minutes=40)})


def test_tipos_da_barbearia_nao_vazam_para_outra_empresa(make_env):
    with make_env("A") as env:
        SB.garantir_servicos(env)
    with make_env("B") as env:
        assert env["svc.tipo"].search_count(Filter.eq("codigo", "barbearia_barba")) == 0


def test_perfis_da_barbearia_sao_criados_uma_vez(conn):
    from mooduo.addons.mooduo_settings import acesso_padrao as AP

    with conn.transaction(force_rollback=True):
        AP.garantir(conn, [("servicos", "Serviços")])
        AC.garantir(conn)
        segunda = AC.garantir(conn)
        assert segunda["perfis"] == []
        nomes = {r[0] for r in conn.execute("SELECT nome FROM acesso_grupo WHERE categoria = 'barbearia'").fetchall()}
        assert set(AC.PAPEIS) <= nomes and {"Recepção", "Barbeiro", "Gerente"} == set(AC.PAPEIS)
        gerente = conn.execute("SELECT id FROM acesso_grupo WHERE categoria='barbearia' AND nome='Gerente'").fetchone()[0]
        perms = conn.execute("SELECT count(*) FROM acesso_permissao WHERE grupo_id=%s", (gerente,)).fetchone()[0]
        assert perms == len(AC.MODELOS_SERVICOS)


# ----------------------------------------------------------------------------- aplicativo "Barbearia" na grade
def test_aplicativo_da_barbearia_esta_registrado_com_icone_e_menus():
    import pathlib

    from mooduo.web import app as A

    app = next(a for a in A.APPS if a["key"] == "barbearia")
    assert app["module"] == "mooduo_barbearia" and app["name"] == "Barbearia"
    assert app["href"] == "/barbearia"
    assert {"Agenda", "Atendimentos", "Clientes"} <= {m[0] for m in app["menus"]}
    assert "Relatórios" not in [m[0] for m in app["menus"]]
    assert {a["key"]: a["ready"] for a in A.apps_for({"mooduo_barbearia", "mooduo_service"})}["barbearia"] is True
    assert {a["key"]: a["ready"] for a in A.apps_for({"mooduo_service"})}["barbearia"] is False
    assert ("Agenda", "/servicos/agenda?app=barbearia") in A._menus_no_app(app)
    ui = (pathlib.Path(A.__file__).parent / "templates" / "_ui.html").read_text(encoding="utf-8")
    assert "'barbearia': 'barbearia'" in ui


@pytest.fixture(scope="module")
def web():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


def test_tela_inicial_mostra_a_barbearia_so_para_empresa_com_o_modulo(web, conn, companies):
    from mooduo.seed import ADMIN_PASSWORD

    c = companies["C"]
    try:
        with conn.transaction():
            S.ajustar(conn, c, {"mooduo_service", "mooduo_barbearia"})
        S.limpar_cache()
        assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        home = web.get("/").text
        assert 'href="/barbearia"' in home and "Barbearia" in home
        assert 'href="/salao"' not in home                                # módulos separados: o salão não aparece
        with conn.transaction():
            S.ajustar(conn, c, {"mooduo_service"})
        S.limpar_cache()
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        assert 'href="/barbearia"' not in web.get("/").text
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (c,))
        S.limpar_cache()
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})
