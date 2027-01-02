"""Formulário nativo, importador e Studio: recorte do cabeçalho de venda."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.orm import AccessError, Filter
from mooduo.orm import operacoes as O
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def _mcp_desconto(actor, modelo, operacao, argumentos, campo):
    """Executa o adaptador genérico real, sem depender da ordem do cache global."""
    from mooduo.addons.mooduo_mcp import modelos_genericos as G, registro as R

    contrato = R.contratos_disponiveis(actor)[modelo]
    assert contrato.generico and operacao in contrato.operacoes
    habilitados = {campo} | ({"ref"} if "ref" in argumentos else set())
    ferramenta = {"modelo": modelo, "operacao": operacao, "contrato": contrato,
                  "campos": {n: (True, False) for n in habilitados}}
    return G.executar(actor, ferramenta, argumentos, habilitados)


def test_desconto_pedido_canais(web_qa, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_settings.pagamento import garantir_padroes
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError
    from mooduo.web.io_dados import campos_importaveis, importar_linhas

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "QA Pedido " + uuid4().hex[:10]
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": tag + " cliente", "eh_cliente": True})
        vendedor = env["core.parceiro"].create({"nome": tag + " vendedor", "eh_funcionario": True, "eh_vendedor": True})
        env.conn.execute("UPDATE core_user SET parceiro_id=%s, desconto_maximo_percentual=10 WHERE id=%s",
                         (vendedor.id, uid))
        garantir_padroes(env)
        forma = env["pgto.forma"].search(Filter.and_(Filter.eq("company_id", cid), Filter.eq("ativo", True)), limit=1)
        assert forma
        dados = {"parceiro_id": str(cli.id), "vendedor_id": str(vendedor.id), "forma_pagamento_id": str(forma.id),
                 "ref": tag, "desconto_percentual": "5,00", "comissao_percentual": "0"}
        pid = env["venda.pedido"].create({"parceiro_id": cli.id, "vendedor_id": vendedor.id,
                                         "forma_pagamento_id": forma.id, "ref": tag + " existente"}).id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    monkeypatch.setenv("MOODUO_CSRF", "bloquear")
    with env_commit(cid) as env:
        direito = O.grupos_desconto_pedido_parcial_do_lab(env.conn)["vendas.desconto"]
    try:
        with _admin() as adm:
            grupo = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='vendas' AND nome='Usuário' AND ativo").fetchone()
            assert grupo
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                        (uid, grupo[0]))
        r = web_qa.get("/vendas/novo", follow_redirects=False)
        assert r.status_code == 200 and 'name="desconto_percentual"' in r.text
        assert web_qa.cookies.get("mooduo_csrf")
        web_qa.sem_csrf_auto = True
        try:
            assert web_qa.post("/vendas", data=dados, follow_redirects=False).status_code == 403
        finally:
            web_qa.sem_csrf_auto = False
        r = web_qa.post("/vendas", data=dados, follow_redirects=False)
        assert r.status_code == 200 and "aumentar o desconto do pedido" in r.text
        with env_commit(cid) as env:
            assert not env["venda.pedido"].search(Filter.eq("ref", tag))
        cols = ["id", "desconto_percentual"]
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            assert "desconto_percentual" in {c["name"] for c in campos_importaveis(type(actor["venda.pedido"]))}
            imp = importar_linhas(actor, "venda.pedido", cols, [[str(pid), "5,00"]], cols)
            assert imp["atualizados"] == 0 and "aumentar o desconto" in imp["erros"][0]["mensagem"]
            safe = SafeModel(actor, "venda.pedido", writable=True)
            with pytest.raises(SandboxError, match="aumentar o desconto"):
                safe._browse([pid])._write({"desconto_percentual": D("5")})
            with pytest.raises(SandboxError, match="aumentar o desconto"):
                safe._create({"ref": tag + " Studio recusado", "desconto_percentual": D("5")})
            assert actor["venda.pedido"].browse([pid]).desconto_percentual == 0
            # O catálogo genérico pode expor vendas: testar a guarda real do executor,
            # não a ausência no dicionário global (preenchido por outros testes).
            with pytest.raises(AccessError, match="aumentar o desconto do pedido"):
                _mcp_desconto(actor, "venda.pedido", "write",
                              {"id": str(pid), "desconto_percentual": "5"}, "desconto_percentual")
            with pytest.raises(AccessError, match="aumentar o desconto do pedido"):
                _mcp_desconto(actor, "venda.pedido", "create",
                              {"ref": tag + " MCP recusado", "desconto_percentual": "5"}, "desconto_percentual")
            assert not actor["venda.pedido"].search(Filter.eq("ref", tag + " MCP recusado"))
            assert actor["venda.pedido"].browse([pid]).desconto_percentual == 0
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, direito))
        r = web_qa.post("/vendas", data=dados, follow_redirects=False)
        assert r.status_code == 303
        with env_commit(cid) as env:
            pedido = env["venda.pedido"].search(Filter.eq("ref", tag), limit=1)
            assert pedido and pedido.desconto_percentual == D("5")
            assert pedido.estado == "rascunho"
            rid = pedido.id
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            imp = importar_linhas(actor, "venda.pedido", cols, [[str(pid), "5,00"]], cols)
            assert imp["atualizados"] == 1 and not imp["erros"]
            assert _mcp_desconto(actor, "venda.pedido", "write",
                                 {"id": str(pid), "desconto_percentual": "5.5"},
                                 "desconto_percentual")["estado"] == "atualizado"
            with pytest.raises(ValueError, match="seu limite de 10%"):
                _mcp_desconto(actor, "venda.pedido", "write",
                              {"id": str(pid), "desconto_percentual": "11"}, "desconto_percentual")
            safe = SafeModel(actor, "venda.pedido", writable=True)
            assert safe._browse([pid])._write({"desconto_percentual": D("6")})
            with pytest.raises(SandboxError, match="seu limite de 10%"):
                safe._browse([pid])._write({"desconto_percentual": D("11")})
            assert safe._create({"ref": tag + " Studio permitido", "desconto_percentual": D("1")})
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, direito))
        r = web_qa.post(f"/vendas/{rid}", data={**dados, "desconto_percentual":"7,00"}, follow_redirects=False)
        assert r.status_code == 200 and "aumentar o desconto do pedido" in r.text
        r = web_qa.post(f"/vendas/{rid}", data={**dados, "ref":tag+" atualizado"}, follow_redirects=False)
        assert r.status_code == 303
        with env_commit(cid) as env:
            pedido = env["venda.pedido"].browse([rid])
            assert pedido.ref == tag + " atualizado" and pedido.desconto_percentual == D("5")
            assert env["venda.pedido"].browse([pid]).desconto_percentual == D("6")
            assert not env["fin.movimento"].search(Filter.in_("venda_id", [pid,rid]))
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
