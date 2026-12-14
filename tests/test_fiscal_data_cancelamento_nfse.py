"""Etapa 6a: data oficial do cancelamento na NFS-e Nacional e no ADN (spec do Fiscal §4, critério 6 do §8).

Sefin e ADN simulados: nada é transmitido. Valores e chaves de EXEMPLO."""

from __future__ import annotations

import datetime as dt
import json

import httpx
import pytest

from mooduo.addons.mooduo_fiscal_br import nfse_distribuicao as ND
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
from mooduo.orm import Filter

from .test_fiscal_faturamento import _fatura_com_servico
from .test_fiscal_nfse import CHAVE, assinador  # noqa: F401
from .test_nfse_distribuicao import _item, _preparar, _xml
from .test_nfse_regime_cancelamento import _cfg, _nfse_autorizada

NS = "http://www.sped.fazenda.gov.br/nfse"
DH_SEFIN = "2026-12-02T10:00:05-04:00"
INSTANTE = dt.datetime(2026, 12, 2, 14, 0, 5, tzinfo=dt.timezone.utc)


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfse_nacional"):
        pytest.skip("XSD oficiais da NFS-e Nacional não instalados")


def _evento(chave: str, dh: str) -> bytes:
    return (f'<evento xmlns="{NS}" versao="1.01"><infEvento Id="EVT{chave}101101001"><verAplic>SefinNac</verAplic>'
            f'<ambGer>2</ambGer><nSeqEvento>1</nSeqEvento><dhProc>{dh}</dhProc><nDFe>1</nDFe></infEvento></evento>'
            ).encode()


def _sefin(monkeypatch, assinador, dh=DH_SEFIN):  # noqa: F811
    def h(req):
        assert b"101101" in T.descompactar(json.loads(req.content)["pedidoRegistroEventoXmlGZipB64"])
        return httpx.Response(201, json={"eventoXmlGZipB64": T.compactar(_evento(CHAVE, dh))})

    sessao = httpx.Client(transport=httpx.MockTransport(h))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))


def _doc(env, doc):
    return env["fiscal.emitido"].browse([doc.id])


def test_nfse_201_grava_dhproc_e_o_adn_depois_nao_sobrescreve(make_env, monkeypatch, assinador):  # noqa: F811
    _sefin(monkeypatch, assinador)
    _cfg(monkeypatch)
    with make_env("A") as env:
        _ped, fat = _fatura_com_servico(env)
        doc = _nfse_autorizada(env, fat)
        assert FS.cancelar_documento(env, doc, "Servico lancado em duplicidade", cod_motivo="1") == "101101"
        d = _doc(env, doc)
        assert (d.situacao, d.data_cancelamento_origem, d.data_cancelamento) == ("cancelada", "retorno", INSTANTE)
        # o evento CANCELAMENTO chega depois pelo ADN, com outro dhProc: a data gravada não muda (I4)
        _preparar(env, monkeypatch, [_item(9, CHAVE, "EVENTO", _evento(CHAVE, "2026-12-03T08:00:00-04:00"),
                                           evento="CANCELAMENTO")])
        ND.importar(env)
        d = _doc(env, doc)
        assert (d.data_cancelamento, d.data_cancelamento_origem) == (INSTANTE, "retorno")
        assert env["fiscal.evento"].search(Filter.eq("tp_evento", "CANCELAMENTO"), limit=1)


def test_nota_do_adn_cancelada_la_recebe_o_dhproc(make_env, monkeypatch):
    with make_env("A") as env:
        cnpj = "".join(ch for ch in env.company.cnpj if ch.isalnum())
        c1 = "A" * 50
        _preparar(env, monkeypatch, [_item(5, c1, "NFSE", _xml(c1, cnpj)),
                                     _item(6, c1, "EVENTO", _evento(c1, DH_SEFIN), evento="CANCELAMENTO")])
        assert ND.importar(env).canceladas == 1
        nota = env["fiscal.emitido"].search(Filter.and_(Filter.eq("documento", "nfse_nacional"), Filter.eq("chave", c1)),
                                            limit=1)
        assert (nota.situacao, nota.data_cancelamento_origem, nota.data_cancelamento) == ("cancelada", "retorno", INSTANTE)


def test_nfse_dhproc_sem_fuso_nao_grava(make_env, monkeypatch, assinador):  # noqa: F811
    _sefin(monkeypatch, assinador, dh="2026-12-02T10:00:05")
    _cfg(monkeypatch)
    with make_env("A") as env:
        _ped, fat = _fatura_com_servico(env)
        doc = _nfse_autorizada(env, fat)
        with pytest.raises(ErroFiscal, match="sem fuso"):
            FS.cancelar_documento(env, doc, "Servico lancado em duplicidade", cod_motivo="1")
        assert _doc(env, doc).situacao == "autorizada" and _doc(env, doc).data_cancelamento is None


def test_rejeicao_http_4xx_nao_grava(make_env, monkeypatch, assinador):  # noqa: F811
    sessao = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(
        400, json={"erros": [{"codigo": "E0822", "descricao": "Prazo de cancelamento expirado"}]})))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    with make_env("A") as env:
        _ped, fat = _fatura_com_servico(env)
        doc = _nfse_autorizada(env, fat)
        with pytest.raises(Exception):  # noqa: B017 — ErroRejeicao
            FS.cancelar_documento(env, doc, "Servico nao foi prestado ao cliente", cod_motivo="2")
        d = _doc(env, doc)
        assert (d.situacao, d.data_cancelamento, d.data_cancelamento_origem) == ("autorizada", None, None)
