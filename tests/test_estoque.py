"""Estoque simples: saldo por item, entrada e saída manuais, quem lançou e para quem foi, aviso de estoque mínimo."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_estoque import servico as E
from mooduo.orm import Filter

from .test_entrada import _produto


def _item(env, sku, **kw):
    return _produto(env, sku, **kw)


def test_quantidade_aceita_virgula_e_barra_o_que_nao_serve():
    assert E.quantidade("10") == D("10") and E.quantidade("2,5") == D("2.5") and E.quantidade("1.250,75") == D("1250.75")
    for ruim in ("", "0", "-3", "abc", "1,23456", "nan"):
        with pytest.raises(E.EstoqueErro):
            E.quantidade(ruim)


def test_entrada_e_saida_mexem_no_saldo_e_guardam_quem_e_para_quem(make_env):
    with make_env("A") as env:
        tablet = _item(env, "EST-TAB")
        aluno = env["core.parceiro"].create({"nome": "Aluno Joao", "tipo_pessoa": "fisica"})
        assert E.saldo(env, tablet.id) == 0
        r = E.lancar(env, produto_id=tablet.id, tipo="entrada", quantidade_=D("10"), motivo="compra")
        assert r["saldo"] == D("10") and not r["baixo"]
        r = E.lancar(env, produto_id=tablet.id, tipo="saida", quantidade_=D("1"), parceiro_id=aluno.id, motivo="entrega",
                     observacao="Tablet 123")
        assert r["saldo"] == D("9") and E.saldo(env, tablet.id) == D("9")
        mov = list(env["estoque.movimento"].search(Filter.and_(Filter.eq("produto_id", tablet.id),
                                                                Filter.eq("tipo", "saida")), limit=5))[0]
        assert mov.parceiro_id == aluno.id and mov.motivo == "entrega" and mov.quantidade == D("-1")
        assert mov.observacao == "Tablet 123" and mov.origem == "manual"
        hist = E.movimentos(env, tablet.id)
        assert [h["quantidade"] for h in hist] == [D("-1"), D("10")] and hist[0]["parceiro"] == "Aluno Joao"


def test_saida_maior_que_o_saldo_e_barrada(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"estoque.validar_saida": True})
        cabo = _item(env, "EST-CABO")
        E.lancar(env, produto_id=cabo.id, tipo="entrada", quantidade_=D("3"), motivo="compra")
        with pytest.raises(E.EstoqueErro, match="Saldo insuficiente"):
            E.lancar(env, produto_id=cabo.id, tipo="saida", quantidade_=D("4"), motivo="entrega")
        assert E.saldo(env, cabo.id) == D("3")


def test_saida_sem_validacao_permite_saldo_negativo(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        cabo = _item(env, "EST-NEGATIVO-QA")
        set_values(env, {"estoque.validar_saida": False})
        r = E.lancar(env, produto_id=cabo.id, tipo="saida", quantidade_=D("4"), motivo="entrega")
        assert r["saldo"] == D("-4")
        set_values(env, {"estoque.validar_saida": True})
        with pytest.raises(E.EstoqueErro, match="Saldo insuficiente"):
            E.lancar(env, produto_id=cabo.id, tipo="saida", quantidade_=D("1"), motivo="entrega")


def test_validacao_global_aplica_a_saida_de_faturamento(make_env):
    from mooduo.addons.mooduo_entrada.importacao import ponto_padrao
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        produto = _item(env, "EST-FATURA-QA")
        ponto = ponto_padrao(env)
        set_values(env, {"estoque.validar_saida": True})
        with pytest.raises(ValueError, match="Saldo insuficiente"):
            env["estoque.movimento"].create({"produto_id": produto.id, "ponto_id": ponto.id, "tipo": "saida",
                                             "quantidade": D("-1"), "origem": "fatura_venda"})


def test_estoque_baixo_avisa_e_aparece_no_filtro(make_env):
    with make_env("A") as env:
        tablet = _item(env, "EST-MIN")
        sem_minimo = _item(env, "EST-SEMMIN")
        tablet.write({"estoque_minimo": D("5")})
        E.lancar(env, produto_id=tablet.id, tipo="entrada", quantidade_=D("8"), motivo="compra")
        E.lancar(env, produto_id=sem_minimo.id, tipo="entrada", quantidade_=D("1"), motivo="compra")
        assert not E.lancar(env, produto_id=tablet.id, tipo="saida", quantidade_=D("2"), motivo="entrega")["baixo"]       # 6 > 5
        r = E.lancar(env, produto_id=tablet.id, tipo="saida", quantidade_=D("1"), motivo="entrega")                          # 5 = mínimo
        assert r["baixo"] and r["minimo"] == D("5")
        baixos = {i["sku"] for i in E.listar(env, so_baixo=True)}
        assert "EST-MIN" in baixos and "EST-SEMMIN" not in baixos
        assert E.contar_baixos(env) >= 1
        achados = E.listar(env, q="est-min")
        assert [i["sku"] for i in achados] == ["EST-MIN"] and achados[0]["baixo"] and achados[0]["saldo"] == D("5")


def test_item_com_lote_e_motivo_invalido_sao_barrados(make_env):
    with make_env("A") as env:
        vacina = _item(env, "EST-LOTE", controla_lote=True)
        with pytest.raises(E.EstoqueErro, match="lote"):
            E.lancar(env, produto_id=vacina.id, tipo="entrada", quantidade_=D("1"), motivo="compra")
        comum = _item(env, "EST-OK")
        with pytest.raises(E.EstoqueErro, match="Motivo"):
            E.lancar(env, produto_id=comum.id, tipo="entrada", quantidade_=D("1"), motivo="entrega")


def test_telas_do_estoque_e_lancamento_pela_web():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.get("/estoque")
        assert r.status_code == 200 and "Estoque" in r.text
        assert c.get("/estoque/movimentos").status_code == 200
        assert c.get("/estoque?f=baixo&q=x").status_code == 200
        import re

        achado = re.search(r'href="/estoque/lancar\?tipo=entrada&item=([0-9a-f-]{36})"', r.text)
        if achado:
            assert c.get(f"/estoque/lancar?tipo=entrada&item={achado.group(1)}").status_code == 200
            assert c.get(f"/estoque/lancar?tipo=saida&item={achado.group(1)}").status_code == 200
            ok = c.post("/estoque/lancar", data={"tipo": "entrada", "item": achado.group(1), "quantidade": "2",
                                                 "motivo": "compra"}, follow_redirects=False)
            assert ok.status_code == 303 and ok.headers["location"] == "/estoque"
            ruim = c.post("/estoque/lancar", data={"tipo": "entrada", "item": achado.group(1), "quantidade": "x"},
                          follow_redirects=False)
            assert ruim.status_code == 303 and "/estoque/lancar" in ruim.headers["location"]
