"""PDV: o computador é reconhecido por cookie e abre só o caixa dele (telas e ações)."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import uuid

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_pos_base import terminal as T
from mooduo.orm import Filter
from mooduo.web.app import app


def _entrar(c):
    """Entra como o administrador do ambiente de teste (a senha de demonstração mudou ao longo do projeto)."""
    for senha in ("mooduo", ADMIN_PASSWORD):
        c.post("/login", data={"login": "admin", "senha": senha})
        if c.get("/produtos", follow_redirects=False).status_code == 200:
            break
    return c


def _empresa_do_admin(make_env, conn, companies):
    row = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()
    return next(k for k, v in companies.items() if v == row[0])


def _limpar(make_env, chave, caixas):
    """Os testes de tela gravam de verdade (não há transação para desfazer): tira o que criaram."""
    with make_env(chave, rollback=False) as env:
        for cid in caixas:
            env.conn.execute("UPDATE fin_caixa SET terminal_id = NULL WHERE id = %s", (cid,))
        env.conn.execute("DELETE FROM pos_venda WHERE caixa_id = ANY(%s)", (caixas,))
        env.conn.execute("DELETE FROM fin_movimento_caixa WHERE sessao_id IN (SELECT id FROM fin_sessao_caixa WHERE caixa_id = ANY(%s))", (caixas,))
        env.conn.execute("DELETE FROM fin_sessao_caixa WHERE caixa_id = ANY(%s)", (caixas,))
        env.conn.execute("DELETE FROM pos_caixa_impressora WHERE caixa_id = ANY(%s)", (caixas,))
        env.conn.execute("DELETE FROM fin_caixa WHERE id = ANY(%s)", (caixas,))
        env.conn.execute("DELETE FROM pos_terminal WHERE nome LIKE 'WEB-%%' OR navegador LIKE '%%testclient%%' OR ultimo_ip = 'testclient'")


def test_cada_computador_abre_so_o_caixa_dele(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    ids = []
    try:
        with make_env(chave, rollback=False) as env:
            cx1 = env["fin.caixa"].create({"codigo": f"W{uuid.uuid4().hex[:5]}", "nome": "Caixa W1"})
            cx2 = env["fin.caixa"].create({"codigo": f"W{uuid.uuid4().hex[:5]}", "nome": "Caixa W2"})
            ids = [cx1.id, cx2.id]
        with TestClient(app) as a, TestClient(app) as b:
            _entrar(a), _entrar(b)
            r = a.get("/pdv")
            assert r.status_code == 200 and "Este computador" in r.text and T.COOKIE in a.cookies
            assert "HttpOnly" in r.headers["set-cookie"] and "SameSite=lax" in r.headers["set-cookie"]
            # o administrador liga este computador ao caixa 1
            r = a.post("/pdv/terminal/vincular-este", data={"caixa_id": str(cx1.id)}, follow_redirects=True)
            assert r.status_code == 200 and "Caixa W1" in r.text
            # o caixa 2 não abre aqui, nem a tela nem a ação
            r = a.get(f"/pdv/caixa/{cx2.id}", follow_redirects=True)
            assert "Este computador opera o Caixa W1" in r.text
            r = a.post("/pdv/abrir", data={"caixa_id": str(cx2.id), "fundo": "10,00"}, follow_redirects=True)
            assert "Este computador opera o Caixa W1" in r.text
            # o segundo computador se registra e não opera caixa nenhum
            r = b.get("/pdv")
            assert "não está vinculado a um caixa" in r.text and "Abrir caixa" not in r.text
            r = b.post("/pdv/abrir", data={"caixa_id": str(cx1.id), "fundo": "10,00"}, follow_redirects=True)
            assert "não está vinculado a um caixa" in r.text
            r = b.get(f"/pdv/caixa/{cx1.id}", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == "/pdv"
            with make_env(chave) as env:
                assert env["fin.sessao_caixa"].search_count(Filter.eq("caixa_id", cx1.id)) == 0
            # o computador certo abre o caixa dele e vende; o outro continua de fora
            r = a.post("/pdv/abrir", data={"caixa_id": str(cx1.id), "fundo": "10,00"}, follow_redirects=True)
            assert "aberto" in r.text
            assert a.get(f"/pdv/caixa/{cx1.id}").status_code == 200
            r = b.get(f"/pdv/caixa/{cx1.id}", follow_redirects=True)
            assert "não está vinculado a um caixa" in r.text
            r = b.get("/pdv/terminal/impressoras")
            assert r.status_code == 200 and r.json()["caixa"] is None
            # sem cookie nenhum (curl, outro navegador): pede registro
            with TestClient(app) as c:
                _entrar(c)
                r = c.get(f"/pdv/caixa/{cx1.id}", follow_redirects=True)
                assert "ainda não está registrado" in r.text
    finally:
        _limpar(make_env, chave, ids)


def test_administrador_gerencia_computadores_e_impressoras_pelas_telas(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    ids = []
    try:
        with make_env(chave, rollback=False) as env:
            cx = env["fin.caixa"].create({"codigo": f"W{uuid.uuid4().hex[:5]}", "nome": "Caixa W3", "serie_nfce": 41})
            ids = [cx.id]
            env["pos.caixa_impressora"].create({"caixa_id": cx.id, "tipo": "nfce", "impressora": "Elgin i9"})
        with TestClient(app) as a:
            _entrar(a)
            a.get("/pdv")                                              # registra este computador
            r = a.get("/pdv/terminais")
            assert r.status_code == 200 and "Computadores" in r.text and "este computador" in r.text
            with make_env(chave) as env:
                tid = T.achar_terminal(env, a.cookies.get(T.COOKIE)).id
            r = a.post(f"/pdv/terminais/{tid}/renomear", data={"nome": "WEB-balcão"}, follow_redirects=True)
            assert "WEB-balcão" in r.text
            r = a.post(f"/pdv/terminais/{tid}/vincular", data={"caixa_id": str(cx.id)}, follow_redirects=True)
            assert "Computador vinculado ao caixa" in r.text
            r = a.get("/pdv/terminal/impressoras")
            dados = r.json()
            assert dados["caixa"]["nome"] == "Caixa W3" and dados["caixa"]["serie_nfce"] == 41
            assert dados["impressoras"]["nfce"]["impressora"] == "Elgin i9"
            r = a.get(f"/pdv/caixas/{cx.id}")
            assert r.status_code == 200 and "Elgin i9" in r.text and "Série da NFC-e" in r.text
            assert a.get("/pdv/caixas").status_code == 200
            r = a.post(f"/pdv/caixas/{cx.id}/desvincular", data={}, follow_redirects=True)
            assert "desvinculado" in r.text
            r = a.post(f"/pdv/terminais/{tid}/bloquear", follow_redirects=True)
            assert "bloqueado" in r.text.lower()
            r = a.post(f"/pdv/terminais/{tid}/liberar", follow_redirects=True)
            assert "liberado" in r.text.lower()
    finally:
        _limpar(make_env, chave, ids)
