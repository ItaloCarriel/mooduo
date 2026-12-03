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
        env.conn.execute("DELETE FROM pos_terminal WHERE nome LIKE 'WEB-%%' OR nome LIKE 'Computador do Caixa W%%' OR navegador LIKE '%%testclient%%' OR ultimo_ip = 'testclient' OR navegador = 'navegador em computador'")


def _terminais_da_empresa(make_env, chave):
    with make_env(chave) as env:
        return env["pos.terminal"].search_count(Filter.eq("company_id", env.company_id))


def test_visitar_o_pdv_nao_cadastra_computador_e_o_vinculo_sai_do_cadastro_do_caixa(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    ids = []
    try:
        with make_env(chave, rollback=False) as env:
            cx = env["fin.caixa"].create({"codigo": f"W{uuid.uuid4().hex[:5]}", "nome": "Caixa W0"})
            ids = [cx.id]
        antes = _terminais_da_empresa(make_env, chave)
        with TestClient(app) as c:
            _entrar(c)
            for _ in range(5):                                         # cinco visitas, nenhum computador novo
                r = c.get("/pdv")
                assert r.status_code == 200 and T.COOKIE not in c.cookies
            assert c.get("/pdv/terminal/impressoras").status_code == 200
        assert _terminais_da_empresa(make_env, chave) == antes
    finally:
        _limpar(make_env, chave, ids)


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
            # o administrador, no computador do caixa 1, abre o cadastro e clica em Vincular este computador
            r = a.get(f"/pdv/caixas/{cx1.id}")
            assert r.status_code == 200 and "Vincular este computador" in r.text and "Computador do caixa" in r.text
            r = a.post(f"/pdv/caixas/{cx1.id}/vincular-computador", follow_redirects=True)
            assert r.status_code == 200 and "agora opera o Caixa W1" in r.text and T.COOKIE in a.cookies
            assert "Buscar dados deste computador" in r.text and "Desvincular computador" in r.text
            r = a.get("/pdv")
            assert "Este computador opera o" in r.text or "Caixa W1" in r.text
            # o caixa 2 não abre aqui, nem a tela nem a ação
            r = a.get(f"/pdv/caixa/{cx2.id}", follow_redirects=True)
            assert "Este computador opera o Caixa W1" in r.text
            r = a.post("/pdv/abrir", data={"caixa_id": str(cx2.id), "fundo": "10,00"}, follow_redirects=True)
            assert "Este computador opera o Caixa W1" in r.text
            # o segundo computador nunca foi vinculado: não opera caixa nenhum e não vira cadastro
            antes = _terminais_da_empresa(make_env, chave)
            r = b.get("/pdv")
            assert "não está vinculado a um caixa" in r.text and "Abrir caixa" not in r.text
            r = b.post("/pdv/abrir", data={"caixa_id": str(cx1.id), "fundo": "10,00"}, follow_redirects=True)
            assert "ainda não está registrado" in r.text
            r = b.get(f"/pdv/caixa/{cx1.id}", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == "/pdv"
            assert _terminais_da_empresa(make_env, chave) == antes
            with make_env(chave) as env:
                assert env["fin.sessao_caixa"].search_count(Filter.eq("caixa_id", cx1.id)) == 0
            # o computador certo abre o caixa dele e vende; o outro continua de fora
            r = a.post("/pdv/abrir", data={"caixa_id": str(cx1.id), "fundo": "10,00"}, follow_redirects=True)
            assert "aberto" in r.text
            assert a.get(f"/pdv/caixa/{cx1.id}").status_code == 200
            r = b.get(f"/pdv/caixa/{cx1.id}", follow_redirects=True)
            assert "ainda não está registrado" in r.text
            r = b.get("/pdv/terminal/impressoras")
            assert r.status_code == 200 and r.json()["caixa"] is None
    finally:
        _limpar(make_env, chave, ids)


def test_botao_guarda_os_dados_do_computador_no_caixa_e_o_formulario_mostra(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    ids = []
    try:
        with make_env(chave, rollback=False) as env:
            cx = env["fin.caixa"].create({"codigo": f"W{uuid.uuid4().hex[:5]}", "nome": "Caixa W5"})
            ids = [cx.id]
        with TestClient(app) as a:
            _entrar(a)
            r = a.post(f"/pdv/caixas/{cx.id}/vincular-computador", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/pdv/caixas/{cx.id}"
            assert "HttpOnly" in r.headers["set-cookie"]
            token = a.cookies.get(T.COOKIE)
            with make_env(chave) as env:
                caixa = env["fin.caixa"].browse([cx.id])
                terminal = env["pos.terminal"].browse([caixa.terminal_id])
                assert terminal.token_hash == T.hash_token(token) and terminal.estado == "ativo"
                assert caixa.identificador_dispositivo == T.impressao_digital(token)
                assert caixa.nome_computador and caixa.ip_local
                ip = caixa.ip_local
            r = a.get(f"/pdv/caixas/{cx.id}")
            assert ip in r.text and T.impressao_digital(token) in r.text
            assert "O IP deve ser fixo" in r.text and "Para vincular, abra este caixa" not in r.text
            # de novo no mesmo computador: atualiza, não cria outro
            n = _terminais_da_empresa(make_env, chave)
            a.post(f"/pdv/caixas/{cx.id}/vincular-computador", follow_redirects=True)
            assert _terminais_da_empresa(make_env, chave) == n
            r = a.post(f"/pdv/caixas/{cx.id}/desvincular-computador", follow_redirects=True)
            assert "desvinculado" in r.text and "Vincular este computador" in r.text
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
            for _ in range(3):                                         # computadores que só visitaram o PDV
                T.registrar_terminal(env, T.novo_token(), "testclient", "testclient")
        with TestClient(app) as a:
            _entrar(a)
            a.post(f"/pdv/caixas/{cx.id}/vincular-computador")
            r = a.get("/pdv/terminais")
            assert r.status_code == 200 and "Computadores" in r.text and "este computador" in r.text
            assert "Vincular este computador" in r.text and 'name="caixa_id"' not in r.text   # a tela não vincula mais
            assert "computador(es) só visitaram o PDV" in r.text
            with make_env(chave) as env:
                tid = T.achar_terminal(env, a.cookies.get(T.COOKIE)).id
            r = a.post(f"/pdv/terminais/{tid}/renomear", data={"nome": "WEB-balcão"}, follow_redirects=True)
            assert "WEB-balcão" in r.text
            r = a.get("/pdv/terminal/impressoras")
            dados = r.json()
            assert dados["caixa"]["nome"] == "Caixa W3" and dados["caixa"]["serie_nfce"] == 41
            assert dados["impressoras"]["nfce"]["impressora"] == "Elgin i9"
            r = a.get(f"/pdv/caixas/{cx.id}")
            assert r.status_code == 200 and "Elgin i9" in r.text and "Série da NFC-e" in r.text
            assert a.get("/pdv/caixas").status_code == 200
            r = a.post("/pdv/terminais/arquivar-pendentes", follow_redirects=True)
            assert "saíram da lista" in r.text and "só visitaram o PDV" not in r.text
            with make_env(chave) as env:                               # arquivado não é apagado
                assert env["pos.terminal"].search_count(Filter.eq("ativo", False)) >= 3
            r = a.post(f"/pdv/caixas/{cx.id}/desvincular", data={}, follow_redirects=True)
            assert "desvinculado" in r.text
            r = a.post(f"/pdv/terminais/{tid}/bloquear", follow_redirects=True)
            assert "bloqueado" in r.text.lower()
            r = a.post(f"/pdv/terminais/{tid}/liberar", follow_redirects=True)
            assert "liberado" in r.text.lower()
    finally:
        _limpar(make_env, chave, ids)
