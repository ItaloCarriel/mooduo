"""CPF/CNPJ na nota pela tela do caixa (rotas web): pergunta, "Sem CPF", documento inválido e pedir_cpf desligado.

Fica num arquivo próprio, depois dos testes de modelos: estes testes gravam de verdade (sem rollback) e outros testes de
PDV contam pagamentos em dinheiro. A fixture ``cenario`` deixa ``pdv.pedir_cpf`` desligado para os testes antigos do
caixa (que não tratam de CPF); aqui cada teste liga e, no fim, desliga de novo.
"""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_settings.models import set_values
from mooduo.orm import Filter

from tests.test_pdv_tela_web import cenario, web_admin  # noqa: F401

CPF_OK = "52998224725"            # CPF de teste com dígitos verificadores certos (529.982.247-25)
AJAX = {"X-PDV-Ajax": "1"}


def _pedir_cpf(make_env, ligado: bool) -> None:
    with make_env("A", rollback=False) as env:
        set_values(env, {"pdv.pedir_cpf": ligado})


@pytest.fixture(autouse=True)
def _volta_a_regra_dos_testes_antigos(make_env):
    yield
    _pedir_cpf(make_env, False)




def _lancar(web_admin, cenario):  # noqa: F811
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"}, headers=AJAX)
    return caixa


def _finalizar(web_admin, cenario, caixa, **extra):  # noqa: F811
    return web_admin.post(f"/pdv/caixa/{caixa}/finalizar", headers=AJAX, data={
        "forma_1": cenario["dinheiro_id"], "valor_1": "10,00", "recebido_1": "10,00", **extra}).json()


def test_tela_pergunta_cpf_por_padrao_e_so_fecha_depois_de_decidir(web_admin, cenario, make_env):  # noqa: F811
    _pedir_cpf(make_env, True)
    caixa = _lancar(web_admin, cenario)
    tela = web_admin.get(f"/pdv/caixa/{caixa}")
    assert 'id="pdv-cpf"' in tela.text and 'id="dlg-cpf"' in tela.text and "CPF/CNPJ na nota?" in tela.text
    assert 'data-cpf-decidir="1"' in tela.text and ">Sem CPF<" in tela.text
    res = _finalizar(web_admin, cenario, caixa)                              # não decidiu: volta a pergunta, nada fecha
    assert res["ok"] is False and "CPF/CNPJ na nota" in res["aviso"]
    ruim = web_admin.post(f"/pdv/caixa/{caixa}/cpf", data={"documento": "123.456.789-00"}, headers=AJAX).json()
    assert ruim["ok"] is False and "CPF inválido" in ruim["aviso"]
    sem = web_admin.post(f"/pdv/caixa/{caixa}/cpf", data={"sem_cpf": "1"}, headers=AJAX).json()   # um toque
    assert sem["ok"] is True and "Sem CPF" in sem["aviso"]
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel").text
    assert 'data-cpf-decidir="0"' in painel and 'data-cpf="sem_cpf"' in painel
    assert _finalizar(web_admin, cenario, caixa)["ok"] is True               # "Sem CPF" não trava a venda
    with make_env("A", rollback=False) as env:
        venda = list(env["pos.venda"].search(Filter.eq("caixa_id", uuid.UUID(caixa)), order="id desc", limit=1))[0]
        assert venda.cpf_situacao == "sem_cpf" and venda.estado == "paga"


def test_tela_com_cpf_valido_mostra_formatado_e_grava(web_admin, cenario, make_env):  # noqa: F811
    _pedir_cpf(make_env, True)
    caixa = _lancar(web_admin, cenario)
    ok = web_admin.post(f"/pdv/caixa/{caixa}/cpf", data={"documento": CPF_OK}, headers=AJAX).json()
    assert ok["ok"] is True and CPF_OK not in ok["aviso"]                    # o aviso não repete o documento
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel").text
    assert "529.982.247-25" in painel and 'data-cpf="informado"' in painel and 'data-cpf-decidir="0"' in painel
    assert _finalizar(web_admin, cenario, caixa)["ok"] is True
    with make_env("A", rollback=False) as env:
        venda = list(env["pos.venda"].search(Filter.eq("caixa_id", uuid.UUID(caixa)), order="id desc", limit=1))[0]
        assert venda.cpf_situacao == "informado" and venda.cliente_documento == CPF_OK


def test_tela_com_pedir_cpf_desligado_nao_pergunta(web_admin, cenario, make_env):  # noqa: F811
    _pedir_cpf(make_env, False)
    caixa = _lancar(web_admin, cenario)
    tela = web_admin.get(f"/pdv/caixa/{caixa}").text
    assert 'id="pdv-cpf"' not in tela and 'id="dlg-cpf"' not in tela and 'data-cpf-decidir="0"' in tela
    assert _finalizar(web_admin, cenario, caixa)["ok"] is True



