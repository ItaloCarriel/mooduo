"""Public MCP endpoint: explicit key grants, per-company datasets, no private fields."""
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_mcp import catalogo as K, conexoes as C, consultas as Q
from mooduo.modules.manifest import load_manifests
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W
from mooduo.web import mcp_oauth as O, mcp_web as M
from tests.test_mooduo_mcp_catalogo import _formulario, _rpc


def test_modulos_com_campos_revisados(make_env, monkeypatch):
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    with make_env("A") as env:
        definidas = Q.definidas(env)
        assert set(Q.VIEWS) <= definidas
        assert {"mooduo_mcp", "mooduo_studio", "mooduo_sync_receptor"} <= definidas
        # mooduo_ponto fica fora do MCP de propósito: a marcação guarda foto e GPS do funcionário e precisa de revisão própria
        # Exclusão expressa e unitária: não descartar da revisão por categoria/manifesto.
        assert Q.MODULOS_PRIVADOS == {"mooduo_rtc_cbs"}
        assert not (Q.MODULOS_PRIVADOS & set(Q.TODAS_VISOES))
        assert set(load_manifests(Path(W.__file__).resolve().parents[1] / "addons")) <= set(Q.TODAS_VISOES) | {"mooduo_catalogo", "mooduo_ponto"} | Q.MODULOS_PRIVADOS


def test_cbs_privada_nao_gera_nem_libera_ferramentas(make_env, monkeypatch):
    from psycopg.errors import CheckViolation

    from mooduo.addons.mooduo_mcp import escrita as E, registro as R

    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    modulo = "mooduo_rtc_cbs"
    with make_env("A") as env:
        assert env.conn.execute("SELECT state FROM mooduo_module_state WHERE name=%s", (modulo,)).fetchone() == ("installed",)
        assert modulo not in Q.definidas(env)
        assert modulo not in {v[0] for v in Q.TOOLS.values()}
        assert modulo not in K.REGISTRO_MODULOS
        assert not K.aceita_escrita(modulo)
        assert not R.gera(modulo)
        assert all(c.modulo != modulo for c in R.CONTRATOS.values())
        assert all(c.modulo != modulo for c in E.CADASTROS.values())
        assert modulo not in {m[0] for m in K.modulos_geraveis(env)}
        for modo in K.MODOS:
            with pytest.raises(ValueError, match="Selecione um módulo disponível"):
                K.gerar(env, modulo, modo)
        uid = env.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
                ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (env.company_id, C.MODULO))
        # Um grant antigo/manualmente injetado também não cria ferramentas.
        env.conn.execute("""INSERT INTO mcp_modulo_ferramentas(company_id,modulo,modo,alterado_por)
                VALUES (%s,%s,'todas',%s) ON CONFLICT (company_id,modulo) DO UPDATE SET modo='todas'""",
                         (env.company_id, modulo, uid))
        # A escrita fora da lista explícita já é impossível no banco. Preserve
        # a CHECK nativa e isole a tentativa em savepoint para testar também
        # o grant de leitura indevido que ainda é representável na tabela.
        with pytest.raises(CheckViolation, match="mcp_conexao_escrita_limite"):
            with env.conn.transaction():
                C.emitir(env, "Conexão sintética CBS", uid, 7,
                         modulos_leitura=[modulo], modulos_escrita=[modulo], registro=True)
        token = C.emitir(env, "Conexão sintética CBS", uid, 7,
                         modulos_leitura=[modulo], registro=True)
        conexao = C.autenticar(env, token)[0]
        assert modulo not in K.modulos_consulta_ativos(env)
        assert Q.liberadas(env, conexao) == {}
        assert E.liberadas(env, conexao) == {}


def test_gerar_clientes_e_usar_so_na_chave_explicita(make_env, monkeypatch):
    monkeypatch.setattr(M, "_JANELAS", {})
    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    mod = "mooduo_clientes"
    busca = "Cliente MCP " + uuid4().hex
    with make_env("B", rollback=False) as b:
        estrangeiro = b["core.parceiro"].create({"nome": busca, "email": "segredo@invalid.test"}).id
    with make_env("A", rollback=False) as a:
        empresa = a.company_id
        pid = a["core.parceiro"].create({"nome": busca, "email": "privado@invalid.test"}).id
        uid = a.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        anterior = a.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                                 (empresa, C.MODULO)).fetchone()
        a.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""",(empresa,C.MODULO))
        antiga = C.emitir(a, "Chave anterior", uid, 7)
    try:
        with TestClient(W.app, follow_redirects=False) as client:
            client.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            client.post("/empresa", data={"company_id": str(empresa)})
            url = M.BASE + "/servidor"
            pagina = client.get(url)
            assert 'value="mooduo_clientes">' in pagina.text
            d = {"modulo":mod, "modo":"todas", "mcp_csrf":_formulario(pagina.text)}
            assert '"mooduo_clientes"' in pagina.text.split("escritaOk = ")[1].split(";")[0]  # Clientes tem escrita direta
            so_leitura = next(m for m in re.findall(r'<option value="(mooduo_[^"]+)">', pagina.text)
                              if not K.aceita_escrita(m))
            assert so_leitura not in pagina.text.split("escritaOk = ")[1].split(";")[0]
            recusa = client.post(url+"/gerar-ferramentas", data={**d, "modulo": so_leitura})
            assert recusa.status_code == 400
            assert "só oferece buscar e ler" in recusa.text and 'data-dialog-open="mcp-gerar-ferramentas"' in recusa.text
            assert client.post(url+"/gerar-ferramentas", data={**d, "modo":"leitura"}).status_code == 303
            diag = {**d, "modulo": C.MODULO, "modo": "leitura"}
            assert client.post(url+"/gerar-ferramentas", data=diag).status_code == 303
            form = client.get(M.BASE + "/novo")
            assert 'value="mooduo_clientes"' in form.text
            keypage = client.post(M.BASE, data={"nome":"Busca autorizada", "usuario":str(uid), "validade":7,
                                                "consultas":[mod, C.MODULO], "mcp_csrf":_formulario(form.text)})
            token = re.search(r'value="(mooduo_mcp\.[^"]+)"', keypage.text)[1]
            assert {x["name"] for x in _rpc(client,token,"tools/list")["result"]["tools"]} == {
                "buscar_produtos","buscar_clientes","ler_clientes","buscar_conexao_mcp","ler_conexao_mcp"
            }
            assert [x["name"] for x in _rpc(client,antiga,"tools/list")["result"]["tools"]] == ["buscar_produtos"]
            diag = _rpc(client,token,"tools/call",{"name":"buscar_conexao_mcp"})
            dados = json.loads(diag["result"]["content"][0]["text"])
            assert dados["quantidade"] == 1
            assert set(dados["registros"][0]) == {"id","criado_em","expira_em"}
            with make_env("A") as a:
                from mooduo.orm.env import Environment

                leitor = Environment(a.conn, user_id=uuid4(), company_id=a.company_id, company_ids=[a.company_id])
                assert not Q.liberadas(leitor, dados["registros"][0]["id"]).keys() & {
                    "buscar_conexao_mcp", "ler_conexao_mcp"
                }
            for nome,args,total in [("buscar_clientes", {"busca":busca}, 1),
                                     ("ler_clientes", {"id":str(pid)}, 1),
                                     ("ler_clientes", {"id":str(estrangeiro)}, 0)]:
                r = _rpc(client,token,"tools/call",{"name":nome,"arguments":args})
                data = json.loads(r["result"]["content"][0]["text"])
                assert data["quantidade"] == total
                if total:
                    assert set(data["registros"][0]) == {"id","nome","ativo"}
            for chave,args in [(antiga,{"id":str(pid)}), (token,{"id":str(pid),"campos":["email"]})]:
                assert "error" in _rpc(client,chave,"tools/call",{"name":"ler_clientes","arguments":args})

        with TestClient(W.app, base_url=O.ISSUER, follow_redirects=False) as oauth:
            oauth.post("/login", data={"login":"admin","senha":ADMIN_PASSWORD})
            oauth.post("/empresa", data={"company_id":str(empresa)})
            cid = oauth.post(O.PREFIXO+"/register",json={"redirect_uris":[O.RETORNO_CHATGPT]}).json()["client_id"]
            verifier = "g"*55
            params = {"client_id":cid,"redirect_uri":O.RETORNO_CHATGPT,"response_type":"code",
                      "scope":O.ESCOPO+" "+O.ESCOPO_MODULOS,"resource":O.ISSUER+"/mcp","state":"mods-sinteticos",
                      "code_challenge":O._desafio(verifier),"code_challenge_method":"S256"}
            checkout = oauth.get(O.PREFIXO+"/authorize", params=params)
            # consentimento de produção: as consultas geradas na empresa entram pela leitura (sem caixa por módulo)
            assert checkout.status_code == 200 and "Autorizar leitura" in checkout.text
            consent = {"mcp_csrf":_formulario(checkout.text),"rid":re.search(r'name="rid" value="([^"]+)"',checkout.text)[1],
                       "decisao":"aceitar"}
            redirect = oauth.post(O.PREFIXO+"/consent", data=consent)
            code = parse_qs(urlsplit(redirect.headers["location"]).query)["code"][0]
            autenticado = oauth.post(O.PREFIXO+"/token",data={"grant_type":"authorization_code","code":code,"client_id":cid,
                    "code_verifier":verifier,"redirect_uri":O.RETORNO_CHATGPT,"resource":O.ISSUER+"/mcp"}).json()
            assert O.ESCOPO_MODULOS in autenticado["scope"].split()
            assert "ler_clientes" in {x["name"] for x in _rpc(oauth,autenticado["access_token"],"tools/list")["result"]["tools"]}
            refresh = {"grant_type":"refresh_token","refresh_token":autenticado["refresh_token"],"client_id":cid}
            assert oauth.post(O.PREFIXO+"/token",data={**refresh,"scope":O.ESCOPO}).json()["error"] == "invalid_scope"
            renovado = oauth.post(O.PREFIXO+"/token",data=refresh).json()
            assert O.ESCOPO_MODULOS in renovado["scope"].split()
            oauth.post(O.PREFIXO+"/revoke",data={"client_id":cid,"token":renovado["access_token"]})
    finally:
        with make_env("A", rollback=False) as a:
            a.conn.execute("DELETE FROM mcp_conexao WHERE company_id=%s AND nome IN ('Chave anterior','Busca autorizada')",
                           (empresa,))
            a.conn.execute("DELETE FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=ANY(%s)", (empresa, [mod, C.MODULO]))
            a["core.parceiro"].browse([pid]).write({"ativo":False})
            if anterior is None:
                a.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s",(empresa,C.MODULO))
            else:
                a.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                               (anterior[0],empresa,C.MODULO))
        with make_env("B", rollback=False) as b:
            b["core.parceiro"].browse([estrangeiro]).write({"ativo":False})
