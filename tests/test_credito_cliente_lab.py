"""Direito cadastral em PostgreSQL; não altera autorização no PDV/fatura."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter
from mooduo.orm import operacoes as O
from mooduo.orm.registry import pre_write_hooks


def _ator(env, uid, cid, empresas):
    actor = Environment(env.conn, user_id=uid, company_id=cid, company_ids=empresas, node_id=env.node_id)
    actor.apply_db_context()
    return actor


def test_credito_cadastro_grupo_empresa_lote_e_hooks(make_env, companies, monkeypatch):
    from types import SimpleNamespace

    from mooduo.addons.mooduo_mcp import registro as MCP
    from mooduo.addons.mooduo_pos_retail.servico import _cliente_da_venda
    from mooduo.addons.mooduo_website.cliente import cliente_do_envio
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError
    from mooduo.web.io_dados import campos_importaveis, importar_linhas
    from mooduo.web.records import config_for

    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        ca = env.with_company(a)["core.parceiro"].create({"nome": "QA Cliente A", "limite_credito": D("100.00"),
                                                           "credito_autorizado": True})
        cb = env.with_company(b)["core.parceiro"].create({"nome": "QA Cliente B"})
        cg = env.with_company(a)["core.parceiro"].create({"nome": "QA Cliente G", "shared": True})
        env.apply_db_context()
        uid=env["core.user"].create({"nome":"QA Crédito", "login":"lab.credito."+uuid4().hex[:10],
                                    "company_id":a,"company_ids":[a,b],"nova_senha":"qa-descartavel-credito"}).id
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        gid=uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid,"QA Crédito","qa-credito-"+uuid4().hex[:8]))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid,gid))
        env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                         "VALUES (%s,%s,'core.parceiro',true,true,true,true)", (uuid4(),gid))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB","1")
        direito=O.grupos_credito_cliente_parcial_do_lab(env.conn)["clientes.credito"]
        actor=_ator(env,uid,a,[a,b]); M=actor["core.parceiro"]
        assert M.create({"nome":"QA à vista","pagamento_avista":True})
        with pytest.raises(AccessError): M.create({"nome":"QA negado","credito_autorizado":True})
        with pytest.raises(AccessError): M.create_batch([{"nome":"QA lote 1"},{"nome":"QA lote 2","carencia_dias":10}])
        assert not M.search(Filter.eq("nome", "QA lote 1"))
        rec=M.browse([ca.id]); rec.write({"nome":"QA Cliente A atualizado","limite_credito":D("100.00")})
        for vals in ({"credito_autorizado":False},{"limite_credito":D("900")},{"solicitar_autorizacao_venda":True},
                     {"carencia_dias":10},{"company_id":None}):
            with pytest.raises(AccessError): rec.write(vals)
        with pytest.raises(AccessError): rec._do_write({"limite_credito":D("500")},"alterado")
        with actor.acesso.sistema(), pytest.raises(AccessError): rec.write({"limite_credito":D("500")})
        # Canais nativos devem recusar o mesmo campo, porém permitir o cadastro comum.
        safe = SafeModel(actor, "core.parceiro", writable=True)
        with pytest.raises(SandboxError, match="alterar o crédito"):
            safe._browse([ca.id])._write({"limite_credito": D("200")})
        with pytest.raises(SandboxError, match="configurar crédito"):
            safe._create({"nome": "QA Studio negado", "credito_autorizado": True})
        assert safe._create({"nome": "QA Studio comum"})
        assert not M.search(Filter.eq("nome", "QA Studio negado"))
        cols = ["id", "limite_credito"]
        assert "limite_credito" in {c["name"] for c in campos_importaveis(type(M))}
        imp = importar_linhas(actor, "core.parceiro", cols, [[str(ca.id), "200,00"]], cols)
        assert imp["atualizados"] == 0 and len(imp["erros"]) == 1
        assert "alterar o crédito" in imp["erros"][0]["mensagem"]
        assert M.browse([ca.id]).limite_credito == D("100")
        imp = importar_linhas(actor, "core.parceiro", cols, [[str(ca.id), "100,00"]], cols)
        assert imp["atualizados"] == 1 and not imp["erros"]
        # O formulário passa os valores completos pelo saneamento nativo.
        clean = config_for("core.parceiro")["clean"]
        rec = M.browse([ca.id])
        rec.write(clean(actor, {"nome": "QA Cliente A atualizado", "limite_credito": D("100"),
                                "credito_autorizado": True}, rec))
        with pytest.raises(AccessError):
            rec.write(clean(actor, {"limite_credito": D("300")}, rec))
        # Contato legítimo vindo do site não atribui crédito nem duplica pelo email.
        email = f"qa-{uuid4().hex}@example.invalid"
        site = cliente_do_envio(actor, "QA visitante do site", email, "")
        assert site and not site.credito_autorizado and site.limite_credito is None
        assert cliente_do_envio(actor, "QA visitante", email, "").id == site.id

        # O serviço real do caixa reaproveita o cliente existente e cria um
        # consumidor sem conceder crédito. Não finalizar venda nem emitir fatura.
        base = f"90{uuid4().int % 10**7:07d}"
        for peso in (10, 11):
            resto = sum(int(d) * (peso - i) for i, d in enumerate(base)) % 11
            base += str(0 if resto < 2 else 11 - resto)
        venda = SimpleNamespace(cliente_id=None, cliente_documento=base, cliente_nome="Consumidor QA PDV")
        consumidor = _cliente_da_venda(actor, venda)
        assert consumidor.cpf_cnpj == base and not consumidor.credito_autorizado
        assert consumidor.limite_credito is None
        assert _cliente_da_venda(actor, venda).id == consumidor.id
        assert _cliente_da_venda(actor, SimpleNamespace(cliente_id=ca.id)).id == ca.id
        assert M.browse([ca.id]).limite_credito == D("100")

        # Contrato MCP existente permite somente dados de contato, mesmo para
        # quem possui ACL e ferramenta marcada. Teste do serviço, sem chave ou OAuth.
        contrato = MCP.CONTRATOS["core.parceiro"]
        protegidos = {"credito_autorizado", "limite_credito", "solicitar_autorizacao_venda", "carencia_dias"}
        assert not protegidos & contrato.campos.keys()
        ferramenta = {"modelo": "core.parceiro", "contrato": contrato, "ativa": True, "usuarios": {uid},
                      "campos": {"nome": (True, True), **{k: (True, False) for k in protegidos}}, "operacao": "create"}
        with pytest.raises(MCP.ErroRegistro, match="Campo não liberado"):
            MCP.executar(actor, ferramenta, {"nome": "QA MCP negado", "limite_credito": 200})
        assert not M.search(Filter.eq("nome", "QA MCP negado"))
        resultado = MCP.executar(actor, ferramenta, {"nome": "QA MCP comum"})
        assert resultado["id"]
        ferramenta["operacao"] = "write"
        with pytest.raises(MCP.ErroRegistro, match="Campo não liberado"):
            MCP.executar(actor, ferramenta, {"id": str(ca.id), "limite_credito": 200})
        MCP.executar(actor, ferramenta, {"id": str(ca.id), "nome": "QA Cliente A atualizado"})
        assert M.browse([ca.id]).limite_credito == D("100")

        env.apply_db_context()
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid,direito))
        actor=_ator(env,uid,a,[a,b]); M=actor["core.parceiro"]
        rec=M.browse([ca.id]); rec.write({"limite_credito":D("900"),"carencia_dias":12})
        assert rec.limite_credito==D("900") and rec.carencia_dias==12
        assert M.create({"nome":"QA Crédito autorizado","credito_autorizado":True,"limite_credito":D("10")})
        for vals in ({"nome":"QA compartilhado","shared":True,"credito_autorizado":True},
                     {"nome":"QA empresa B","company_id":b,"credito_autorizado":True}):
            with pytest.raises(AccessError): M.create(vals)
        for ids in ([cb.id],[cg.id],[ca.id,cb.id]):
            with pytest.raises(AccessError): M.browse(ids).write({"limite_credito":D("500")})
        assert M.browse([ca.id]).limite_credito==D("900")
        # Com o direito também se respeita o escopo do importador e do Studio.
        safe = SafeModel(actor, "core.parceiro", writable=True)
        assert safe._browse([ca.id])._write({"limite_credito": D("800")})
        with pytest.raises(SandboxError, match="alterar o crédito"):
            safe._browse([cb.id])._write({"limite_credito": D("800")})
        imp = importar_linhas(actor, "core.parceiro", cols,
                              [[str(ca.id), "900,00"], [str(cb.id), "900,00"]], cols)
        assert imp["atualizados"] == 1 and len(imp["erros"]) == 1
        assert "alterar o crédito" in imp["erros"][0]["mensagem"]
        with pytest.raises(MCP.ErroRegistro, match="Campo não liberado"):
            MCP.executar(actor, ferramenta, {"id": str(ca.id), "limite_credito": 1200})
        assert M.browse([ca.id]).limite_credito == D("900")
        assert M.browse([cb.id]).limite_credito is None
        with pytest.raises(AccessError): rec.write({"company_id":None})
        env.apply_db_context(); env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid,direito))
        actor=_ator(env,uid,a,[a,b]); M=actor["core.parceiro"]
        def injetar(records, vals):
            if records._name=="core.parceiro": vals["limite_credito"]=D("99999.00")
        pre_write_hooks.append(injetar)
        try:
            with pytest.raises(AccessError): M.browse([ca.id]).write({"nome":"QA não persistir"})
        finally:
            pre_write_hooks.remove(injetar)
        assert M.browse([ca.id]).limite_credito==D("900")
        assert M.browse([ca.id]).nome=="QA Cliente A atualizado"
        env.apply_db_context()
    with make_env("A") as env:
        assert env.conn.execute("SELECT id FROM acesso_grupo WHERE id=%s", (gid,)).fetchone() is None
        assert env.conn.execute("SELECT id FROM acesso_permissao WHERE grupo_id=%s", (gid,)).fetchone() is None
