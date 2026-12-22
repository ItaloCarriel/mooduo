"""Fiscal: a lista abre a ficha do documento emitido, com os dados da NF-e, o DANFE e o XML."""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_dfe import impressao
from tests.test_dfe import chave
from tests.test_dfe_ficha import proc_completa


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _limpar(conn, companies, chaves):
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        env.conn.execute("DELETE FROM fiscal_tentativa WHERE chave = ANY(%s)", (chaves,))
        env.conn.execute("DELETE FROM fiscal_emitido WHERE chave = ANY(%s)", (chaves,))


def test_lista_abre_a_ficha_com_danfe_xml_e_dados(web, conn, companies, monkeypatch):
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: b"%PDF-1.4 fake")
    ch = chave(81)
    xml = proc_completa(81).decode()
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        doc = env["fiscal.emitido"].create({
            "documento": "nfe", "chave": ch, "ambiente": 2, "serie": 1, "numero": 81,
            "situacao": "autorizada", "cstat": 100, "motivo": "Autorizado o uso da NF-e",
            "protocolo": "111222333", "xml_autorizado": xml, "pacote_xsd": "PL_010h",
            "criado_em": dt.datetime(2026, 11, 19, 15, tzinfo=dt.timezone.utc)})
        env["fiscal.tentativa"].create({
            "documento": "nfe", "chave": ch, "etapa": "autorizacao", "cstat": 100,
            "motivo": "Autorizado o uso da NF-e", "http": 1,
            "momento": dt.datetime(2026, 11, 19, 15, tzinfo=dt.timezone.utc)})
        rid = doc.id
    try:
        web.post("/login", data={"login": "ana", "senha": "mooduo"})
        lista = web.get("/fiscal?aba=documentos").text
        assert f'href="/fiscal/{rid}"' in lista and "o-badge-ok" in lista and "o-list" in lista
        assert "Autorizada" in lista and "Homologação" in lista and ch in lista
        ficha = web.get(f"/fiscal/{rid}")
        assert ficha.status_code == 200
        t = ficha.text
        for esperado in ("NF-e 1 / 81", "CLIENTE SA", "Racao 25kg", "23099090", "5102", "R$ 150,50",
                         "111222333", "o-ribbon-ok", "Autorizada", "Imprimir DANFE", "Baixar XML",
                         "Participantes", "Itens", "Totais", f'src="/fiscal/{rid}/danfe"',
                         "Comunicação: autorizacao", "Pedido 77", "homologação"):
            assert esperado in t, esperado
        pdf = web.get(f"/fiscal/{rid}/danfe")
        assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
        assert "inline" in pdf.headers["content-disposition"]
        assert "attachment" in web.get(f"/fiscal/{rid}/danfe?baixar=1").headers["content-disposition"]
        xml_resp = web.get(f"/fiscal/{rid}/xml")
        assert xml_resp.status_code == 200 and "infNFe" in xml_resp.text and ch in xml_resp.text
    finally:
        _limpar(conn, companies, [ch])


def test_documento_rejeitado_abre_sem_danfe(web, conn, companies):
    ch = "7" * 44
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        doc = env["fiscal.emitido"].create({
            "documento": "nfe", "chave": ch, "ambiente": 2, "serie": 1, "numero": 3,
            "situacao": "rejeitada", "cstat": 215, "motivo": "Falha no schema XML",
            "criado_em": dt.datetime(2026, 11, 19, 15, tzinfo=dt.timezone.utc)})
        rid = doc.id
    try:
        web.post("/login", data={"login": "ana", "senha": "mooduo"})
        t = web.get(f"/fiscal/{rid}").text
        assert "Rejeitada pela SEFAZ" in t and "215" in t and "Imprimir DANFE" not in t and "Comunicação" in t
        assert web.get(f"/fiscal/{rid}/danfe").status_code == 404
    finally:
        _limpar(conn, companies, [ch])
