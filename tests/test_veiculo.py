"""Cadastro de veículo: fabricante, marca e modelo para buscar; placa antiga e Mercosul."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import pytest

from mooduo.addons.mooduo_oficina.models import formatar_placa, normalizar_placa


@pytest.mark.parametrize("entrada,saida", [("abc-1234", "ABC1234"), ("ABC 1234", "ABC1234"), ("abc1d23", "ABC1D23"),
                                           ("ABC-1D23", "ABC1D23"), ("", None), (None, None)])
def test_placa_antiga_e_mercosul_normalizadas(entrada, saida):
    assert normalizar_placa(entrada) == saida


@pytest.mark.parametrize("ruim", ["AB-12345", "ABCD123", "123-ABCD", "ABC12D3", "AB1D234", "ABC123"])
def test_placa_invalida(ruim):
    with pytest.raises(ValueError, match="Placa inválida"):
        normalizar_placa(ruim)


def test_formato_de_exibicao():
    assert formatar_placa("ABC1234") == "ABC-1234" and formatar_placa("ABC1D23") == "ABC1D23"


def test_modelo_traz_marca_e_fabricante_e_placa_nao_repete(make_env):
    with make_env("A") as env:
        fab = env["svc.veiculo_fabricante"].create({"nome": "Volkswagen"})
        marca = env["svc.veiculo_marca"].create({"nome": "VW", "fabricante_id": fab.id})
        modelo = env["svc.veiculo_modelo"].create({"nome": "Gol 1.0", "marca_id": marca.id})
        assert modelo.fabricante_id == fab.id                           # a marca trouxe o fabricante
        v = env["svc.veiculo"].create({"nome": "Gol da loja", "modelo_id": modelo.id, "placa": "abc-1234"})
        assert (v.marca_id, v.fabricante_id) == (marca.id, fab.id)       # o modelo trouxe os dois
        assert (v.modelo, v.marca, v.fabricante) == ("Gol 1.0", "VW", "Volkswagen")
        assert v.placa == "ABC1234"
        assert v.nome == "VW Gol 1.0 ABC-1234"                            # nome automático: marca + modelo + placa
        with pytest.raises(ValueError, match="Placa inválida"):
            env["svc.veiculo"].create({"nome": "Ruim", "placa": "XX-99"})
        with pytest.raises(ValueError, match="Já existe um veículo"):
            env["svc.veiculo"].create({"nome": "Repetido", "placa": "ABC1234"})
        v.write({"placa": "ABC1D23"})                                    # trocar a própria placa pode
        assert env["svc.veiculo"].browse([v.id]).placa == "ABC1D23"


def test_cadastro_padrao_de_veiculo_nasce_uma_vez(make_env):
    from mooduo.addons.mooduo_oficina import veiculo_dados as D
    from mooduo.orm import Filter

    with make_env("A") as env:
        assert D.garantir_padroes(env) > 100
        assert D.garantir_padroes(env) == 0                                    # a segunda vez não repete
        marca = env["svc.veiculo_marca"].search(Filter.eq("nome", "Fiat"), limit=1)
        assert marca and env["svc.veiculo_fabricante"].browse([marca.fabricante_id]).nome == "Stellantis"
        gol = env["svc.veiculo_modelo"].search(Filter.eq("nome", "Gol"), limit=1)
        assert gol and gol.marca_id == env["svc.veiculo_marca"].search(Filter.eq("nome", "Volkswagen"), limit=1).id


def test_salvar_pela_janela_do_campo_nao_recarrega_a_pagina_inteira():
    """O registro aberto pela seta de um campo salva e só avisa a tela de trás (nada de página cheia dentro da janela)."""
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as web:
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = web.get("/clientes?")
        import re
        rid = re.search(r'href="/clientes/([0-9a-f-]{36})"', r.text).group(1)
        aberta = web.get(f"/clientes/{rid}?embed=1")
        assert "o-embed-body" in aberta.text and "o-navbar" not in aberta.text
        salva = web.post(f"/clientes/{rid}?embed=1", data={"_embed": "1"}, follow_redirects=False)
        assert salva.status_code == 200 and "mooduoRel" in salva.text


def test_checklist_padrao_vem_cadastrado(make_env):
    from mooduo.addons.mooduo_service import checklist_dados
    from mooduo.orm import Filter

    with make_env("A") as env:
        n = checklist_dados.garantir_padroes(env)
        assert n > 20
        assert env["svc.checklist"].search_count(Filter.TRUE) == n
        assert checklist_dados.garantir_padroes(env) == 0               # só na primeira vez

