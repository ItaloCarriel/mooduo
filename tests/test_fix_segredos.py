"""Configurações: token, senha e chave de API são campos secretos (mascarados, nunca voltam no HTML)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_settings.models import LIMPAR, MANTER, get_value, set_values
from mooduo.seed import ADMIN_PASSWORD

CHAVES = ["restaurante.pix_token", "restaurante.pix_webhook", "restaurante.ifood_client_secret",
          "restaurante.dmuch_client_secret", "restaurante.dmuch_senha", "servicos.wa_chave", "servicos.smtp_senha",
          "frete.ciot_chave_gerador", "fiscal.nfce_csc"]


@pytest.mark.parametrize("key", CHAVES)
def test_tokens_e_senhas_sao_campos_secretos(key):
    assert S.definition(key).type == "secret"


def test_parse_do_campo_secreto_mantem_troca_e_limpa():
    d = S.definition("servicos.smtp_senha")
    assert d.parse("") is MANTER and d.parse("   ") is MANTER and d.parse(None) is MANTER      # em branco = manter
    assert d.parse("  nova-senha ") == "nova-senha"                                           # trocar
    assert d.parse(LIMPAR) is None                                                            # limpar
    with pytest.raises(ValueError, match="no máximo 200"):
        d.parse("x" * 201)


def test_gravacao_mantem_troca_e_limpa(make_env):
    chave = "restaurante.pix_token"
    d = S.definition(chave)
    with make_env("A") as env:
        assert set_values(env, {chave: d.parse("tok-1")}) == [chave]
        assert get_value(env, chave) == "tok-1"
        assert set_values(env, {chave: d.parse("")}) == [] and get_value(env, chave) == "tok-1"           # manter
        assert set_values(env, {chave: d.parse("tok-2")}) == [chave] and get_value(env, chave) == "tok-2"  # trocar
        assert set_values(env, {chave: d.parse(LIMPAR)}) == [chave] and get_value(env, chave) is None      # limpar
        assert set_values(env, {chave: d.parse("")}) == []


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        yield c


def _salvar(web, chave, *valores):
    return web.post("/configuracoes", data={"__keys": [chave], chave: list(valores)})


def test_tela_mascara_o_segredo_e_ele_nunca_volta_no_html(web, make_env):
    chave, segredo = "servicos.smtp_senha", "SEGREDO-QUE-NAO-PODE-VAZAR-123"
    try:
        r = _salvar(web, chave, segredo)
        assert "Configurações salvas" in r.text and segredo not in r.text
        page = web.get("/configuracoes").text
        assert segredo not in page
        assert f'name="{chave}"' in page and 'type="password"' in page and "definido" in page and "Limpar o valor salvo" in page
        # manter: campo em branco
        r = _salvar(web, chave, "")
        assert "Nada mudou" in r.text and segredo not in r.text
        with make_env("A", rollback=False) as env:
            assert get_value(env, chave) == segredo
        # trocar
        r = _salvar(web, chave, "OUTRO-SEGREDO-456")
        assert "Configurações salvas" in r.text and "OUTRO-SEGREDO-456" not in r.text and segredo not in r.text
        with make_env("A", rollback=False) as env:
            assert get_value(env, chave) == "OUTRO-SEGREDO-456"
        # limpar: a opção explícita vem depois do campo em branco
        r = _salvar(web, chave, "", LIMPAR)
        assert "Configurações salvas" in r.text
        with make_env("A", rollback=False) as env:
            assert get_value(env, chave) is None
        assert "Limpar o valor salvo" not in web.get("/configuracoes").text.split(f'name="{chave}"')[1][:700]   # sem valor, sem opção de limpar
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM settings_value WHERE key = %s", (chave,))


def test_erro_em_outro_campo_nao_devolve_o_segredo(web, make_env):
    chave, segredo = "restaurante.dmuch_senha", "OUTRO-SEGREDO-789"
    try:
        _salvar(web, chave, segredo)
        r = web.post("/configuracoes", data={"__keys": [chave, "sync.lote"], chave: [segredo], "sync.lote": "0"})
        assert "Não foi salvo" in r.text and segredo not in r.text
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM settings_value WHERE key = %s", (chave,))
