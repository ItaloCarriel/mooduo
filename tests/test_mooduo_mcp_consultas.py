"""Public MCP endpoint: explicit key grants, per-company datasets, no private fields."""
import json
import re
from uuid import uuid4

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_mcp import conexoes as C, consultas as Q
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W
from mooduo.web import mcp_web as M
from tests.test_mooduo_mcp_catalogo import _formulario, _rpc


def test_modulos_com_campos_revisados(make_env, monkeypatch):
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    with make_env("A") as env:
        assert Q.definidas(env) == set(Q.VIEWS)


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
            assert client.post(url+"/gerar-ferramentas", data=d).status_code == 400
            assert client.post(url+"/gerar-ferramentas", data={**d, "modo":"leitura"}).status_code == 303
            form = client.get(M.BASE + "/novo")
            assert 'value="mooduo_clientes"' in form.text
            keypage = client.post(M.BASE, data={"nome":"Busca autorizada", "usuario":str(uid), "validade":7,
                                                "consultas":mod, "mcp_csrf":_formulario(form.text)})
            token = re.search(r'value="(mooduo_mcp\.[^"]+)"', keypage.text)[1]
            assert {x["name"] for x in _rpc(client,token,"tools/list")["result"]["tools"]} == {
                "buscar_produtos","buscar_clientes","ler_clientes"
            }
            assert [x["name"] for x in _rpc(client,antiga,"tools/list")["result"]["tools"]] == ["buscar_produtos"]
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
    finally:
        with make_env("A", rollback=False) as a:
            a.conn.execute("DELETE FROM mcp_conexao WHERE company_id=%s AND nome IN ('Chave anterior','Busca autorizada')",
                           (empresa,))
            a.conn.execute("DELETE FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=%s", (empresa, mod))
            a["core.parceiro"].browse([pid]).write({"ativo":False})
            if anterior is None:
                a.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s",(empresa,C.MODULO))
            else:
                a.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                               (anterior[0],empresa,C.MODULO))
        with make_env("B", rollback=False) as b:
            b["core.parceiro"].browse([estrangeiro]).write({"ativo":False})
