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



# ------------------------------------------------------------------ revisão do Arquiteto (B2, A4, A5, A9)
def _limite_da_empresa(make_env, valor):
    """Limite de identificação da empresa do teste (revisado), gravado de verdade; devolve o id para apagar no fim."""
    with make_env("A", rollback=False) as env:
        cid = next(iter(env.company_ids))
        return env.conn.execute(
            "INSERT INTO fiscal_parametro (id, company_id, chave, valor, unidade, vigencia_ini, revisado_por_fiscal) "
            "VALUES (gen_random_uuid(), %s, 'nfce_identificacao_valor', %s, 'reais', '2017-02-01', '2026-12-15') "
            "RETURNING id", (cid, valor)).fetchone()[0]


def _apagar_limite(make_env, pid):
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM fiscal_parametro WHERE id = %s", (pid,))


def test_tela_pedir_desligado_acima_do_limite_forca_a_pergunta_sem_sem_cpf(web_admin, cenario, make_env):  # noqa: F811
    _pedir_cpf(make_env, False)
    pid = _limite_da_empresa(make_env, 5)                                  # a venda de R$ 10 passa do limite
    try:
        caixa = _lancar(web_admin, cenario)
        tela = web_admin.get(f"/pdv/caixa/{caixa}").text
        assert 'id="pdv-cpf"' in tela and 'id="dlg-cpf"' in tela and 'data-cpf-decidir="1"' in tela
        assert 'data-cpf-exige="1"' in tela and "obrigatório" in tela and "R$ 5,00 ou mais" in tela
        assert ">Sem CPF<" not in tela and "Não é obrigatório" not in tela and 'id="form-sem-cpf"' not in tela
        res = _finalizar(web_admin, cenario, caixa)
        assert res["ok"] is False and "precisa do CPF ou CNPJ" in res["aviso"]
        ok = web_admin.post(f"/pdv/caixa/{caixa}/cpf", data={"documento": CPF_OK}, headers=AJAX).json()
        assert ok["ok"] is True
        assert _finalizar(web_admin, cenario, caixa)["ok"] is True
    finally:
        _apagar_limite(make_env, pid)


def test_fechamento_mostra_venda_com_cpf_pendente(web_admin, cenario, make_env):  # noqa: F811
    _pedir_cpf(make_env, True)
    caixa = _lancar(web_admin, cenario)
    web_admin.post(f"/pdv/caixa/{caixa}/cpf", data={"sem_cpf": "1"}, headers=AJAX)
    assert _finalizar(web_admin, cenario, caixa)["ok"] is True
    with make_env("A", rollback=False) as env:
        venda = list(env["pos.venda"].search(Filter.eq("caixa_id", uuid.UUID(caixa)), order="id desc", limit=1))[0]
        env.conn.execute("UPDATE pos_venda SET cpf_situacao = 'pendente' WHERE id = %s", (venda.id,))
        numero = venda.numero
    tela = web_admin.get(f"/pdv/caixa/{caixa}/fechamento").text
    assert 'id="cpf-pendentes"' in tela and "CPF pendente" in tela and numero in tela


def test_rota_cpf_sem_login_nao_grava(cenario, make_env):  # noqa: F811
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as anonimo:
        r = anonimo.post(f"/pdv/caixa/{cenario['caixa_id']}/cpf", data={"documento": CPF_OK}, headers=AJAX,
                         follow_redirects=False)
        assert r.status_code in (302, 303, 401, 403)
    with make_env("A") as env:
        assert not env.conn.execute("SELECT 1 FROM pos_venda WHERE caixa_id = %s AND cliente_documento = %s",
                                    (uuid.UUID(cenario["caixa_id"]), CPF_OK)).fetchone()


def test_rota_cpf_sem_token_csrf_da_403(cenario):  # noqa: F811
    from fastapi.testclient import TestClient

    from mooduo.web.app import app
    from tests.test_csrf import _exigir_ligado, _senha_admin

    _exigir_ligado(app)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.sem_csrf_auto = True
        r = c.post("/login", data={"login": "admin", "senha": _senha_admin()}, follow_redirects=False)
        assert r.status_code == 303
        r = c.post(f"/pdv/caixa/{cenario['caixa_id']}/cpf", data={"documento": CPF_OK}, follow_redirects=False)
        assert r.status_code == 403
