"""Controle de lote de medicamentos e vacinas: entrada com lote e validade, saída pelo lote que vence primeiro, avisos."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from mooduo import clock
from mooduo.addons.mooduo_entrada import lotes as LT
from mooduo.addons.mooduo_petshop import avisos as AV


def _produto(env, nome="Antibiótico teste", controla=True):
    return env["core.produto"].create({"sku": f"LT-{uuid.uuid4().hex[:8]}", "nome": nome, "uom": "un",
                                       "preco_base": Decimal("10"), "controla_lote": controla})


def _ponto(env):
    return env["estoque.ponto"].create({"nome": f"Farmácia {uuid.uuid4().hex[:6]}", "padrao": False, "ativo": True})


def _mov(env, produto, ponto, tipo, qtd, lote=None, validade=None):
    return env["estoque.movimento"].create({
        "ponto_id": ponto.id, "produto_id": produto.id, "tipo": tipo, "quantidade": Decimal(str(qtd)),
        "origem": "teste", "lote": lote, "validade": validade, "criado_em": clock.now()})


def test_produto_tem_o_campo_controla_lote(make_env):
    with make_env("A") as env:
        assert "controla_lote" in env["core.produto"]._fields


def test_entrada_de_produto_com_lote_exige_lote_e_validade(make_env):
    hoje = clock.now().date()
    with make_env("A") as env:
        prod, pt = _produto(env), _ponto(env)
        with pytest.raises(ValueError, match="lote da entrada"):
            _mov(env, prod, pt, "entrada", 5, validade=hoje + timedelta(days=90))
        with pytest.raises(ValueError, match="validade"):
            _mov(env, prod, pt, "entrada", 5, lote="L1")
        ok = _mov(env, prod, pt, "entrada", 5, lote="L1", validade=hoje + timedelta(days=90))
        assert ok.lote == "L1"


def test_saida_sem_lote_usa_o_que_vence_primeiro(make_env):
    hoje = clock.now().date()
    with make_env("A") as env:
        prod, pt = _produto(env), _ponto(env)
        _mov(env, prod, pt, "entrada", 10, lote="L-B", validade=hoje + timedelta(days=200))
        _mov(env, prod, pt, "entrada", 5, lote="L-A", validade=hoje + timedelta(days=60))
        s1 = _mov(env, prod, pt, "saida", -3)
        assert s1.lote == "L-A" and str(s1.validade) == str(hoje + timedelta(days=60))
        s2 = _mov(env, prod, pt, "saida", -2)                 # L-A ainda tem 2
        assert s2.lote == "L-A"
        s3 = _mov(env, prod, pt, "saida", -1)                 # L-A zerou: passa para L-B
        assert s3.lote == "L-B"


def test_produto_sem_controle_de_lote_nao_exige_nada(make_env):
    with make_env("A") as env:
        prod, pt = _produto(env, "Ração", controla=False), _ponto(env)
        m = _mov(env, prod, pt, "entrada", 5)
        assert not m.lote


def test_lote_que_vence_aparece_nos_avisos(make_env):
    hoje = clock.now().date()
    with make_env("A") as env:
        prod, pt = _produto(env, "Vacina teste"), _ponto(env)
        _mov(env, prod, pt, "entrada", 4, lote="L-V", validade=hoje + timedelta(days=5))
        assert any(item["lote"] == "L-V" for item in LT.vencendo(env, 30))
        avisos = AV.avisos(env, 30)
        assert any(a["tipo"] == "lote" and "L-V" in a["titulo"] for a in avisos)
