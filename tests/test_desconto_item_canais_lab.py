"""Canais nativos e concorrência entre edição de item/cabeçalho (laboratório)."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from threading import Barrier
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.orm import AccessError, Filter
from mooduo.orm import operacoes as O
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_desconto_pedido_canais_lab import _mcp_desconto


def _ativar_vendas(cid, uid):
    with env_commit(cid) as env:
        direito = O.grupos_desconto_pedido_parcial_do_lab(env.conn)["vendas.desconto"]
    with _admin() as adm:
        grupo = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='vendas' AND nome='Usuário' AND ativo").fetchone()
        assert grupo
        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (uid, grupo[0]))
    return direito


def _conceder(uid, direito):
    with _admin() as adm:
        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (uid, direito))


def _revogar(uid, direito):
    with _admin() as adm:
        adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, direito))


def _limpar(uid, monkeypatch):
    with _admin() as adm:
        adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


def _criar_pedido(cid, uid):
    from mooduo.addons.mooduo_settings.pagamento import garantir_padroes

    tag = "QA Item " + uuid4().hex[:10]
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": tag + " cliente", "eh_cliente": True})
        vend = env["core.parceiro"].create({"nome": tag + " vendedor", "eh_funcionario": True, "eh_vendedor": True})
        env.conn.execute("UPDATE core_user SET parceiro_id=%s, desconto_maximo_percentual=10 WHERE id=%s",
                         (vend.id, uid))
        garantir_padroes(env)
        forma = env["pgto.forma"].search(Filter.and_(Filter.eq("company_id", cid), Filter.eq("ativo", True)), limit=1)
        assert forma
        prod = env["core.produto"].create({"sku": tag, "nome": "Produto sintético", "preco_base": D("100")})
        p = env["venda.pedido"].create({"parceiro_id": cli.id, "vendedor_id": vend.id,
                                      "forma_pagamento_id": forma.id, "ref": tag, "item_ids": [("create", {
                                          "produto_id": prod.id, "descricao": prod.nome, "quantidade": D("1"),
                                          "preco_unitario": D("100"), "desconto": D("0")})]})
        item = env["venda.item"].search(Filter.eq("pedido_id", p.id))
        dados = {"parceiro_id": str(cli.id), "vendedor_id": str(vend.id), "forma_pagamento_id": str(forma.id),
                 "ref": tag, "data": str(p.data), "desconto_percentual": "0", "comissao_percentual": "0",
                 "item_ids.0.id": str(item.id), "item_ids.0.produto_id": str(prod.id),
                 "item_ids.0.descricao": prod.nome, "item_ids.0.quantidade": "1",
                 "item_ids.0.preco_unitario": "100,00", "item_ids.0.desconto": "5,00"}
        return p.id, item.id, dados


def test_item_existente_grade_importacao_e_studio(web_qa, monkeypatch):  # noqa: F811
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError
    from mooduo.web.io_dados import campos_importaveis, importar_linhas

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    pid, iid, dados = _criar_pedido(cid, uid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    monkeypatch.setenv("MOODUO_CSRF", "bloquear")
    direito = _ativar_vendas(cid, uid)
    cols = ["id", "desconto"]
    try:
        tela = web_qa.get(f"/vendas/{pid}", follow_redirects=False)
        assert tela.status_code == 200 and 'name="item_ids.0.desconto"' in tela.text
        assert web_qa.cookies.get("mooduo_csrf")
        r = web_qa.post(f"/vendas/{pid}", data=dados, follow_redirects=False)
        assert r.status_code == 200 and "aumentar o desconto do item" in r.text
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["venda.pedido"], actor["venda.item"]
            assert I.browse([iid]).desconto == 0
            # Alteração em lote da grade é transacional: nem a descrição pode vazar.
            with pytest.raises(AccessError, match="aumentar o desconto do item"):
                M.browse([pid]).write({"item_ids": [("update", iid, {"descricao": "alteração recusada"}),
                                                    ("update", iid, {"desconto": D("5")})]})
            assert I.browse([iid]).descricao == dados["item_ids.0.descricao"]
            assert "desconto" in {c["name"] for c in campos_importaveis(type(I))}
            imp = importar_linhas(actor, "venda.item", cols, [[str(iid), "5,00"]], cols)
            assert imp["atualizados"] == 0 and "aumentar o desconto do item" in imp["erros"][0]["mensagem"]
            safe = SafeModel(actor, "venda.item", writable=True)
            with pytest.raises(SandboxError, match="aumentar o desconto do item"):
                safe._browse([iid])._write({"desconto": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto do item"):
                _mcp_desconto(actor, "venda.item", "write",
                              {"id": str(iid), "desconto": "5"}, "desconto")
            assert I.browse([iid]).desconto == 0
            # Vínculo de linha sem desconto para outro pedido sem desconto.
            destino = M.create({"ref": "QA vínculo sem desconto"})
            I.browse([iid]).write({"pedido_id": destino.id})
            assert I.browse([iid]).pedido_id == destino.id
            I.browse([iid]).write({"pedido_id": pid})
        _conceder(uid, direito)
        r = web_qa.post(f"/vendas/{pid}", data=dados, follow_redirects=False)
        assert r.status_code == 303
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            I = actor["venda.item"]
            assert I.browse([iid]).desconto == D("5")
            imp = importar_linhas(actor, "venda.item", cols, [[str(iid), "6,00"]], cols)
            assert imp["atualizados"] == 1 and not imp["erros"]
            assert _mcp_desconto(actor, "venda.item", "write",
                                 {"id": str(iid), "desconto": "6.5"}, "desconto")["estado"] == "atualizado"
            with pytest.raises(ValueError, match="seu limite de 10%"):
                _mcp_desconto(actor, "venda.item", "write", {"id": str(iid), "desconto": "11"}, "desconto")
            safe = SafeModel(actor, "venda.item", writable=True)
            with pytest.raises(SandboxError, match="seu limite de 10%"):
                safe._browse([iid])._write({"desconto": D("11")})
            assert safe._browse([iid])._write({"desconto": D("7")})
        _revogar(uid, direito)
        r = web_qa.post(f"/vendas/{pid}", data={**dados, "item_ids.0.desconto": "8,00"}, follow_redirects=False)
        assert r.status_code == 200 and "aumentar o desconto do item" in r.text
        with env_commit(cid) as env:
            assert env["venda.item"].browse([iid]).desconto == D("7")
            assert env["venda.pedido"].browse([pid]).estado == "rascunho"
            assert not env["fin.movimento"].search(Filter.eq("venda_id", pid))
    finally:
        _limpar(uid, monkeypatch)


def test_item_e_cabecalho_concorrentes_preservam_limite(empresa_isolada, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_core.desconto import desconto_efetivo

    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    pid, iid, _ = _criar_pedido(cid, uid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    direito = _ativar_vendas(cid, uid)
    try:
        _conceder(uid, direito)
        barreira = Barrier(2, timeout=10)

        def gravar(modelo, rid, campo):
            try:
                with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
                    actor.conn.execute("SET LOCAL lock_timeout='10s'")
                    actor.conn.execute("SET LOCAL statement_timeout='15s'")
                    rec = actor[modelo].browse([rid])
                    assert getattr(rec, campo) == 0
                    barreira.wait()
                    rec.write({campo: D("6")})
                return "ok"
            except ValueError as exc:
                assert "seu limite de 10%" in str(exc)
                return "limite"

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(gravar, "venda.pedido", pid, "desconto_percentual")
            f2 = pool.submit(gravar, "venda.item", iid, "desconto")
            assert sorted([f1.result(timeout=25), f2.result(timeout=25)]) == ["limite", "ok"]
        with env_commit(cid) as env:
            ped, it = env["venda.pedido"].browse([pid]), env["venda.item"].browse([iid])
            assert sorted([ped.desconto_percentual, it.desconto]) == [D("0"), D("6")]
            assert desconto_efetivo(it.desconto, ped.desconto_percentual) == D("6")
            assert not env["fin.movimento"].search(Filter.eq("venda_id", pid))
    finally:
        _limpar(uid, monkeypatch)


def test_criacao_item_desconto_direto_grade_hook_e_limite(empresa_isolada, monkeypatch):  # noqa: F811
    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    pid, _, dados = _criar_pedido(cid, uid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    direito = _ativar_vendas(cid, uid)
    linha = {"produto_id": dados["item_ids.0.produto_id"], "descricao": "QA desconto novo",
             "quantidade": D("1"), "preco_unitario": D("100"), "desconto": D("5")}
    try:
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["venda.pedido"], actor["venda.item"]
            ped = M.browse([pid])
            original = len(I.search(Filter.eq("pedido_id", pid)))
            with pytest.raises(AccessError, match="aumentar o desconto do item"):
                I.create({**linha, "pedido_id": pid})
            with pytest.raises(AccessError, match="aumentar o desconto do item"):
                ped.write({"item_ids": [("create", {**linha, "desconto": 0}), ("create", linha)]})
            assert len(I.search(Filter.eq("pedido_id", pid))) == original
            with actor.acesso.sistema():
                with pytest.raises(AccessError, match="aumentar o desconto do item"):
                    I.create({**linha, "pedido_id": pid})
            # Um hook de valores automático não pode introduzir desconto.
            def inserir_desconto(_model, vals, _rec):
                return {**vals, "desconto": D("5")}
            with monkeypatch.context() as mp:
                mp.setattr(type(I), "_vals_hooks", [*type(I)._vals_hooks, inserir_desconto])
                with pytest.raises(AccessError, match="aumentar o desconto do item"):
                    I.create({**linha, "pedido_id": pid, "desconto": 0})
            assert len(I.search(Filter.eq("pedido_id", pid))) == original
        _conceder(uid, direito)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["venda.pedido"], actor["venda.item"]
            M.browse([pid]).write({"desconto_percentual": D("6")})
            with pytest.raises(ValueError, match="seu limite de 10%"):
                I.create({**linha, "pedido_id": pid})
            permitido = I.create({**linha, "pedido_id": pid, "desconto": D("4")})
            assert permitido.desconto == D("4")
            M.browse([pid]).write({"item_ids": [("create", {**linha, "desconto": D("3")})]})
        _revogar(uid, direito)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            I = actor["venda.item"]
            with pytest.raises(AccessError, match="aumentar o desconto do item"):
                I.create({**linha, "pedido_id": pid, "desconto": D("1")})
            assert I.create({**linha, "pedido_id": pid, "desconto": 0}).desconto == 0
            assert not actor["fin.movimento"].search(Filter.eq("venda_id", pid))
    finally:
        _limpar(uid, monkeypatch)
