"""Correções da auditoria (SM-47) no Estoque: mensagens com quantidade legível e movimentos sem nome técnico."""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_estoque import servico as E

from .test_entrada import _produto


def test_qtd_texto_sem_casas_sobrando_e_com_virgula():
    assert E.qtd_texto(D("9.0000")) == "9" and E.qtd_texto(D("2.5000")) == "2,5" and E.qtd_texto(D("10")) == "10"
    assert E.qtd_texto(D("100.0000")) == "100" and E.qtd_texto(D("0.0000")) == "0"


def test_saldo_insuficiente_fala_numero_limpo(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"estoque.validar_saida": True})
        cabo = _produto(env, "FIXEST-CABO")
        E.lancar(env, produto_id=cabo.id, tipo="entrada", quantidade_=D("2.5"), motivo="compra")
        with pytest.raises(E.EstoqueErro) as e:
            E.lancar(env, produto_id=cabo.id, tipo="saida", quantidade_=D("4"), motivo="entrega")
        assert "tem 2,5 e a saída pede 4." in str(e.value) and "0000" not in str(e.value)


def test_movimentos_traduz_motivo_e_origem():
    from mooduo.web.app import app

    t = (__import__("pathlib").Path(__file__).resolve().parents[1] / "mooduo/web/templates/estoque_movimentos.html").read_text("utf-8")
    for tecnico in ("nfe_entrada", "pos.venda.estorno", "ordem_servico"):
        assert f"'{tecnico}':" in t
    assert "'venda': 'Venda'" in t
    with TestClient(app) as c:
        from mooduo.seed import ADMIN_PASSWORD
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert c.get("/estoque/movimentos").status_code == 200
