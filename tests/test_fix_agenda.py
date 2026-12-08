"""SM-47 · Agenda: dia fora da janela, ano absurdo no horário e resposta pública com valor inesperado."""

from __future__ import annotations

import contextlib
import datetime as dt
import types
import uuid

import pytest

from mooduo.addons.mooduo_service import lembrete as LB
from mooduo.addons.mooduo_service.servico import OsErro
from tests.test_salao_comissao import salao  # noqa: F401
from tests.test_salao_lembrete import _horario


def test_dia_da_url_fora_de_2000_a_2100_volta_ao_padrao():
    from mooduo.web.app import app  # noqa: F401  (o app carrega antes: evita o ciclo records <-> agenda)
    from mooduo.web import agenda_web as W

    padrao = dt.date(2030, 5, 6)
    assert W._data("2031-02-03", padrao) == dt.date(2031, 2, 3)
    assert W._data("2000-01-01", padrao) == dt.date(2000, 1, 1) and W._data("2100-12-31", padrao) == dt.date(2100, 12, 31)
    for ruim in ("0001-01-01", "9999-12-31", "1999-12-31", "2101-01-01", "xyz", "2026-02-30", "", None):
        assert W._data(ruim, padrao) == padrao
    # mesmo no limite, o dia anterior e o seguinte do quadro cabem em date
    assert W._data("2100-12-31", padrao) + dt.timedelta(days=7) < dt.date.max


def test_horario_com_ano_absurdo_e_recusado_com_mensagem_clara(salao):  # noqa: F811
    env = salao
    base = {"titulo": "SM47 ano"}
    with pytest.raises(OsErro, match="início do agendamento precisa estar entre os anos 2000 e 2100"):
        env["svc.agendamento"].create({**base, "inicio": dt.datetime(1, 1, 1, 9), "fim": dt.datetime(1, 1, 1, 10)})
    with pytest.raises(OsErro, match="início do agendamento precisa estar entre os anos"):
        env["svc.agendamento"].create({**base, "inicio": dt.datetime(9999, 12, 31, 23)})   # sem fim: nem estoura a conta
    with pytest.raises(OsErro, match="fim do agendamento precisa estar entre os anos"):
        env["svc.agendamento"].create({**base, "inicio": dt.datetime(2031, 1, 1, 9), "fim": dt.datetime(2500, 1, 1, 9)})
    ok = env["svc.agendamento"].create({**base, "inicio": dt.datetime(2031, 1, 1, 9), "fim": dt.datetime(2031, 1, 1, 10)})
    assert ok.id


def _como_pagina_publica(monkeypatch, env):
    from mooduo.web import salao_horario_web as W

    @contextlib.contextmanager
    def _abrir(_cid):
        yield env

    monkeypatch.setattr(W, "_abrir", _abrir)
    return W


def _pedido():
    return types.SimpleNamespace(session={})


def test_valor_inesperado_na_resposta_publica_nao_cancela_o_horario(salao, monkeypatch):  # noqa: F811
    from mooduo.web.app import app  # noqa: F401

    env = salao
    ag = _horario(env)
    ag = LB.garantir_token(env, ag)
    W = _como_pagina_publica(monkeypatch, env)
    for lixo in ("xyz", "", "CANCELAR", "confirmar "):
        pedido = _pedido()
        r = W.horario_responder(pedido, uuid.uuid4(), ag.token_confirmacao, acao=lixo)
        assert r.status_code == 303
        assert env["svc.agendamento"].browse([ag.id]).estado == "agendado"
    W.horario_responder(_pedido(), uuid.uuid4(), ag.token_confirmacao, acao="confirmar")
    assert env["svc.agendamento"].browse([ag.id]).confirmacao == "confirmado"
    W.horario_responder(_pedido(), uuid.uuid4(), ag.token_confirmacao, acao="cancelar")
    assert env["svc.agendamento"].browse([ag.id]).estado == "cancelado"


def test_textos_publicos_do_horario_valem_para_qualquer_ramo():
    import pathlib

    from mooduo.web import salao_horario_web as W

    fontes = [pathlib.Path(W.__file__).read_text(encoding="utf-8"), pathlib.Path(LB.__file__).read_text(encoding="utf-8")]
    assert all("Fale com o salão" not in f for f in fontes)
    assert all("Fale com a empresa" in f for f in fontes)


def test_horario_antigo_fora_da_janela_ainda_pode_ser_cancelado(salao):  # noqa: F811
    """A janela 2000–2100 vale para o que se grava agora; agendamento antigo com ano absurdo não fica preso."""
    from mooduo.addons.mooduo_service import agenda as AG

    env = salao
    antigo = types.SimpleNamespace(inicio=dt.datetime(1, 1, 1, 9), fim=dt.datetime(1, 1, 1, 10), tipo_id=None,
                                   estado="agendado", titulo="legado", recurso_id=None, tecnico_id=None,
                                   cliente_id=None, ativo_id=None, id=uuid.uuid4())
    vals = AG.preparar_agendamento(env["svc.agendamento"], {"estado": "cancelado"}, antigo)
    assert vals["estado"] == "cancelado"
    with pytest.raises(OsErro, match="entre os anos"):
        AG.preparar_agendamento(env["svc.agendamento"], {"inicio": dt.datetime(9999, 1, 1, 9)}, antigo)
