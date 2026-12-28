"""Fluxo OAuth do MCP sem dados reais nem chamadas a clientes externos."""
import re
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_mcp import conexoes as C
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W
from mooduo.web import mcp_oauth as O
from mooduo.web import mcp_web as M

BASE = O.ISSUER
PATH = "/mcp/oauth"
RECURSO = BASE + "/mcp"
CALLBACK = O.RETORNO_CHATGPT


def test_mcp_oauth_descoberta_e_cliente(monkeypatch):
    monkeypatch.setattr(M,"_JANELAS",{})
    with TestClient(W.app,base_url=BASE) as c:
        protegido = c.get(O.METADATA)
        assert protegido.status_code == 200
        assert protegido.json() == c.get("/.well-known/oauth-protected-resource").json()
        assert protegido.json()["resource"] == RECURSO
        auth = c.get("/.well-known/oauth-authorization-server").json()
        assert auth["issuer"] == protegido.json()["authorization_servers"][0]
        assert auth["code_challenge_methods_supported"] == ["S256"]
        assert auth["authorization_response_iss_parameter_supported"] is True
        assert "resource_metadata=" in c.post("/mcp",json={}).headers["www-authenticate"]
        for outro in ("https://example.test/cb",CALLBACK+"/",CALLBACK+"?alterado=1"):
            assert c.post(PATH+"/register",json={"redirect_uris":[outro]}).status_code == 400
        assert c.get("https://example.test"+O.METADATA).status_code == 404


def test_mcp_oauth_retorno_localhost_de_app_nativo(monkeypatch):
    monkeypatch.setattr(M,"_JANELAS",{})
    bons = ("http://localhost:54545/callback","http://127.0.0.1:61000/oauth/callback","http://[::1]:8123/cb")
    ruins = ("http://localhost/callback","http://localhost:80/callback","http://localhost:54545","http://localhost:54545/",
             "https://localhost:54545/callback","http://localhost:54545/callback?x=1","http://localhost:54545/cb#f",
             "http://user@localhost:54545/callback","http://localhost.evil.test:54545/callback",
             "http://127.0.0.2:54545/callback","http://0.0.0.0:54545/callback","http://localhost:99999/callback",
             "http://localhost:54545\\@evil.test/callback")
    with TestClient(W.app,base_url=BASE) as c:
        for url in bons:
            r = c.post(PATH+"/register",json={"redirect_uris":[url]})
            assert r.status_code == 201, url
            assert O._retorno(r.json()["client_id"]) == url
        for url in ruins:
            assert c.post(PATH+"/register",json={"redirect_uris":[url]}).status_code == 400, url
        assert O._retorno("x") is None


@pytest.mark.parametrize("base", [BASE, "https://homologacao.mooduo.com.br"])
def test_mcp_oauth_pkce_isolamento_revogacao(make_env,monkeypatch,base):
    monkeypatch.setattr(O,"ISSUER",base)
    recurso = base + "/mcp"
    monkeypatch.setattr(M,"_JANELAS",{})
    nome = "sintetico oauth "+uuid4().hex
    with make_env("A",rollback=False) as a:
        empresa = a.company_id
        existente = a.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                                   (empresa,C.MODULO)).fetchone()
        a.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=EXCLUDED.ativo""",(empresa,C.MODULO))
        produto = a["core.produto"].create({"nome":nome+" autorizado","sku":uuid4().hex}).id
    with make_env("B",rollback=False) as b:
        produto_b = b["core.produto"].create({"nome":nome+" outra empresa","sku":uuid4().hex}).id
        outra = b.company_id
    chave = None
    cliente_id = None
    try:
        with TestClient(W.app,base_url=base,follow_redirects=False) as browser, \
                TestClient(W.app,base_url=base,follow_redirects=False) as maquina:
            assert maquina.get(O.METADATA).json()["resource"] == recurso
            assert maquina.get("/.well-known/oauth-authorization-server").json()["issuer"] == base
            assert f'resource_metadata="{base}{O.METADATA}"' in maquina.post("/mcp",json={}).headers["www-authenticate"]
            registro = maquina.post(PATH+"/register",json={"redirect_uris":[CALLBACK]})
            assert registro.status_code == 201
            cliente_id = registro.json()["client_id"]
            verifier = "a"*55
            params = {"client_id":cliente_id,"redirect_uri":CALLBACK,"response_type":"code",
                      "scope":O.ESCOPO,"resource":recurso,"state":"correlacao",
                      "code_challenge":O._desafio(verifier),"code_challenge_method":"S256"}
            assert browser.get(PATH+"/authorize",params=params).status_code == 200
            browser.post("/login",data={"login":"admin","senha":ADMIN_PASSWORD})
            browser.post("/empresa",data={"company_id":str(empresa)})
            form = browser.get(PATH+"/authorize",params=params)
            assert form.status_code == 200 and "Autorizar leitura" in form.text
            rid = re.search(r'name="rid" value="([^"]+)"',form.text)[1]
            csrf = re.search(r'name="mcp_csrf" value="([^"]+)"',form.text)[1]
            post = {"rid":rid,"mcp_csrf":csrf,"decisao":"aceitar"}
            assert browser.post(PATH+"/consent",data={**post,"mcp_csrf":"incorreto"}).status_code == 403
            autorizado = browser.post(PATH+"/consent",data=post)
            assert autorizado.status_code == 303
            assert browser.post(PATH+"/consent",data=post).status_code == 400
            callback = urlsplit(autorizado.headers["location"])
            assert f"{callback.scheme}://{callback.netloc}{callback.path}" == CALLBACK
            q = parse_qs(callback.query)
            assert q["state"] == ["correlacao"] and q["iss"] == [base]
            troca = {"grant_type":"authorization_code","code":q["code"][0],"client_id":cliente_id,
                     "code_verifier":verifier,"redirect_uri":CALLBACK,"resource":recurso}
            assert maquina.post(PATH+"/token",data={**troca,"resource":base+"/outro"}).json()["error"]=="invalid_target"
            assert maquina.post(PATH+"/token",data={**troca,"code_verifier":"b"*55}).json()["error"]=="invalid_grant"
            resposta = maquina.post(PATH+"/token",data=troca)
            assert resposta.status_code == 200,resposta.text
            assert maquina.post(PATH+"/token",data=troca).json()["error"] == "invalid_grant"
            tokens = resposta.json()
            chave = tokens["access_token"]
            with make_env("A",rollback=False) as a:
                dados = a.conn.execute("""SELECT id,segredo_digest FROM mcp_conexao WHERE segredo_digest=%s""",
                                       (O._hash(chave),)).fetchone()
                assert dados[1] != chave
            args = {"jsonrpc":"2.0","method":"tools/call","id":1,
                    "params":{"name":"buscar_produtos","arguments":{"busca":nome}}}
            chamada = maquina.post("/mcp",json=args,headers={"Authorization":"Bearer "+chave})
            assert "autorizado" in chamada.text and "outra empresa" not in chamada.text
            assert maquina.post("https://example.test/mcp",json=args,
                                headers={"Authorization":"Bearer "+chave}).status_code == 404
            # Mesmo se o banco e a chave de sessão fossem copiados, token e
            # client_id originados neste domínio não valem no outro.
            diferente = "https://cliente.mooduo.com.br"
            with monkeypatch.context() as outro:
                outro.setattr(O,"ISSUER",diferente)
                assert O._retorno(cliente_id) is None
                assert maquina.get(base+O.METADATA).status_code == 404
                assert maquina.get(diferente+O.METADATA).json()["resource"] == diferente+"/mcp"
                assert maquina.post(diferente+"/mcp",json=args,
                                    headers={"Authorization":"Bearer "+chave}).status_code == 401
            troca2 = {"client_id":cliente_id,"grant_type":"refresh_token",
                      "refresh_token":tokens["refresh_token"],"resource":recurso}
            nova = maquina.post(PATH+"/token",data=troca2)
            assert nova.status_code == 200,nova.text
            assert maquina.post(PATH+"/token",data=troca2).json()["error"] == "invalid_grant"
            assert maquina.post("/mcp",json=args,headers={"Authorization":"Bearer "+chave}).status_code == 401
            nova_chave = nova.json()["access_token"]
            assert maquina.post(PATH+"/revoke",data={"client_id":cliente_id,"token":nova_chave}).status_code == 200
            assert maquina.post("/mcp",json=args,headers={"Authorization":"Bearer "+nova_chave}).status_code == 401
            seguinte = browser.get(PATH+"/authorize",params=params)
            post["rid"] = re.search(r'name="rid" value="([^"]+)"',seguinte.text)[1]
            browser.post("/empresa",data={"company_id":str(outra)})
            negado = browser.post(PATH+"/consent",data=post)
            assert parse_qs(urlsplit(negado.headers["location"]).query)["error"]==["access_denied"]
    finally:
        with make_env("A",rollback=False) as a:
            if cliente_id:
                a.conn.execute("DELETE FROM mcp_oauth_codigo WHERE company_id=%s AND cliente=%s",(empresa,cliente_id))
                a.conn.execute("""DELETE FROM mcp_conexao WHERE company_id=%s AND id IN
                    (SELECT conexao_id FROM mcp_oauth_renovacao WHERE company_id=%s AND cliente=%s)""",
                    (empresa,empresa,cliente_id))
            a["core.produto"].browse([produto]).archive()
            if existente is None:
                a.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s",(empresa,C.MODULO))
            else:
                a.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                               (existente[0],empresa,C.MODULO))
        with make_env("B",rollback=False) as b:
            b["core.produto"].browse([produto_b]).archive()


def test_mcp_anuncia_todos_os_escopos_e_nao_administrador_cai_para_leitura(monkeypatch):
    monkeypatch.setattr(M,"_JANELAS",{})
    with TestClient(W.app,base_url=BASE) as c:
        desafio = c.post("/mcp",json={}).headers["www-authenticate"]
        for escopo in O.ESCOPOS_PUBLICOS:
            assert escopo in desafio
        assert "mcp:read" in desafio and "mcp:write" in desafio
    completo = set(O.ESCOPOS_PUBLICOS)
    assert O._escopos_do_usuario(completo, True) == completo
    assert O._escopos_do_usuario(completo, False) == {O.ESCOPO, O.LEITURA}
    assert O._escopos_do_usuario({O.ESCOPO}, False) == {O.ESCOPO}
    assert O._escopos_do_usuario({O.ESCOPO, O.ESCRITA}, False) is None  # pedido explícito de escrita segue negado
    assert O._escopos_do_usuario({O.ESCOPO, O.ESCOPO_MODULOS}, False) is None
