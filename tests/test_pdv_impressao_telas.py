"""Telas do PDV pedem a impressão certa depois de cada ação (abertura, sangria, suprimento, fechamento)."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from mooduo.web.app import app

from .test_pdv_caixas_web import _empresa_do_admin, _entrar, _limpar


def test_acoes_do_caixa_redirecionam_com_o_pedido_de_impressao(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    ids = []
    try:
        with make_env(chave, rollback=False) as env:
            cx = env["fin.caixa"].create({"codigo": f"W{uuid.uuid4().hex[:5]}", "nome": "Caixa Imp Telas"})
            ids = [cx.id]
        with TestClient(app) as a:
            _entrar(a)
            a.get("/pdv")
            r = a.post("/pdv/abrir", data={"caixa_id": str(cx.id), "fundo": "100,00"}, follow_redirects=False)
            assert r.status_code == 303 and "/pdv?imprimir=abertura:" in r.headers["location"], r.headers
            sid = r.headers["location"].split("abertura:")[1]
            assert a.get(f"/pdv/impressao/abertura/{sid}").json()["texto"].count("100,00") == 1
            r = a.post(f"/pdv/caixa/{cx.id}/suprimento", data={"valor": "20,00", "motivo": "troco extra"},
                       follow_redirects=False)
            assert f"/pdv/caixa/{cx.id}?imprimir=suprimento:" in r.headers["location"]
            r = a.post(f"/pdv/caixa/{cx.id}/sangria", data={"valor": "10,00", "motivo": "cofre"}, follow_redirects=False)
            assert f"/pdv/caixa/{cx.id}?imprimir=sangria:" in r.headers["location"]
            mid = r.headers["location"].split("sangria:")[1]
            assert "SANGRIA" in a.get(f"/pdv/impressao/sangria/{mid}").json()["texto"]
            t = a.get(f"/pdv/caixa/{cx.id}")
            assert "/static/pdv_impressao.js" in t.text
            f = a.get(f"/pdv/caixa/{cx.id}/fechamento")
            assert "data-leitura-x" in f.text and "/static/pdv_impressao.js" in f.text
            r = a.post(f"/pdv/caixa/{cx.id}/fechar", data={}, follow_redirects=False)
            assert r.headers["location"] == f"/pdv?imprimir=fechamento:{sid}"
            texto = a.get(f"/pdv/impressao/fechamento/{sid}").json()["texto"]
            assert "FECHAMENTO DE CAIXA" in texto and "Sangrias" in texto
    finally:
        _limpar(make_env, chave, ids)
