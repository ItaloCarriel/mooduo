"""Studio › Modelos: opções da ficha (thread de mensagens, atividades, e-mail, lista de bloqueio) e o chatter nos
formulários do modelo. Sem a opção, nada aparece; atividades só com a opção; quem não lê o registro não vê a conversa;
a O.S. (modelo do sistema) continua igual."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_studio import models as S
from mooduo.addons.mooduo_studio.models import StudioError
from mooduo.orm import AccessError, registry
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import conversa_web as CW
from tests.msg_helpers import como, os_, usuario, voltar
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401 — fixtures


@pytest.fixture(autouse=True)
def _reload_registry(conn):
    """Cada teste desfaz a transação: o registro do processo volta a refletir o banco."""
    S.load(conn)
    yield
    conn.rollback()
    S.load(conn)


def _modulo(env, nome: str) -> str:
    return S.create_module(env, name=nome, display_name="Chatter teste", depends=["mooduo_core"])


def _modelo(env, rotulo: str = "Veículo chat") -> str:
    return S.create_model(env, module=_modulo(env, "mooduo_x_chat" + uuid.uuid4().hex[:6]), label=rotulo)


def _msg_ativo(conn, modelo: str):
    linha = conn.execute("SELECT ativo FROM msg_modelo WHERE modelo = %s", (modelo,)).fetchone()
    return linha[0] if linha else None


# --------------------------------------------------------------------------- gravar e persistir
def test_opcao_grava_persiste_e_liga_o_chatter(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        assert S.model_options(env.conn, m)["chatter"] is False
        S.set_model_options(env, m, chatter=True, atividades=True, email=True, lista_bloqueio_email=True)
        op = S.model_options(env.conn, m)
        assert (op["chatter"], op["atividades"], op["email"], op["lista_bloqueio_email"]) == (True, True, True, True)
        S.load(env.conn)                                             # como um processo novo lendo o banco
        assert registry.get(m)._mensagens is True
        assert _msg_ativo(env.conn, m) is True
        S.set_model_options(env, m, chatter=False)                   # desligar: a ficha some e o fio fica bloqueado
        op = S.model_options(env.conn, m)
        assert op["chatter"] is False and op["atividades"] is False and op["email"] is False
        S.load(env.conn)
        assert registry.get(m)._mensagens is False
        assert _msg_ativo(env.conn, m) is False
        acoes = [r[0] for r in env.conn.execute("SELECT action FROM studio_audit WHERE target = %s", (m,))]
        assert acoes.count("opções alteradas") == 2


def test_regras_das_opcoes(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        with pytest.raises(StudioError, match="Atividades ficam no chatter"):
            S.set_model_options(env, m, atividades=True)
        with pytest.raises(StudioError, match="lista de bloqueio é do e-mail"):
            S.set_model_options(env, m, lista_bloqueio_email=True)
        # modelo do sistema não recebe estas opções
        with pytest.raises(StudioError, match="Só os modelos criados no Studio"):
            S.set_model_options(env, "svc.ordem", chatter=True)
        # quem não é desenvolvedor não mexe nisso
        uid = usuario(env, "comum.chatter", env.company_id)
        with pytest.raises(AccessError):
            S.set_model_options(como(env, uid), m, chatter=True)
        voltar(env)
        assert S.model_options(env.conn, m)["chatter"] is False


def test_sistema_os_continua_igual(make_env):
    with make_env("A") as env:
        antes = registry.get("svc.ordem")._mensagens
        m = _modelo(env)
        S.set_model_options(env, m, chatter=True, atividades=True)
        S.load(env.conn)
        assert registry.get("svc.ordem")._mensagens is antes is True
        assert _msg_ativo(env.conn, "svc.ordem") is True
        assert CW.aba_do_formulario(env, "svc.ordem", os_(env).id)["conversa_ativa"] is True


# --------------------------------------------------------------------------- o formulário e a conversa
def test_sem_a_opcao_nao_ha_conversa_com_a_opcao_ha(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        rid = env[m].create({"x_name": "Carro 1"}).id
        assert CW.aba_do_formulario(env, m, rid) is None
        S.set_model_options(env, m, chatter=True)
        dados = CW.aba_do_formulario(env, m, rid)
        assert dados and dados["conversa_ativa"] is True and dados["conv_base"] == f"/x/{m}/{rid}"
        assert dados["url_tela"] is None                              # sem tela cheia para o registro do Studio


def test_atividades_so_com_a_opcao(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        rid = env[m].create({"x_name": "Carro 2"}).id
        S.set_model_options(env, m, chatter=True)
        dados = CW.dados_conversa(env, rid, embutido=True, modelo=m)
        assert dados["pode_atividade"] is False and dados["atividades"] == [] and dados["tipos"] == []
        S.set_model_options(env, m, chatter=True, atividades=True)
        dados = CW.dados_conversa(env, rid, embutido=True, modelo=m)
        assert dados["pode_atividade"] is True


def test_email_so_com_a_opcao_e_com_o_modulo(make_env, monkeypatch):
    with make_env("A") as env:
        m = _modelo(env)
        rid = env[m].create({"x_name": "Carro 3"}).id
        S.set_model_options(env, m, chatter=True)
        assert CW.dados_conversa(env, rid, embutido=True, modelo=m)["pode_email"] is False
        S.set_model_options(env, m, chatter=True, email=True)
        assert CW.dados_conversa(env, rid, embutido=True, modelo=m)["pode_email"] is True   # módulo E-mail instalado
        # módulo E-mail não instalado: a opção continua gravada, só o envio some
        monkeypatch.setattr(CW, "_modulo_instalado", lambda _env, _nome: False)
        assert S.model_options(env.conn, m)["email"] is True
        assert CW.dados_conversa(env, rid, embutido=True, modelo=m)["pode_email"] is False


def test_quem_nao_le_o_registro_nao_ve_a_conversa(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        rid = env[m].create({"x_name": "Carro 4"}).id
        S.set_model_options(env, m, chatter=True)
        with make_env("B", allowed="B") as outra:                      # outra empresa: o registro não é dela
            assert CW.aba_do_formulario(outra, m, rid) is None
            with pytest.raises(AccessError):
                CW.dados_conversa(outra, rid, modelo=m)


# --------------------------------------------------------------------------- pela tela (HTTP, dados confirmados)
def _admin_env(conn):
    uid, cid = conn.execute("SELECT id, company_id FROM core_user WHERE login = 'admin'").fetchone()
    return uid, cid


def _apagar_modelo_confirmado(conn, uid, cid, modelo: str, modulo: str) -> None:
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        if modulo in S.installed_set(env.conn):
            S.uninstall_module(env, modulo)
        env.conn.execute("DELETE FROM msg_modelo WHERE modelo = %s", (modelo,))
        env.conn.execute("DELETE FROM studio_model_order WHERE model = %s", (modelo,))
        env.conn.execute("DELETE FROM studio_field WHERE model = %s", (modelo,))
        env.conn.execute("DELETE FROM studio_model WHERE model = %s", (modelo,))
        env.conn.execute("DELETE FROM studio_migration WHERE module = %s", (modulo,))
        env.conn.execute("DELETE FROM mooduo_module_state WHERE name = %s", (modulo,))
        env.conn.execute("DELETE FROM studio_module WHERE name = %s", (modulo,))
        S._bump(env.conn)
    S.load(conn)


@pytest.fixture()
def modelo_confirmado(conn):
    """Modelo do Studio e um registro gravados de verdade (o TestClient lê de outra conexão) e apagados ao final."""
    uid, cid = _admin_env(conn)
    modulo = "mooduo_x_chat" + uuid.uuid4().hex[:6]
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        S.create_module(env, name=modulo, display_name="Chatter tela", depends=["mooduo_core"])
        m = S.create_model(env, module=modulo, label="Ficha chat " + uuid.uuid4().hex[:4])
    try:
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
            rid = env[m].create({"x_name": "Registro da tela"}).id
        yield {"model": m, "rid": rid, "uid": uid, "cid": cid, "modulo": modulo}
    finally:
        _apagar_modelo_confirmado(conn, uid, cid, m, modulo)


@pytest.fixture()
def web_admin():
    from mooduo.web.app import app

    with TestClient(app) as c:
        r = c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False)
        assert r.status_code == 303, "login do admin falhou"
        yield c


def test_tela_do_registro_mostra_o_chatter_so_com_a_opcao(web_admin, modelo_confirmado):
    m, rid = modelo_confirmado["model"], modelo_confirmado["rid"]
    pagina = web_admin.get(f"/x/{m}/{rid}").text
    assert "Conversa e atividades" not in pagina
    r = web_admin.post(f"/studio/modelos/{m}/opcoes", data={"chatter": "1"}, follow_redirects=False)
    assert r.status_code == 303 and "Opções do modelo salvas" in web_admin.get(f"/studio/modelos/{m}").text
    pagina = web_admin.get(f"/x/{m}/{rid}").text
    assert "Conversa e atividades" in pagina and 'data-chatter-abas' in pagina
    assert 'data-cv-composer="mensagem"' in pagina and f'action="/x/{m}/{rid}/conversa/mensagem"' in pagina
    assert "data-cv-atividade aria-haspopup" not in pagina            # atividades continuam desligadas
    web_admin.post(f"/studio/modelos/{m}/opcoes", data={"chatter": "1", "atividades": "1"}, follow_redirects=False)
    assert "data-cv-atividade aria-haspopup" in web_admin.get(f"/x/{m}/{rid}").text
    # desligar o chatter tira a conversa da ficha (o fio continua guardado)
    web_admin.post(f"/studio/modelos/{m}/opcoes", data={}, follow_redirects=False)
    assert "Conversa e atividades" not in web_admin.get(f"/x/{m}/{rid}").text


def test_tela_do_modelo_do_sistema_nao_ganha_as_opcoes(web_admin):
    pagina = web_admin.get("/studio/modelos/svc.ordem").text
    assert 'action="/studio/modelos/svc.ordem/opcoes"' not in pagina


def test_quem_nao_tem_acesso_ao_registro_nao_ve_a_conversa(web_admin, web_qa, modelo_confirmado):  # noqa: F811
    m, rid = modelo_confirmado["model"], modelo_confirmado["rid"]
    web_admin.post(f"/studio/modelos/{m}/opcoes", data={"chatter": "1", "atividades": "1"}, follow_redirects=False)
    assert "Conversa e atividades" in web_admin.get(f"/x/{m}/{rid}").text   # o admin da matriz vê
    r = web_qa.get(f"/x/{m}/{rid}")                                          # a outra empresa não
    assert "Conversa e atividades" not in r.text and "data-cv-composer" not in r.text
