"""Etapa 6a do plano contábil: data oficial do cancelamento (spec do Fiscal ``spec-data-cancelamento``, §8).

Relógio fixo, fuso ``America/Manaus``, SEFAZ e Sefin simuladas: nada é transmitido. Valores e chaves de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import httpx
import psycopg
import pytest
from lxml import etree

from mooduo import clock
from mooduo.addons.mooduo_fiscal_br import cancelamento as C
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal, ErroRejeicao
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.matriz import pacote_vigente
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap
from mooduo.addons.mooduo_fiscal_br.repositorio import InstanteSemFuso, RepositorioBanco, instante_cancelamento
from mooduo.orm import Filter

from .contabil_asserts import rodar_sql
from .test_fiscal_eventos import assinador  # noqa: F401

NS = B.NS
PASTA = Path(FS.__file__).parent
MIG = PASTA / "migrations" / "0008_data_cancelamento.sql"
REV = PASTA / "migrations_reverso" / "0008_reverso.sql"
CHAVE = "11261112345678000195550010000000011123456783"
AGORA = dt.datetime(2026, 12, 2, 15, 0, tzinfo=dt.timezone.utc)
XML_AUT = ('<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe><ide><dhEmi>2026-11-30T10:00:00-04:00'
           '</dhEmi></ide></infNFe></NFe></nfeProc>')
PROT_AUT = "111260000000001"


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")


@pytest.fixture(autouse=True)
def _relogio(monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: AGORA)


def _ret(cstat, dh="2026-12-01T00:10:00-03:00", motivo="Evento registrado e vinculado a NF-e"):
    dh_xml = f"<dhRegEvento>{dh}</dhRegEvento>" if dh else ""
    return (f'<retEnvEvento xmlns="{NS}" versao="1.00"><idLote>1</idLote><tpAmb>2</tpAmb><verAplic>SVRS1</verAplic>'
            f'<cOrgao>11</cOrgao><cStat>128</cStat><xMotivo>Lote de Evento Processado</xMotivo>'
            f'<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><verAplic>SVRS1</verAplic><cOrgao>11</cOrgao>'
            f'<cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo><chNFe>{CHAVE}</chNFe><tpEvento>110111</tpEvento>'
            f'<xEvento>Cancelamento</xEvento><nSeqEvento>1</nSeqEvento>{dh_xml}<nProt>911260000000009</nProt>'
            f'</infEvento></retEvento></retEnvEvento>')


def _sefaz(monkeypatch, assinador, corpo, chamadas=None):  # noqa: F811
    def h(req):
        if chamadas is not None:
            chamadas.append(req.url.path)
        return httpx.Response(200, text='<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>'
                                        f'<r>{corpo}</r></s:Body></s:Envelope>')

    sessao = httpx.Client(transport=httpx.MockTransport(h))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    monkeypatch.setattr(FS, "ClienteSoap", lambda s: ClienteSoap(s, dormir=lambda x: None))


def _nfe(env, *, situacao="autorizada", documento="nfe", chave=CHAVE, **extra):
    env.conn.execute("UPDATE core_company SET uf = 'RO' WHERE id = %s", (env.company_id,))
    vals = {"documento": documento, "chave": chave, "modelo": 65 if documento == "nfce" else 55, "ambiente": 2,
            "serie": 1, "numero": 1, "situacao": situacao, "protocolo": PROT_AUT, "cstat": 100,
            "xml_autorizado": XML_AUT, "data_documento": dt.date(2026, 11, 30)}
    vals.update(extra)
    return env["fiscal.emitido"].create(vals)


def _doc(env, doc):
    return env["fiscal.emitido"].browse([doc.id])


JUST = "Cancelamento por erro de digitacao"


# ------------------------------------------------------------------ 1. dhRegEvento do SVRS (-03:00), empresa em Manaus
def test_nfe_135_grava_instante_do_retorno_e_proc_evento_valido(make_env, monkeypatch, assinador):  # noqa: F811
    _sefaz(monkeypatch, assinador, _ret(135))
    with make_env("A") as env:
        doc = _nfe(env)
        assert FS.cancelar_documento(env, doc, JUST) == 135
        d = _doc(env, doc)
        assert d.situacao == "cancelada" and d.data_cancelamento_origem == "retorno"
        assert d.data_cancelamento == dt.datetime(2026, 12, 1, 3, 10, tzinfo=dt.timezone.utc)
        assert C.data_local(env, d) == dt.date(2026, 11, 30)                     # não os 10 primeiros caracteres
        assert d.protocolo == PROT_AUT                                          # 4: protocolo da autorização
        ev = env["fiscal.evento"].search(Filter.eq("chave", CHAVE), limit=1)
        assert ev.protocolo == "911260000000009"
        proc = etree.fromstring(ev.xml.encode())
        assert etree.QName(proc).localname == "procEventoNFe" and proc.xpath("//*[local-name()='retEvento']")
        p = pacote_vigente("nfe", dt.date(2026, 12, 1))
        pasta = Path(xsd._pasta_normalizada(str(p.pasta))) if p.normalizar_regex else p.pasta
        schema = etree.XMLSchema(etree.parse(str(pasta / "evento_cancelamento" / "procEventoCancNFe_v1.00.xsd")))
        assert schema.validate(proc), schema.error_log
        assert instante_cancelamento("nfe", ev.xml) == d.data_cancelamento      # I5


# ------------------------------------------------------------------ 2. caso (d) do plano
def test_dhregevento_de_manaus_fica_no_mesmo_dia(make_env, monkeypatch, assinador):  # noqa: F811
    _sefaz(monkeypatch, assinador, _ret(135, "2026-12-01T23:30:00-04:00"))
    with make_env("A") as env:
        doc = _nfe(env)
        FS.cancelar_documento(env, doc, JUST)
        assert C.data_local(env, _doc(env, doc)) == dt.date(2026, 12, 1)


# ------------------------------------------------------------------ 3. 155 aceito e fora do prazo
@pytest.mark.parametrize("cstat,fora", [(155, True), (135, False)])
def test_cstat_155_e_fora_do_prazo(make_env, monkeypatch, assinador, cstat, fora):  # noqa: F811
    _sefaz(monkeypatch, assinador, _ret(cstat, motivo="Cancelamento homologado fora de prazo"))
    with make_env("A") as env:
        doc = _nfe(env)
        FS.cancelar_documento(env, doc, JUST)
        d = _doc(env, doc)
        assert d.situacao == "cancelada" and d.fora_do_prazo is fora


def test_cstat_136_nao_conta_como_cancelamento(make_env, monkeypatch, assinador):  # noqa: F811
    _sefaz(monkeypatch, assinador, _ret(136, motivo="Evento registrado, mas nao vinculado a NF-e"))
    with make_env("A") as env:
        doc = _nfe(env)
        with pytest.raises(ErroRejeicao):
            FS.cancelar_documento(env, doc, JUST)
        d = _doc(env, doc)
        assert d.situacao == "autorizada" and d.data_cancelamento is None


# ------------------------------------------------------------------ 4. duplicidade 573/580
def test_duplicidade_grava_estimada_e_preserva_protocolo(make_env, monkeypatch, assinador):  # noqa: F811
    _sefaz(monkeypatch, assinador, _ret(573, motivo="Rejeicao: Duplicidade de evento"))
    with make_env("A") as env:
        doc = _nfe(env)
        FS.cancelar_documento(env, doc, JUST)
        d = _doc(env, doc)
        assert (d.situacao, d.data_cancelamento_origem, d.data_cancelamento) == ("cancelada", "estimada", AGORA)
        assert d.protocolo == PROT_AUT


# ------------------------------------------------------------------ 8. contingência baixada
def test_contingencia_nao_e_baixada_so_no_sistema(make_env, monkeypatch):
    """#205 prevalece: a contingência vai para a fila de cancelamento e nada é baixado só localmente (a origem
    local fica para o legado e o backfill)."""
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: (_ for _ in ()).throw(AssertionError("sem rede")))
    with make_env("A") as env:
        doc = _nfe(env, situacao="contingencia", documento="nfce", protocolo=None, xml_autorizado=None)
        FS.cancelar_documento(env, doc, JUST)
        d = _doc(env, doc)
        assert d.situacao == "contingencia" and not d.data_cancelamento and d.data_cancelamento_origem != "local"


# ------------------------------------------------------------------ 9. rejeição não grava
def test_rejeicao_501_nao_muda_nada(make_env, monkeypatch, assinador):  # noqa: F811
    _sefaz(monkeypatch, assinador, _ret(501, motivo="Rejeicao: Prazo de cancelamento superior ao previsto"))
    with make_env("A") as env:
        doc = _nfe(env)
        with pytest.raises(ErroRejeicao):
            FS.cancelar_documento(env, doc, JUST)
        d = _doc(env, doc)
        assert (d.situacao, d.data_cancelamento, d.data_cancelamento_origem) == ("autorizada", None, None)


# ------------------------------------------------------------------ 10. sem TZD
def test_dhregevento_sem_fuso_levanta_e_nao_grava(make_env, monkeypatch, assinador):  # noqa: F811
    _sefaz(monkeypatch, assinador, _ret(135, "2026-12-01T00:10:00"))
    with make_env("A") as env:
        doc = _nfe(env)
        with pytest.raises(ErroFiscal, match="sem fuso"):
            FS.cancelar_documento(env, doc, JUST)
        assert _doc(env, doc).situacao == "autorizada" and _doc(env, doc).data_cancelamento is None
    with pytest.raises(InstanteSemFuso):
        instante_cancelamento("nfe", _ret(135, "2026-12-01T00:10:00"))


def test_pedido_sozinho_nao_tem_instante():
    pedido = (f'<envEvento xmlns="{NS}" versao="1.00"><evento versao="1.00"><infEvento>'
              '<dhEvento>2026-11-30T23:09:50-04:00</dhEvento></infEvento></evento></envEvento>')
    assert instante_cancelamento("nfe", pedido) is None                         # o dhEvento nunca vale


# ------------------------------------------------------------------ 11. competência posterior
def test_competencia_posterior(make_env):
    with make_env("A") as env:
        a = _nfe(env, situacao="cancelada", chave="1" * 44,
                 data_cancelamento=dt.datetime(2026, 12, 1, 4, 30, tzinfo=dt.timezone.utc),
                 data_cancelamento_origem="retorno")                           # 01/12 00:30 em Manaus
        b = _nfe(env, situacao="cancelada", chave="2" * 44,
                 data_cancelamento=dt.datetime(2026, 12, 1, 3, 10, tzinfo=dt.timezone.utc),
                 data_cancelamento_origem="retorno")                           # 30/11 23:10 em Manaus
        assert _doc(env, a).competencia_posterior is True
        assert _doc(env, b).competencia_posterior is False


# ------------------------------------------------------------------ I4: a data não muda depois de gravada
def test_data_gravada_nao_muda(make_env, monkeypatch, assinador):  # noqa: F811
    _sefaz(monkeypatch, assinador, _ret(135))
    with make_env("A") as env:
        doc = _nfe(env)
        FS.cancelar_documento(env, doc, JUST)
        antes = _doc(env, doc).data_cancelamento
        RepositorioBanco(env, "nfe").gravar(CHAVE, situacao="cancelada", data_cancelamento=AGORA,
                                            data_cancelamento_origem="estimada")
        assert FS.cancelar_documento(env, _doc(env, doc), JUST) is None
        d = _doc(env, doc)
        assert (d.data_cancelamento, d.data_cancelamento_origem) == (antes, "retorno")


# ------------------------------------------------------------------ 13. constraints da 0008
@pytest.mark.parametrize("vals", [
    {"data_cancelamento_origem": "inventada", "data_cancelamento": AGORA},
    {"data_cancelamento": AGORA},
    {"data_cancelamento": dt.datetime(2026, 11, 28, 12, 0, tzinfo=dt.timezone.utc),
     "data_cancelamento_origem": "retorno"},
])
def test_constraints_da_data(make_env, vals):
    with make_env("A") as env:
        doc = _nfe(env)
        sets = ", ".join(f"{k} = %s" for k in vals)
        with pytest.raises(psycopg.errors.CheckViolation):
            with env.conn.transaction():
                env.conn.execute(f"UPDATE fiscal_emitido SET {sets} WHERE id = %s", (*vals.values(), doc.id))


# ------------------------------------------------------------------ 14. idempotente e reversível
COLS = ("SELECT column_name FROM information_schema.columns WHERE table_name = 'fiscal_emitido' "
        "AND column_name LIKE 'data_cancelamento%' ORDER BY 1")
CONS = "SELECT conname FROM pg_constraint WHERE conname LIKE 'fiscal_emitido_dcanc%' ORDER BY 1"


def test_0008_duas_vezes_e_reverso(make_env):
    with make_env("A") as env:
        rodar_sql(env.conn, MIG)
        rodar_sql(env.conn, MIG)
        assert [r[0] for r in env.conn.execute(COLS)] == ["data_cancelamento", "data_cancelamento_origem"]
        assert len(env.conn.execute(CONS).fetchall()) >= 3
        rodar_sql(env.conn, REV)
        assert env.conn.execute(COLS).fetchall() == [] and env.conn.execute(CONS).fetchall() == []
        assert not env.conn.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'fiscal_emitido_cancelamento'").fetchone()
