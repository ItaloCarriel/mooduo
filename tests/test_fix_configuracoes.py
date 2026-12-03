"""Correções da auditoria (SM-47) em Configurações: formatos conferidos, salvar sem mexer em nada, sequência e 404."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_settings.models import set_values


def _def(key, **kw):
    return S.SettingDef(key=key, label="Rótulo", type="str", scope="company", **kw)


@pytest.mark.parametrize("key", ["email.url_publica", "restaurante.url_publica", "servicos.url_publica", "sync.cloud_url",
                                 "servicos.wa_url"])
@pytest.mark.parametrize("valor", ["abc", "erp.minhaloja.com.br", "ftp://x.com", "https://", "https://a b.com"])
def test_endereco_da_internet_precisa_comecar_com_http(key, valor):
    with pytest.raises(ValueError, match="https://"):
        _def(key).parse(valor)


@pytest.mark.parametrize("valor", ["https://erp.minhaloja.com.br", "http://192.168.0.10:8180/", "https://a.com/x?y=1"])
def test_endereco_da_internet_valido_passa(valor):
    assert _def("email.url_publica").parse(f"  {valor} ") == valor


def test_endereco_vazio_continua_valendo_como_sem_valor():
    assert _def("sync.cloud_url").parse("   ") is None


@pytest.mark.parametrize("key", ["restaurante.pix_email", "restaurante.dmuch_usuario"])
def test_email_de_configuracao_conferido(key):
    with pytest.raises(ValueError, match="nome@empresa"):
        _def(key).parse("sem-arroba")
    assert _def(key).parse("loja@exemplo.test") == "loja@exemplo.test"


def test_codigo_e_aliquota_do_iss_conferidos():
    d_cod, d_iss = _def("fiscal.nfse_ctribnac"), _def("fiscal.nfse_aliquota_iss")
    with pytest.raises(ValueError, match="6 números"):
        d_cod.parse("12")
    assert d_cod.parse("010101") == "010101"
    for ruim in ("abc", "101", "-1"):
        with pytest.raises(ValueError, match="percentual"):
            d_iss.parse(ruim)
    assert d_iss.parse("2,5") == "2,5" and d_iss.parse("0") == "0"


def test_salvar_texto_vazio_nao_conta_como_alteracao(make_env):
    with make_env("A") as env:
        set_values(env, {"frete.ciot_chave_gerador": "abc"})
        assert set_values(env, {"frete.ciot_chave_gerador": None}) == ["frete.ciot_chave_gerador"]
        assert set_values(env, {"frete.ciot_chave_gerador": None}) == []          # já está sem valor
        assert set_values(env, {"frete.ciot_chave_gerador": ""}) == []


def test_sequencia_recusa_variavel_desconhecida_e_aceita_as_conhecidas(make_env):
    with make_env("A") as env:
        Sq = env["settings.sequencia"]
        base = {"nome": "Teste", "digitos": 4, "proximo": 1, "incremento": 1, "reiniciar": "nunca"}
        for ruim in ("X/{xyz}/", "X/{ano", "X/}", "{Ano}/"):
            with pytest.raises(ValueError, match="entre chaves"):
                Sq.create({**base, "codigo": "sm47.a", "prefixo": ruim})
        with pytest.raises(ValueError, match="entre chaves"):
            Sq.create({**base, "codigo": "sm47.b", "sufixo": "-{semana}"})
        ok = Sq.create({**base, "codigo": "sm47.c", "prefixo": "PED/{ano}/{mes}-", "sufixo": "/{ano2}{dia}"})
        assert ok.prefixo == "PED/{ano}/{mes}-"


def test_dias_negativos_da_condicao_tem_mensagem_clara(make_env):
    with make_env("A") as env:
        c = env["pgto.condicao"].create({"nome": "SM47", "linha_ids": [{"ordem": 1, "dias": 0, "percentual": 100}]})
        with pytest.raises(ValueError, match="de 0 ou mais"):
            env["pgto.condicao_linha"].create({"condicao_id": c.id, "ordem": 2, "dias": -3, "percentual": 0})
        with pytest.raises(ValueError, match="entre 0 e 100"):
            env["pgto.condicao_linha"].create({"condicao_id": c.id, "ordem": 2, "dias": 1, "percentual": 150})


def test_acessos_de_usuario_com_id_invalido_abre_404_e_a_api_segue_422():
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        r = c.get("/configuracoes/usuarios/xyz/acessos")
        assert r.status_code == 404 and "text/html" in r.headers["content-type"]
        assert c.get("/configuracoes/usuarios/xyz/acessos", headers={"accept": "application/json"}).status_code == 422
