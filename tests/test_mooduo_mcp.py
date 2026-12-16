"""MCP instalado sob demanda: transporte, opt-in, ACL e isolamento com dados sintéticos."""
import re
from uuid import uuid4

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_mcp import conexoes as C
from mooduo.orm.acesso import Acesso
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W


def _rpc(cliente, token, metodo, params=None, ident=1, **heads):
    corpo = {"jsonrpc":"2.0","method":metodo}
    if ident is not None:
        corpo["id"] = ident
    if params is not None:
        corpo["params"] = params
    return cliente.post("/mcp",json=corpo,headers={"Authorization":"Bearer "+token,**heads})


def test_mcp_manifest_opt_in():
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    m = load_manifests(settings.addons_path)["mooduo_mcp"]
    assert m.application and m.on_demand and not m.auto_install
    assert W.ROTAS_SOB_DEMANDA["mooduo_mcp"] == ["mcp_web"]
    from mooduo.addons.mooduo_core import segmentos

    assert segmentos.OPCIONAIS["mooduo_mcp"]["so_a_mao"] is True
    assert all("mooduo_mcp" not in mods for _c, _r, mods, _s in segmentos.ATIVIDADES)
    assert W.MODULE_APP["mooduo_mcp"] == "mcp"
    assert not next(a for a in W.apps_for({"mooduo_core"}) if a["key"] == "mcp")["ready"]



def test_mcp_routing_and_revocation(make_env, monkeypatch):
    from mooduo.web import mcp_web
    from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp

    garantir_modulo_mcp()
    monkeypatch.setattr(mcp_web,"_JANELAS",{})
    nome = "produto mcp " + uuid4().hex
    with make_env("A",rollback=False) as a:
        cid = a.company_id
        antes = a.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                               (cid,C.MODULO)).fetchone()
        a.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=EXCLUDED.ativo""", (cid,C.MODULO))
        pessoa = a.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        token = C.emitir(a,"Integração sintética",pessoa,7)
        chave = C.listar(a)[0][0][0]
        assert a.conn.execute("SELECT segredo_digest FROM mcp_conexao WHERE id=%s",(chave,)).fetchone()[0] != token
        A = a["core.produto"].create({"nome":nome+" visível","sku":uuid4().hex})
        a_id = A.id
    with make_env("B",rollback=False) as b:
        b_id = b["core.produto"].create({"nome":nome+" privado","sku":uuid4().hex}).id
        bcid = b.company_id
    try:
        from mooduo.addons.mooduo_core import segmentos
        segmentos.limpar_cache()      # o estado dos módulos da empresa vem em cache: a linha acima acabou de ligar o MCP
        with TestClient(W.app) as cliente:
            assert cliente.post("/mcp",json={}).status_code == 401
            assert _rpc(cliente,token,"ping",Origin="https://teste.example").status_code == 403
            for versao in ("2025-03-26","2025-06-18","2025-11-25"):
                inicial = _rpc(cliente,token,"initialize",{"protocolVersion":versao}).json()["result"]
                assert inicial["protocolVersion"] == versao and "tools" in inicial["capabilities"]
            assert _rpc(cliente,token,"notifications/initialized",ident=None).status_code == 202
            tools = _rpc(cliente,token,"tools/list").json()["result"]["tools"]
            assert [t["name"] for t in tools] == ["buscar_produtos"]
            args = {"name":"buscar_produtos","arguments":{"busca":nome}}
            conteudo = _rpc(cliente,token,"tools/call",args).json()["result"]["content"][0]["text"]
            assert "visível" in conteudo and "privado" not in conteudo
            assert _rpc(cliente,token,"tools/call",{"name":"executar"}).json()["error"]["code"] == -32602
            assert _rpc(cliente,token,"tools/call",{"name":"buscar_produtos",
                        "arguments":{"busca":nome,"company_id":str(bcid)}}).json()["error"]["code"] == -32602
            assert _rpc(cliente,token,"ping",**{"MCP-Protocol-Version":"2099-01-01"}).status_code == 400
            assert cliente.get("/mcp").status_code == 405
            painel = TestClient(W.app)
            painel.post("/login",data={"login":"admin","senha":ADMIN_PASSWORD})
            painel.post("/empresa",data={"company_id":str(cid)})
            lista = painel.get("/integracoes/mcp?q=Integra")
            assert lista.status_code == 200 and 'class="o-list"' in lista.text
            assert 'href="/integracoes/mcp/novo"' in lista.text
            formulario = painel.get("/integracoes/mcp/novo")
            assert formulario.status_code == 200
            assert 'class="o-form-sheet"' in formulario.text and 'class="o-field-widget"' in formulario.text
            assert formulario.text.index('for="mcp-nome"') < formulario.text.index('for="mcp-usuario"') < formulario.text.index('for="mcp-validade"')
            detalhe = painel.get(f"/integracoes/mcp/{chave}")
            assert detalhe.status_code == 200 and "Revogar" in detalhe.text and token not in detalhe.text
            assert painel.post(f"/integracoes/mcp/{chave}/revogar",headers={"Authorization":"Bearer invalido"}).status_code == 403
            exportacao = painel.get(f"/integracoes/mcp/{chave}/ferramentas.json")
            assert exportacao.status_code == 200
            assert exportacao.json() == {"tools":tools}
            assert exportacao.headers["content-disposition"].startswith("attachment;")
            assert exportacao.headers["cache-control"] == "no-store"
            assert token not in exportacao.text
            assert painel.get(f"/integracoes/mcp/{uuid4()}/ferramentas.json").status_code == 404
            painel.post("/empresa",data={"company_id":str(bcid)})
            assert painel.get(f"/integracoes/mcp/{chave}/ferramentas.json").status_code == 404
            painel.post("/empresa",data={"company_id":str(cid)})
            assert "Streamable HTTP" in painel.get("/integracoes/mcp/servidor").text
            assert "Usos" in lista.text and "Último uso" in lista.text
            tela_teste = painel.get("/integracoes/mcp/testar")
            csrf = re.search(r'name="mcp_csrf" value="([^"]+)"',tela_teste.text)[1]
            verificada = painel.post("/integracoes/mcp/testar",data={"chave":token,"mcp_csrf":csrf})
            assert verificada.status_code == 200 and "Chave válida" in verificada.text and token not in verificada.text
            assert "buscar_produtos" in verificada.text
            painel.post("/empresa",data={"company_id":str(bcid)})
            assert painel.get("/integracoes/mcp/requisicoes").status_code == 404
            painel.post("/empresa",data={"company_id":str(cid)})
            auditoria = painel.get("/integracoes/mcp/requisicoes")
            assert auditoria.status_code == 200 and "tools/list" in auditoria.text and "tools/call" in auditoria.text
            assert "buscar_produtos" in auditoria.text and " ms" in auditoria.text
            assert token not in auditoria.text and nome not in auditoria.text
            permissao_original = Acesso.pode

            def sem_leitura(acesso, modelo, operacao):
                if modelo == "core.produto" and operacao == "read":
                    return False
                return permissao_original(acesso,modelo,operacao)

            with monkeypatch.context() as m:
                m.setattr(Acesso,"pode",sem_leitura)
                assert _rpc(cliente,token,"tools/list").json()["result"]["tools"] == []
                assert painel.get(f"/integracoes/mcp/{chave}/ferramentas.json").json() == {"tools":[]}
                negada = _rpc(cliente,token,"tools/call",args)
                assert negada.json()["result"]["isError"] is True
                assert "privado" not in negada.text and nome not in negada.text
                assert token not in negada.text and negada.headers["cache-control"] == "no-store"
            with make_env("A",rollback=False) as a:
                a.conn.execute("UPDATE core_company SET ativo=false WHERE id=%s",(cid,))
            try:
                inativa = _rpc(cliente,token,"tools/list")
                assert inativa.status_code == 401 and token not in inativa.text
                assert inativa.headers["cache-control"] == "no-store"
            finally:
                with make_env("A",rollback=False) as a:
                    a.conn.execute("UPDATE core_company SET ativo=true WHERE id=%s",(cid,))
            with make_env("A",rollback=False) as a:
                a.conn.execute("UPDATE core_company_module SET ativo=false WHERE company_id=%s AND module=%s",
                               (cid,C.MODULO))
            assert _rpc(cliente,token,"ping").status_code == 401
            desligado = painel.get("/integracoes/mcp")
            assert desligado.status_code == 200 and "/configuracoes/modulos-empresa" in desligado.text
            assert painel.get(f"/integracoes/mcp/{chave}/ferramentas.json").status_code == 404
            with make_env("A",rollback=False) as a:
                a.conn.execute("UPDATE core_company_module SET ativo=true WHERE company_id=%s AND module=%s",
                               (cid,C.MODULO))
                a.conn.execute("UPDATE mcp_conexao SET expira_em=now()-interval '1 minute' WHERE id=%s",(chave,))
            assert _rpc(cliente,token,"ping").status_code == 401
            with make_env("A",rollback=False) as a:
                assert C.revogar(a,a_id) is False
                a.conn.execute("UPDATE mcp_conexao SET expira_em=now()+interval '1 minute' WHERE id=%s",(chave,))
                assert C.revogar(a,chave)
            assert _rpc(cliente,token,"ping").status_code == 401
    finally:
        with make_env("A",rollback=False) as a:
            a["core.produto"].browse([a_id]).archive()
            a.conn.execute("DELETE FROM mcp_conexao WHERE company_id=%s AND id=%s",(cid,chave))
            if antes is None:
                a.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s",(cid,C.MODULO))
            else:
                a.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                               (antes[0],cid,C.MODULO))
        with make_env("B",rollback=False) as b:
            b["core.produto"].browse([b_id]).archive()
