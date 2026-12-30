"""Consentimento explícito e propostas MCP, somente em base descartável."""
import json
import re
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_mcp import catalogo as K, conexoes as C, fotos as F
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W
from mooduo.web import mcp_oauth as O, mcp_web as M

PRODUTO = "core.produto"


def _rpc(c,token,method,params=None):
    return c.post("/mcp",json={"jsonrpc":"2.0","id":1,"method":method,"params":params or {}},
                  headers={"Authorization":"Bearer "+token}).json()


def garantir_modulo_mcp():
    """O módulo é sob demanda (auto_install: false): num banco novo (CI) ele só existe depois de instalado."""
    from mooduo.config import settings
    from mooduo.modules.installer import instalar_modulo

    with db.init_pool().connection() as conn:
        instalar_modulo(conn, settings.addons_path, C.MODULO)


def _formulario(html):
    return re.search(r'name="mcp_csrf" value="([^"]+)"',html)[1]


def test_catalogo_operacoes_aprovacao_e_isolamento(make_env,monkeypatch):
    garantir_modulo_mcp()
    monkeypatch.setattr(M,"_JANELAS",{})
    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    sku = "oauth-p-"+uuid4().hex
    sku_new=sku+"-novo"
    sku_direto=sku+"-direto"
    with make_env("A",rollback=False) as a:
        empresa=a.company_id
        anterior=a.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                                (empresa,C.MODULO)).fetchone()
        a.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""",(empresa,C.MODULO))
        uid=a.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        token_antigo=C.emitir(a,"Somente busca para teste",uid,7)
        id_antigo=a.conn.execute("SELECT id FROM mcp_conexao WHERE segredo_digest=%s",(C._digest(token_antigo),)).fetchone()[0]
        pid=a[PRODUTO].create({"sku":sku,"nome":"Antes","preco_base":"21.00"}).id
    with make_env("B",rollback=False) as b:
        outra=b.company_id
    cl=None
    try:
        opts={"base_url":O.ISSUER,"follow_redirects":False}
        with TestClient(W.app,**opts) as navegador, TestClient(W.app,**opts) as app:
            assert [x["name"] for x in _rpc(app,token_antigo,"tools/list")["result"]["tools"]]==[K.NOMES["search"]]
            registro=app.post(O.PREFIXO+"/register",json={"redirect_uris":[O.RETORNO_CHATGPT]})
            cl=registro.json()["client_id"]
            navegador.post("/login",data={"login":"admin","senha":ADMIN_PASSWORD})
            navegador.post("/empresa",data={"company_id":str(empresa)})
            servidor=navegador.get("/integracoes/mcp/servidor")
            assert servidor.status_code == 200
            assert 'data-dialog-open="mcp-gerar-ferramentas"' in servidor.text
            assert 'value="mooduo_catalogo">Produtos (Catálogo)' in servidor.text
            assert set(re.findall(r'<option value="(mooduo_[^"]+)"', servidor.text)) == set(
                M.load_manifests(M.settings.addons_path)
            )
            assert 'value="mooduo_sync_receptor">' in servidor.text
            gerador="/integracoes/mcp/servidor/gerar-ferramentas"
            config={"modulo":"mooduo_catalogo","modo":"leitura","mcp_csrf":_formulario(servidor.text)}
            assert navegador.post(gerador,data={**config,"modulo":"core_user"}).status_code==400
            assert navegador.post(gerador,data={**config,"modulo":"mooduo_sync_receptor","modo":"todas"}).status_code==400
            assert [x["name"] for x in _rpc(app,token_antigo,"tools/list")["result"]["tools"]]==[
                K.NOMES["search"]
            ]
            assert navegador.post(gerador,data={**config,"mcp_csrf":"incorreto"}).status_code==403
            assert navegador.post(gerador,data=config).status_code==303
            # Consentimento de produção: a tela mostra Leitura e "Permitir propostas" (campo escrita); as ferramentas
            # ficam fixadas no consentimento, e outro conjunto exige consentimento novo.
            def autorizar(letra, escrita, estado, escopo_extra=""):
                verifier=letra*55
                params={"client_id":cl,"redirect_uri":O.RETORNO_CHATGPT,"response_type":"code",
                        "scope":O.ESCOPO+" "+K.SCOPE+escopo_extra,"resource":O.ISSUER+"/mcp","state":estado,
                        "code_challenge":O._desafio(verifier),"code_challenge_method":"S256"}
                tela=navegador.get(O.PREFIXO+"/authorize",params=params)
                assert tela.status_code==200 and 'name="escrita"' in tela.text
                rid=re.search(r'name="rid" value="([^"]+)"',tela.text)[1]
                dados={"mcp_csrf":_formulario(tela.text),"rid":rid,"decisao":"aceitar"}
                if escrita:
                    dados["escrita"]="1"
                consent=navegador.post(O.PREFIXO+"/consent",data=dados)
                code=parse_qs(urlsplit(consent.headers["location"]).query)["code"][0]
                return app.post(O.PREFIXO+"/token",data={"grant_type":"authorization_code","code":code,"client_id":cl,
                        "code_verifier":verifier,"redirect_uri":O.RETORNO_CHATGPT,"resource":O.ISSUER+"/mcp"}).json()

            tok=autorizar("f", False, "synthetic-catalogo")
            assert K.SCOPE in tok["scope"]
            leitura=tok["access_token"]
            bloqueadas = _rpc(app,leitura,"tools/list")["result"]["tools"]
            assert {x["name"] for x in bloqueadas} == {K.NOMES["search"],K.NOMES["read"]}
            assert navegador.post(gerador,data={**config,"modo":"todas"}).status_code==303
            # o token já emitido continua com o conjunto consentido
            assert {x["name"] for x in _rpc(app,leitura,"tools/list")["result"]["tools"]}=={K.NOMES["search"],K.NOMES["read"]}
            tok=autorizar("e", True, "synthetic-catalogo-escrita")
            assert K.SCOPE in tok["scope"]
            token=tok["access_token"]
            assert {x["name"] for x in _rpc(app,token,"tools/list")["result"]["tools"]}==set(K.NOMES.values())|{F.NOME}
            assert [x["name"] for x in _rpc(app,token_antigo,"tools/list")["result"]["tools"]]==[K.NOMES["search"]]
            direta=autorizar("g", True, "synthetic-direto", " "+O.ESCRITA)["access_token"]
            assert set(K.DIRETOS.values()) <= {x["name"] for x in _rpc(app,direta,"tools/list")["result"]["tools"]}
            dados={"name":K.DIRETOS["create"],"arguments":{"valores":{"sku":sku_direto,"nome":"Direto QA","preco_base":"13.50"}}}
            assert _rpc(app,token,"tools/call",dados).get("error")
            resultado=_rpc(app,direta,"tools/call",dados)
            assert json.loads(resultado["result"]["content"][0]["text"])["estado"] == "gravado"
            assert _rpc(app,direta,"tools/call",dados).get("error")
            with make_env("A",rollback=False) as a:
                row=a.conn.execute("SELECT nome,preco_base FROM core_produto WHERE company_id=%s AND sku=%s",(empresa,sku_direto)).fetchone()
                assert row and row[0]=="Direto QA" and str(row[1])=="13.50"

            def call(op,args,erro=False):
                corpo=_rpc(app,token,"tools/call",{"name":K.NOMES[op],"arguments":args})
                if erro:
                    assert corpo.get("error") or corpo["result"]["isError"]
                    return None
                return json.loads(corpo["result"]["content"][0]["text"])

            assert call("read",{"sku":sku})["nome"]=="Antes"
            call("write",{"sku":sku,"valores":{"company_id":str(outra)}},erro=True)
            call("write",{"sku":sku,"valores":{"nome":"X","preco_base":"22.19"}},erro=True)
            previa=call("write",{"sku":sku,"valores":{"nome":"Depois"}})
            assert previa["estado"]=="pendente" and previa["previa"]["campos"]["nome"]=="Antes"
            assert call("read",{"sku":sku})["nome"]=="Antes"
            assert call("write",{"sku":sku,"valores":{"nome":"Depois"}})["id"]==previa["id"]
            caminho=urlsplit(previa["revisar"]).path
            navegador.post("/empresa",data={"company_id":str(outra)})
            assert navegador.get(caminho).status_code==404
            navegador.post("/empresa",data={"company_id":str(empresa)})
            pagina=navegador.get(caminho)
            assert pagina.status_code==200 and "Depois" in pagina.text
            assert app.post(caminho,data={"decisao":"aprovar"},headers={"Authorization":"Bearer "+token}).status_code==303
            post={"decisao":"aprovar","mcp_csrf":_formulario(pagina.text)}
            assert navegador.post(caminho,data={**post,"mcp_csrf":"incorreto"}).status_code==403
            assert navegador.post(caminho,data=post).status_code==303
            assert call("read",{"sku":sku})["nome"]=="Depois"
            assert navegador.post(caminho,data=post).status_code==409

            nova=call("create",{"valores":{"sku":sku_new,"nome":"Produto piloto"}})
            call("read",{"sku":sku_new},erro=True)
            criar=urlsplit(nova["revisar"]).path
            pg=navegador.get(criar)
            assert navegador.post(criar,data={"decisao":"aprovar","mcp_csrf":_formulario(pg.text)}).status_code==303
            assert call("read",{"sku":sku_new})["nome"]=="Produto piloto"
            registro2=call("write",{"sku":sku,"valores":{"preco_base":"25.00"}})
            pc=urlsplit(registro2["revisar"]).path
            assert "Proposta de preços" in navegador.get(pc).text
            with make_env("A",rollback=False) as a:
                a[PRODUTO].browse(pid).write({"nome":"Mudou em paralelo"})
            pg=navegador.get(pc)
            assert navegador.post(pc,data={"decisao":"aprovar","mcp_csrf":_formulario(pg.text)}).status_code==409
            with make_env("A",rollback=False) as a:
                ativo=a.conn.execute("SELECT ativo FROM core_produto WHERE company_id=%s AND sku=%s",
                                      (empresa,sku_new)).fetchone()
                assert ativo==(False,)
    finally:
        with make_env("A",rollback=False) as a:
            if cl:
                a.conn.execute("DELETE FROM mcp_oauth_codigo WHERE company_id=%s AND cliente=%s",(empresa,cl))
                a.conn.execute("""DELETE FROM mcp_conexao WHERE company_id=%s AND id IN
                    (SELECT conexao_id FROM mcp_oauth_renovacao WHERE company_id=%s AND cliente=%s)""",(empresa,empresa,cl))
            a.conn.execute("DELETE FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=%s",
                           (empresa,"mooduo_catalogo"))
            a.conn.execute("DELETE FROM mcp_ferramenta WHERE company_id=%s AND modelo=ANY(%s)",
                           (empresa, ["catalogo.marca", "catalogo.linha", "catalogo.categoria"]))
            a.conn.execute("DELETE FROM mcp_conexao WHERE company_id=%s AND id=%s",(empresa,id_antigo))
            a.conn.execute("UPDATE core_produto SET ativo=false WHERE company_id=%s AND sku=ANY(%s)",
                           (empresa,[sku,sku_new,sku_direto]))
            if anterior is None:
                a.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s",(empresa,C.MODULO))
            else:
                a.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                               (anterior[0],empresa,C.MODULO))
