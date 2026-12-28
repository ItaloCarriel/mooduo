"""Integração do contrato Chat via tela MCP, OAuth e RPC (PostgreSQL, dados sintéticos)."""
import json
import re
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_mcp import chat_mcp as T, conexoes as C, registro as R
from mooduo.addons.mooduo_mensagens import canais as CH
from mooduo.orm import AccessError, Environment
from mooduo.web import app as W
from mooduo.web import mcp_oauth as O, mcp_web as M
from tests.msg_helpers import como
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp

BUSCA = R.nome_da(T.MODELO, "search")
LEITURA = R.nome_da(T.MODELO, "read")
ENVIO = R.nome_da(T.MODELO, "create")


def _csrf(html):
    return re.search(r'name="mcp_csrf" value="([^"]+)"', html)[1]


def _autenticar(browser, api, cliente, escrita):
    verifier = uuid4().hex * 2
    req = {"client_id": cliente, "redirect_uri": O.RETORNO_CHATGPT, "response_type": "code",
           "scope": f"{O.ESCOPO} {O.LEITURA} {O.ESCRITA}", "resource": O.ISSUER + "/mcp",
           "state": uuid4().hex, "code_challenge": O._desafio(verifier), "code_challenge_method": "S256"}
    pag = browser.get(O.PREFIXO + "/authorize", params=req)
    assert pag.status_code == 200
    dados = {"rid": re.search(r'name="rid" value="([^"]+)"', pag.text)[1],
             "mcp_csrf": _csrf(pag.text), "decisao": "aceitar"}
    if escrita:
        dados["escrita"] = "1"
    consent = browser.post(O.PREFIXO + "/consent", data=dados)
    codigo = parse_qs(urlsplit(consent.headers["location"]).query)["code"][0]
    token = api.post(O.PREFIXO + "/token", data={
        "grant_type": "authorization_code", "code": codigo, "client_id": cliente,
        "code_verifier": verifier, "redirect_uri": O.RETORNO_CHATGPT, "resource": O.ISSUER + "/mcp"})
    assert token.status_code == 200, token.text
    return token.json()


def _rpc(api, token, method, params=None):
    return api.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                    headers={"Authorization": "Bearer " + token})


def _nomes(api, token):
    return {t["name"] for t in _rpc(api, token, "tools/list").json()["result"]["tools"]}


def _call(api, token, name, args, *, erro=False):
    r = _rpc(api, token, "tools/call", {"name": name, "arguments": args}).json()
    if erro:
        assert "error" in r
        return None
    assert "error" not in r, r
    return json.loads(r["result"]["content"][0]["text"])


def test_painel_oauth_chat_permissoes_entrega_interna(empresa_isolada, monkeypatch):  # noqa: F811
    garantir_modulo_mcp()
    monkeypatch.setattr(M, "_JANELAS", {})
    qa = empresa_isolada
    with _admin() as conn:
        conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (qa.user_id,))
    with env_commit(qa.id) as sys:
        for modulo in (C.MODULO, T.MODULO):
            sys.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
                ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (qa.id, modulo))
        # Canal público sem integrante não deve ser descoberto nem lido pelo MCP.
        secreto = CH.criar_canal(sys, "Canal sem membro QA").id
        env = como(sys, qa.user_id)
        canal = CH.criar_canal(env, "Canal MCP QA", privado=False).id
        CH.postar(env, canal, "conteúdo sintético não autorizado inicialmente")
        antigo = C.emitir(env, "Chave manual QA", qa.user_id, 7)
    opts = {"base_url": O.ISSUER, "follow_redirects": False}
    with TestClient(W.app, **opts) as browser, TestClient(W.app, **opts) as api:
        assert browser.post("/login", data={"login": qa.login, "senha": qa.senha}).status_code == 303
        browser.post("/empresa", data={"company_id": str(qa.id)})
        pag = browser.get("/integracoes/mcp/servidor")
        assert pag.status_code == 200
        assert 'value="mooduo_mensagens"' in pag.text
        gerador = {"modulo": T.MODULO, "modo": "leitura", "mcp_csrf": _csrf(pag.text)}
        assert browser.post("/integracoes/mcp/servidor/gerar-ferramentas", data=gerador).status_code == 303
        cliente = api.post(O.PREFIXO + "/register", json={"redirect_uris": [O.RETORNO_CHATGPT]}).json()["client_id"]
        tok = _autenticar(browser, api, cliente, False)["access_token"]
        assert {BUSCA, LEITURA} <= _nomes(api, tok) and ENVIO not in _nomes(api, tok)
        resultados = _call(api, tok, BUSCA, {})["registros"]
        assert str(canal) in {r["id"] for r in resultados}
        assert str(secreto) not in {r["id"] for r in resultados}
        assert "corpo" not in _call(api, tok, LEITURA, {"id": str(canal)})["mensagens"][0]
        for cid in (secreto, uuid4()):
            _call(api, tok, LEITURA, {"id": str(cid)}, erro=True)
        assert browser.post("/integracoes/mcp/servidor/gerar-ferramentas",
                            data={**gerador, "modo": "todas"}).status_code == 303
        assert ENVIO not in _nomes(api, tok)
        assert not ({BUSCA, LEITURA, ENVIO} & _nomes(api, antigo))
        with env_commit(qa.id) as sys:
            env = como(sys, qa.user_id)
            f = R.ferramenta(env, LEITURA)
            R.salvar(env, f["id"], True, 30, {"nome": (True, False), "corpo": (True, False)}, {qa.user_id})
        # A conexão antiga não ganha o conteúdo consentido apenas depois da sua criação.
        assert LEITURA not in _nomes(api, tok)
        _call(api, tok, LEITURA, {"id": str(canal)}, erro=True)
        cred = _autenticar(browser, api, cliente, True)
        novo = cred["access_token"]
        assert {BUSCA, LEITURA, ENVIO} <= _nomes(api, novo)
        assert "conteúdo sintético" in _call(api, novo, LEITURA, {"id": str(canal)})["mensagens"][0]["corpo"]
        args = {"id": str(canal), "corpo": "mensagem puramente interna QA", "nonce": str(uuid4())}
        r = _call(api, novo, ENVIO, args)
        assert not r["repetido"]
        assert _call(api, novo, ENVIO, args) == {**r, "repetido": True}
        _call(api, novo, ENVIO, {**args, "corpo": "Outro texto"}, erro=True)
        _call(api, novo, ENVIO, {**args, "id": str(secreto), "nonce": str(uuid4())}, erro=True)
        with env_commit(qa.id) as sys:
            row = sys.conn.execute("""SELECT tipo,interno,corpo FROM msg_mensagem
                                     WHERE company_id=%s AND id=%s""", (qa.id, r["id"])).fetchone()
            assert row == ("chat", True, args["corpo"])
            assert sys.conn.execute("SELECT count(*) FROM mcp_chat_envio WHERE company_id=%s", (qa.id,)).fetchone()[0] == 1
            env = como(sys, qa.user_id)
            CH.sair(env, canal)
        _call(api, novo, ENVIO, args, erro=True)
        _call(api, novo, LEITURA, {"id": str(canal)}, erro=True)
        assert api.post(O.PREFIXO + "/revoke", data={"client_id": cliente, "token": novo}).status_code == 200
        assert _rpc(api, novo, "tools/list").status_code == 401


def test_isolamento_real_entre_empresas_chat(make_env):
    garantir_modulo_mcp()
    with make_env("B") as b:
        empresa_b = b.company_id
    with make_env("A") as a:
        uid = a.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        env_b = Environment(a.conn, user_id=uid, company_id=empresa_b, company_ids=[empresa_b],
                            node_id=a.node_id, node_tag=a.node_tag)
        env_b.apply_db_context()
        canal_b = CH.criar_canal(env_b, "Canal estrangeiro QA " + uuid4().hex, privado=True).id
        # O canal existe na mesma transação, mas a empresa MCP é A.
        assert env_b["msg.canal"].browse([canal_b])
        env_a = Environment(a.conn, user_id=uid, company_id=a.company_id, company_ids=[a.company_id, empresa_b],
                            node_id=a.node_id, node_tag=a.node_tag)
        env_a.apply_db_context()
        with pytest.raises(AccessError):
            T._canal(env_a, canal_b)
