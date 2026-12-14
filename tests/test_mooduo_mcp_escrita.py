"""Manual grants and human review for internal tag changes."""
import json
import re
from uuid import uuid4

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_mcp import conexoes as C
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W
from mooduo.web import mcp_oauth as O
from mooduo.web import mcp_web as M
from tests.test_mooduo_mcp_catalogo import _formulario, _rpc



def _recusado(resposta):
    """Ferramenta desconhecida é erro JSON-RPC; argumento ou regra recusada é result.isError (Integrações I3)."""
    return "error" in resposta or resposta.get("result", {}).get("isError") is True

def test_propostas_etiquetas_exigem_autorizacao_e_revisao(make_env, monkeypatch):
    monkeypatch.setattr(M, "_JANELAS", {})
    with make_env("A", rollback=False) as env:
        empresa = env.company_id
        uid = env.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        anterior = env.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                                    (empresa, C.MODULO)).fetchone()
        env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (empresa, C.MODULO))
        antiga = C.emitir(env, "Chave sem escrita", uid, 7, modulos_leitura=["mooduo_core"])
        parte = uuid4().hex
    with make_env("B", rollback=False) as b:
        outra = b["etiqueta.gerencial"].create({"nome": f"Tag B {parte}", "company_id": b.company_id}).id
    criacao = "propor_criacao_etiqueta_gerencial"
    edicao = "propor_edicao_etiqueta_gerencial"
    nome = f"Tag teste {parte}"
    base = M.BASE
    try:
        with TestClient(W.app, base_url=O.ISSUER, follow_redirects=False) as client:
            client.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            client.post("/empresa", data={"company_id": str(empresa)})
            servidor = client.get(base + "/servidor")
            csrf = _formulario(servidor.text)
            assert client.post(base + "/servidor/gerar-ferramentas", data={
                "modulo": "mooduo_core", "modo": "todas", "mcp_csrf": csrf,
            }).status_code == 303
            assert criacao not in {x["name"] for x in _rpc(client, antiga, "tools/list")["result"]["tools"]}
            form = client.get(base + "/novo")
            assert 'name="escrita_etiquetas"' in form.text
            grant = {"nome": "Teste de propostas", "usuario": str(uid), "validade": 7,
                     "escrita_etiquetas": True, "mcp_csrf": _formulario(form.text)}
            assert re.search(r'value="(mooduo_mcp\.[^"]+)"', client.post(base, data=grant).text) is None
            page = client.post(base, data={**grant, "consultas": ["mooduo_core"]})
            key = re.search(r'value="(mooduo_mcp\.[^"]+)"', page.text)[1]
            tools = {x["name"] for x in _rpc(client, key, "tools/list")["result"]["tools"]}
            assert {criacao, edicao, "buscar_etiquetas_gerenciais", "ler_etiquetas_gerenciais"} <= tools

            def propor(chave, ferramenta, args):
                return _rpc(client, chave, "tools/call", {"name": ferramenta, "arguments": args})

            assert _recusado(propor(antiga, criacao, {"nome": nome}))
            assert propor(key, criacao, {"nome": nome, "cor": 8})["result"]["isError"] is True   # I3
            dados = json.loads(propor(key, criacao, {"nome": nome})["result"]["content"][0]["text"])
            replay = json.loads(propor(key, criacao, {"nome": nome})["result"]["content"][0]["text"])
            assert dados["id"] == replay["id"]
            assert dados["estado"] == "pendente"
            with make_env("A") as env:
                assert not env.conn.execute("SELECT 1 FROM etiqueta_gerencial WHERE company_id=%s AND nome=%s",
                                            (empresa, nome)).fetchone()
            link = base + "/propostas-cadastro/" + dados["id"]
            revisao = client.get(link)
            assert nome in revisao.text
            assert client.post(link, data={"decisao": "aprovar"}).status_code in {400, 403}
            decisao = {"decisao": "aprovar", "mcp_csrf": _formulario(revisao.text)}
            assert client.post(link, data=decisao).status_code == 303
            assert client.post(link, data=decisao).status_code == 409
            with make_env("A") as env:
                tag = env.conn.execute("SELECT id FROM etiqueta_gerencial WHERE company_id=%s AND nome=%s",
                                       (empresa, nome)).fetchone()[0]
            assert _recusado(propor(key, edicao, {"id": str(outra), "nome": nome + " proibida"}))
            nova = json.loads(propor(key, edicao, {"id": str(tag), "nome": nome + " renomeada"})
                              ["result"]["content"][0]["text"])
            caminho = base + "/propostas-cadastro/" + nova["id"]
            assert client.post(caminho, data={"decisao": "aprovar",
                                              "mcp_csrf": _formulario(client.get(caminho).text)}).status_code == 303
            with make_env("A") as env:
                assert env["etiqueta.gerencial"].browse(tag).nome == nome + " renomeada"
            pedido = json.loads(propor(key, edicao, {"id": str(tag), "nome": nome + " nova"})
                                ["result"]["content"][0]["text"])
            with make_env("A", rollback=False) as env:
                env["etiqueta.gerencial"].browse(tag).write({"nome": nome + " alterada"})
            link = base + "/propostas-cadastro/" + pedido["id"]
            assert client.post(link, data={"decisao": "aprovar",
                                           "mcp_csrf": _formulario(client.get(link).text)}).status_code == 409
            assert client.post(base + "/servidor/gerar-ferramentas", data={
                "modulo": "mooduo_core", "modo": "leitura", "mcp_csrf": csrf,
            }).status_code == 303
            tools = {x["name"] for x in _rpc(client, key, "tools/list")["result"]["tools"]}
            assert "buscar_etiquetas_gerenciais" in tools and edicao not in tools
            assert _recusado(propor(key, edicao, {"id": str(tag), "nome": nome + " bloqueada"}))
    finally:
        with make_env("B", rollback=False) as b:
            b["etiqueta.gerencial"].browse(outra).write({"ativo": False})
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo='mooduo_core'",
                             (empresa,))
            env.conn.execute("UPDATE etiqueta_gerencial SET ativo=false WHERE company_id=%s AND nome LIKE %s",
                             (empresa, nome + "%"))
            if anterior is None:
                env.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s",
                                 (empresa, C.MODULO))
            else:
                env.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                                 (anterior[0], empresa, C.MODULO))
