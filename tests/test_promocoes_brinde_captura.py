"""Captura de uma chamada local, sem rede e sem prova fiscal."""
import hashlib

import pytest
from lxml import etree

from mooduo.addons.mooduo_entrada import promocoes_brinde_captura as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_retorno as R
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_retorno import _caso


@pytest.mark.parametrize("op", ["autorizacao", "consulta"])
@pytest.mark.parametrize("status", [200, 302, 429, 503])
def test_uma_chamada_preserva_original_mesmo_em_erro(assinador, op, status):
    args, ctx, retorno, _ = _caso(assinador, op)
    bruto = etree.tostring(retorno)
    cap = C.capturar_sintetico(*args, fixture=C.FixtureResposta(status, bruto),
                               recebido_em=ctx["agora"], **ctx)
    assert cap.chamadas == 1 and cap.status_http == status
    assert cap.resposta == bruto and cap.resposta_sha256 == hashlib.sha256(bruto).hexdigest()
    assert cap.requisicao_sha256 == args[3]["requisicao_sha256"]
    assert cap.destino_sha256 == args[3]["destino_sha256"]
    assert cap.origem == "fixture_sintetica" and cap.evidencia_autenticada is False
    resultado = R.diagnosticar_retorno_sintetico(*args, bruto=cap.resposta, status_http=cap.status_http,
                                               recebido_em=cap.recebido_em, **ctx)
    assert resultado["permite_consumir"] is False
    assert resultado["estado"] == ("protocolo_coerente_sintetico" if status == 200 else "retorno_desconhecido")


@pytest.mark.parametrize("falha", ["timeout", "falha"])
def test_falha_sem_retry(assinador, falha):
    args, ctx, _, _ = _caso(assinador)
    cap = C.capturar_sintetico(*args, fixture=C.FixtureResposta(None, None, falha),
                               recebido_em=ctx["agora"], **ctx)
    assert cap.chamadas == 1 and cap.estado_transporte == falha
    assert cap.resposta_sha256 is cap.resposta is cap.status_http is None


def test_limite_e_compromisso_antes_de_chamar(assinador, monkeypatch):
    args, ctx, _, _ = _caso(assinador)
    monkeypatch.setattr(R, "_MAX_RESPOSTA", 5)
    cap = C.capturar_sintetico(*args, fixture=C.FixtureResposta(503, b"mais de cinco"),
                               recebido_em=ctx["agora"], **ctx)
    assert cap.estado_transporte == "excedeu_limite" and cap.status_http == 503
    assert cap.resposta is cap.resposta_sha256 is None
    args[3]["destino_sha256"] = "0"*64
    with pytest.raises(ValueError, match="Compromisso"):
        C.capturar_sintetico(*args, fixture=C.FixtureResposta(200, b""), recebido_em=ctx["agora"], **ctx)


def test_nao_aceita_transporte_ou_callback_arbitrario(assinador):
    args, ctx, _, _ = _caso(assinador)
    with pytest.raises(TypeError, match="fixture"):
        C.capturar_sintetico(*args, fixture=lambda: None, recebido_em=ctx["agora"], **ctx)
