"""Plano de contas e grupo de contas: o código cai no prefixo mais longo, como no Odoo."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_financeiro.models import cabe_no_prefixo
from mooduo.addons.mooduo_financeiro.plano_padrao import aplicar, entra_no_padrao
from mooduo.addons.mooduo_financeiro.tabelas import grupo_interno, traz_saldo_inicial
from mooduo.orm import Filter


def test_prefixo_como_no_odoo():
    assert cabe_no_prefixo("1", "1", "1.01.001")
    assert cabe_no_prefixo("1.01", "1.01", "1.01.001")
    assert not cabe_no_prefixo("1.02", "1.02", "1.01.001")
    assert cabe_no_prefixo("2", "3", "2.5")
    assert not cabe_no_prefixo("2", "3", "4")
    assert not cabe_no_prefixo("", "1", "1")
    assert grupo_interno("asset_cash") == "ativo"
    assert grupo_interno("expense") == "despesa"
    assert traz_saldo_inicial("asset_cash")
    assert not traz_saldo_inicial("income")
    assert traz_saldo_inicial("off_balance")          # compensação traz o saldo (Odoo 19, plano 2.3)


def test_grupo_pelo_prefixo_pai_e_conciliacao(make_env):
    with make_env("A") as env:
        amplo = env["fin.grupo_conta"].create({"nome": "Ativo", "prefixo_inicial": "1"})
        assert amplo.prefixo_final == "1" and not amplo.grupo_pai_id
        especifico = env["fin.grupo_conta"].create({"nome": "Disponível", "prefixo_inicial": "1.01", "prefixo_final": "1.01"})
        assert especifico.grupo_pai_id == amplo.id
        with pytest.raises(ValueError, match="prefixo final"):
            env["fin.grupo_conta"].create({"nome": "Invertido", "prefixo_inicial": "3", "prefixo_final": "2"})

        caixa = env["fin.conta"].create({"codigo": "1.01.001", "nome": "Caixa", "tipo": "asset_cash"})
        assert caixa.grupo_id == especifico.id
        assert caixa.grupo_interno == "ativo" and caixa.traz_saldo_inicial
        banco = env["fin.conta"].create({"codigo": "1.02.001", "nome": "Banco", "tipo": "asset_cash"})
        assert banco.grupo_id == amplo.id

        # grupo mais específico criado depois puxa a conta que já existia
        env["fin.grupo_conta"].create({"nome": "Bancos", "prefixo_inicial": "1.02"})
        assert env["fin.conta"].browse([banco.id]).grupo_id != amplo.id

        receber = env["fin.conta"].create({
            "codigo": "1.01.002", "nome": "Clientes", "tipo": "asset_receivable", "conciliavel": False})
        assert receber.conciliavel
        receita = env["fin.conta"].create({"codigo": "9.01.001", "nome": "Vendas", "tipo": "income"})
        assert not receita.traz_saldo_inicial and receita.grupo_interno == "receita" and not receita.grupo_id
        with pytest.raises(ValueError, match="código"):
            env["fin.conta"].create({"nome": "Sem código", "tipo": "expense"})


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_plano_padrao_deixa_clientes_e_bancos_de_fora(make_env):
    assert not entra_no_padrao("1.1.02.001.001")
    assert not entra_no_padrao("1.1.01.002.002")
    assert not entra_no_padrao("2.1.01.001.0001")
    assert entra_no_padrao("1.1.02.008.001")
    with make_env("A") as env:
        # outros testes gravam a conta de clientes/bancos sob demanda na empresa A: o que importa é aplicar() não criá-las
        antes = {c: bool(env["fin.conta"].search(Filter.eq("codigo", c))) for c in ("1.1.02.001.001", "1.1.01.002.001")}
        aplicar(env)
        estoque = env["fin.conta"].search(Filter.eq("codigo", "1.1.02.008.001"))
        assert estoque.nome == "ESTOQUE DE MERCADORIA PARA REVENDA"
        assert estoque.grupo_id
        for codigo, existia in antes.items():
            assert bool(env["fin.conta"].search(Filter.eq("codigo", codigo))) == existia, codigo
        capital = env["fin.conta"].search(Filter.eq("codigo", "2.5.01.001.001"))
        assert capital.tipo == "equity" and capital.grupo_interno == "patrimonio"
        apuracao = env["fin.conta"].search(Filter.eq("codigo", "2.5.03.001.003"))
        assert apuracao.tipo == "equity_unaffected"
        veiculo = env["fin.conta"].search(Filter.eq("codigo", "1.2.01.003.001"))
        assert veiculo.tipo == "asset_fixed"
        ativo = env["fin.grupo_conta"].search(Filter.eq("prefixo_inicial", "1"))
        circulante = env["fin.grupo_conta"].search(Filter.eq("prefixo_inicial", "1.1"))
        assert circulante.grupo_pai_id == ativo.id
        nomes = " ".join(r.nome for r in env["fin.conta"].search())
        assert "DENISIANE" not in nomes and "SICOOB" not in nomes


def test_menu_e_telas(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    home = web.get("/").text
    assert 'href="/financeiro/painel"' in home and "Financeiro" in home      # o app abre no painel
    grupos = web.get("/financeiro/grupos").text
    assert grupos and "Grupo de Contas" in grupos and "Plano de Contas" in grupos
    contas = web.get("/financeiro/contas?q=ESTOQUE").text
    assert "Plano de Contas" in contas and "ESTOQUE DE MERCADORIA PARA REVENDA" in contas
    assert "Nenhuma conta encontrada" in web.get("/financeiro/contas?q=SICOOB").text
    assert "FORNECEDORES" in web.get("/financeiro/grupos?q=FORNECEDORES").text
    novo = web.get("/financeiro/contas/novo").text
    assert "Tipo" in novo and "Permite conciliação" in novo and "Grupo interno" in novo
    r = web.post("/financeiro/grupos", data={"nome": "Passivo", "prefixo_inicial": "2"})
    assert "salvo" in r.text and "Passivo" in r.text
    r = web.post("/financeiro/contas", data={"nome": "Fornecedores", "codigo": "2.01.001", "tipo": "liability_payable"})
    assert "salvo" in r.text and "2.01.001" in r.text and "2 Passivo" in r.text
    r = web.post("/financeiro/contas", data={"nome": "Outra", "codigo": "2.01.001", "tipo": "expense"})
    assert "Já existe uma conta com esse código" in r.text
