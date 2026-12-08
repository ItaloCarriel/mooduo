"""Endereço público do sistema (MOODUO_URL_PUBLICA / Configurações › Geral): os links para a cliente não saem com localhost."""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_service import envio as EV
from mooduo.addons.mooduo_service import lembrete as LB
from mooduo.addons.mooduo_service import mensagens as MS
from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_settings.models import endereco_publico, set_values
from tests.qa_helpers import _admin, env_commit
from tests.qa_helpers import empresa_isolada  # noqa: F401  (fixture)

LOCAL = "http://localhost:8180/"
CHAVES_URL = ("geral.url_publica", "servicos.url_publica", "restaurante.url_publica", "email.url_publica")


@pytest.fixture
def env_limpo(make_env):
    """Empresa A sem nenhum endereço público gravado (outros testes do banco compartilhado deixam valores); desfeito no fim."""
    with make_env("A") as env:
        env.conn.execute("DELETE FROM settings_value WHERE key = ANY(%s)", (list(CHAVES_URL),))
        yield env


@pytest.fixture(autouse=True)
def _sem_url_do_ambiente(monkeypatch):
    monkeypatch.delenv("MOODUO_URL_PUBLICA", raising=False)


def test_sem_configuracao_cai_no_endereco_da_tela_como_antes(env_limpo):
    env = env_limpo
    assert endereco_publico(env, "servicos.url_publica", base=LOCAL) == ("http://localhost:8180", False)
    assert EV.base_publica(env, LOCAL) == "http://localhost:8180"
    assert endereco_publico(env) == ("", False)


def test_variavel_de_ambiente_vale_antes_do_endereco_da_tela(env_limpo, monkeypatch):
    monkeypatch.setenv("MOODUO_URL_PUBLICA", "https://erp.loja.com.br/")
    env = env_limpo
    assert endereco_publico(env, "servicos.url_publica", base=LOCAL) == ("https://erp.loja.com.br", True)
    assert EV.base_publica(env, LOCAL) == "https://erp.loja.com.br"
    monkeypatch.setenv("MOODUO_URL_PUBLICA", "erp.loja.com.br")            # sem esquema: entra https://
    assert endereco_publico(env, base=LOCAL) == ("https://erp.loja.com.br", True)


def test_configuracao_geral_vence_o_ambiente_e_a_do_modulo_vence_a_geral(env_limpo, monkeypatch):
    monkeypatch.setenv("MOODUO_URL_PUBLICA", "https://ambiente.exemplo")
    env = env_limpo
    set_values(env, {"geral.url_publica": "https://geral.exemplo/"})
    assert endereco_publico(env, "servicos.url_publica", base=LOCAL) == ("https://geral.exemplo", True)
    set_values(env, {"servicos.url_publica": "https://servicos.exemplo"})
    assert EV.base_publica(env, LOCAL) == "https://servicos.exemplo"
    assert endereco_publico(env, "restaurante.url_publica", base=LOCAL)[0] == "https://geral.exemplo"


def test_configuracao_geral_confere_o_formato():
    d = S.definition("geral.url_publica")
    assert d.parse(" https://erp.loja.com.br ") == "https://erp.loja.com.br"
    with pytest.raises(ValueError, match="https://"):
        d.parse("erp.loja.com.br")
    assert d.parse("") is None


def test_link_da_cliente_usa_o_endereco_publico_e_nao_o_da_tela(env_limpo, monkeypatch):
    from mooduo.addons.mooduo_petshop import documentos as DC

    env = env_limpo
    n = env["svc.notificacao"].create({"canal": "whatsapp", "destino": "92999991234", "texto": "Confirme: {link}",
                                       "link": "/aprovar/horario/c/t", "estado": "pendente"})
    # como a tela monta o texto: base vinda do pedido, trocada pelo endereço público quando há um
    assert MS.texto_final(n, EV.base_publica(env, LOCAL)) == "Confirme: http://localhost:8180/aprovar/horario/c/t"
    monkeypatch.setenv("MOODUO_URL_PUBLICA", "https://erp.loja.com.br")
    base = EV.base_publica(env, LOCAL)
    assert MS.texto_final(n, base) == "Confirme: https://erp.loja.com.br/aprovar/horario/c/t"
    assert "https%3A//erp.loja.com.br/aprovar/horario/c/t" in MS.url_de_envio(n, base)
    assert "localhost" not in MS.url_de_envio(n, base)
    assert DC.endereco_publico(env, LOCAL) == ("https://erp.loja.com.br", True)


@pytest.fixture
def web(empresa_isolada):
    """Tela aberta em localhost:8180 pelo usuário da empresa isolada, administrador como o ``admin`` de antes (sem
    depender dos grupos de acesso que outros testes já criaram no banco)."""
    from mooduo.web.app import app

    with _admin() as adm:
        adm.execute("UPDATE core_user SET is_admin = true WHERE id = %s", (empresa_isolada.user_id,))
    with TestClient(app, base_url="http://localhost:8180") as c:
        r = c.post("/login", data={"login": empresa_isolada.login, "senha": empresa_isolada.senha}, follow_redirects=False)
        assert r.status_code == 303
        c.empresa = empresa_isolada
        yield c


def test_tela_de_mensagens_do_horario_mostra_o_link_publico(web):
    """Grava de verdade (a tela lê em outra conexão), então roda numa empresa isolada, apagada no fim: os tipos do
    salão confirmados na empresa A faziam o Serviços achar que ela já tinha tipos e não criar os presets."""
    from mooduo.addons.mooduo_salao import acesso as AC
    from mooduo.addons.mooduo_salao import servicos as SA
    from mooduo.addons.mooduo_settings import acesso_padrao as AP
    from tests.test_salao_lembrete import _horario

    cid = web.empresa.id
    with env_commit(cid) as env:
        set_values(env, {"servicos.tipo_padrao": "salao"})
        AP.garantir(env.conn, [("servicos", "Serviços")])
        AC.garantir(env.conn)
        SA.garantir_servicos(env)
        ag = _horario(env, quando=dt.datetime(2031, 8, 12, 10, 0))
        LB.preparar_mensagem(env, ag, "confirmacao")
        aid = ag.id
    r = web.get(f"/servicos/agendamentos/{aid}/mensagens", follow_redirects=False)
    assert r.status_code == 200                                             # a tela abriu (não voltou para a agenda)
    antes = r.text
    assert "localhost:8180/aprovar/horario/" in antes or "localhost%3A8180/aprovar/horario/" in antes   # o da tela, como antes
    with env_commit(cid) as env:
        set_values(env, {"geral.url_publica": "https://erp.loja.com.br"})
    r = web.get(f"/servicos/agendamentos/{aid}/mensagens", follow_redirects=False)
    assert r.status_code == 200
    depois = r.text
    assert "https://erp.loja.com.br/aprovar/horario/" in depois or "https%3A//erp.loja.com.br/aprovar/horario/" in depois
    assert "localhost:8180/aprovar" not in depois and "localhost%3A8180/aprovar" not in depois
