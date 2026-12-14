"""Etapa 6a: data oficial do cancelamento no CT-e e no MDF-e (spec do Fiscal §4, critério 5 do §8).

SEFAZ simulada: nada é transmitido. 110112 no MDF-e é ENCERRAMENTO e nunca preenche a data. Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br import cancelamento as C
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.addons.mooduo_frete import servico as FR
from mooduo.orm import Filter

from .test_fiscal_mdfe import _ret, _ret_evento, _soap, sefaz
from .test_fiscal_nfe import assinador  # noqa: F401
from .test_frete import HOJE, _ctx, _ficha_pronta, preparar

# Instante do evento, SVRS (-03:00): relativo ao relógio real, sempre DEPOIS da emissão do teste (a emissão usa o "agora").
INSTANTE = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10)).replace(second=0, microsecond=0)
DH = INSTANTE.astimezone(dt.timezone(dt.timedelta(hours=-3))).isoformat()
DATA_LOCAL = INSTANTE.astimezone(ZoneInfo("America/Manaus")).date()


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("mdfe") or xsd.faltando("cte"):
        pytest.skip("XSD oficiais do CT-e/MDF-e não instalados")


def _com_data(ret: str, dh: str = DH) -> str:
    return ret.replace("<nProt>", f"<dhRegEvento>{dh}</dhRegEvento><nProt>", 1)


def _emitido(env, chave):
    return env["fiscal.emitido"].search(Filter.eq("chave", chave), limit=1)


def test_mdfe_encerramento_110112_nao_grava_data(make_env, monkeypatch, assinador):  # noqa: F811
    soap, _ = sefaz(lambda s, ch, raiz: _soap(_com_data(_ret_evento(ch)) if s == "evento" else _ret(ch)))
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        v, _ = preparar(env)
        r = FR.emitir_viagem(env, v.id, em=HOJE)
        FR.encerrar_viagem(env, v.id, em=HOJE)                                        # 110112 = encerramento
        d = _emitido(env, r.chave)
        assert d.situacao == "autorizada" and d.data_cancelamento is None
        ev = env["fiscal.evento"].search(Filter.eq("chave", r.chave), limit=1)
        assert ev.tp_evento == "110112" and b"dhRegEvento" in ev.xml.encode()        # tem data, mas não é cancelamento


def test_mdfe_cancelamento_grava_retorno(make_env, monkeypatch, assinador):  # noqa: F811
    soap, _ = sefaz(lambda s, ch, raiz: _soap(_com_data(_ret_evento(ch)) if s == "evento" else _ret(ch)))
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        v2, _ = preparar(env)
        r2 = FR.emitir_viagem(env, v2.id, em=HOJE)
        FR.cancelar_viagem(env, v2.id, "Documento incluido por engano na viagem", em=HOJE)
        d2 = _emitido(env, r2.chave)
        assert (d2.situacao, d2.data_cancelamento_origem, d2.data_cancelamento) == ("cancelada", "retorno", INSTANTE)
        assert C.data_local(env, d2) == DATA_LOCAL
        ev2 = env["fiscal.evento"].search(Filter.and_(Filter.eq("chave", r2.chave), Filter.eq("tp_evento", "110111")),
                                          limit=1)
        assert etree.QName(etree.fromstring(ev2.xml.encode())).localname == "procEventoMDFe"


def test_cte_cancelamento_grava_retorno_e_proc_evento(make_env, monkeypatch, assinador):  # noqa: F811
    from .test_fiscal_cte import _ret as cte_ret, _ret_evento as cte_ev, _soap as cte_soap, sefaz as cte_sefaz

    soap, _ = cte_sefaz(lambda s, ch: cte_soap(_com_data(cte_ev(ch)) if s == "evento" else cte_ret(ch)))
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        _, ficha = _ficha_pronta(env)
        r = FR.emitir_conhecimento(env, ficha.id, em=HOJE)
        FR.cancelar_conhecimento(env, ficha.id, "Frete lancado em duplicidade", em=HOJE)
        d = _emitido(env, r.chave)
        assert (d.situacao, d.data_cancelamento_origem, d.data_cancelamento) == ("cancelada", "retorno", INSTANTE)
        ev = env["fiscal.evento"].search(Filter.eq("chave", r.chave), limit=1)
        assert etree.QName(etree.fromstring(ev.xml.encode())).localname == "procEventoCTe"


def test_cte_sem_data_no_retorno_fica_estimada(make_env, monkeypatch, assinador):  # noqa: F811
    from .test_fiscal_cte import _ret as cte_ret, _ret_evento as cte_ev, _soap as cte_soap, sefaz as cte_sefaz

    soap, _ = cte_sefaz(lambda s, ch: cte_soap(cte_ev(ch) if s == "evento" else cte_ret(ch)))
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        _, ficha = _ficha_pronta(env)
        r = FR.emitir_conhecimento(env, ficha.id, em=HOJE)
        FR.cancelar_conhecimento(env, ficha.id, "Frete lancado em duplicidade", em=HOJE)
        d = _emitido(env, r.chave)
        assert d.situacao == "cancelada" and d.data_cancelamento_origem == "estimada" and d.data_cancelamento


def test_cte_dhregevento_sem_fuso_nao_grava(make_env, monkeypatch, assinador):  # noqa: F811
    from .test_fiscal_cte import _ret as cte_ret, _ret_evento as cte_ev, _soap as cte_soap, sefaz as cte_sefaz

    soap, _ = cte_sefaz(lambda s, ch: cte_soap(_com_data(cte_ev(ch), "2026-12-01T00:10:00") if s == "evento"
                                               else cte_ret(ch)))
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        _, ficha = _ficha_pronta(env)
        r = FR.emitir_conhecimento(env, ficha.id, em=HOJE)
        with pytest.raises(FR.FreteErro, match="sem fuso"):
            FR.cancelar_conhecimento(env, ficha.id, "Frete lancado em duplicidade", em=HOJE)
        assert _emitido(env, r.chave).situacao == "autorizada"
