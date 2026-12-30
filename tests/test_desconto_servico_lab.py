"""Desconto na origem da OS: sem receber, faturar ou movimentar estoque."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.orm import AccessError, Filter
from mooduo.orm import operacoes as O
from mooduo.orm.desconto_servico_lab import autorizar_item
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401


@pytest.mark.parametrize("antes,depois,cab_antes,cab_depois,mudou,empresa,direito,erro", [
    (0, 5, 0, 0, False, True, False, "aumentar"),
    (0, 5, 0, 0, False, False, True, "aumentar"),
    (3, 3, 0, 0, False, True, False, None),
    (5, 3, 0, 0, False, True, False, None),
    (0, 5, 0, 0, False, True, True, None),
    (5, 0, 0, 0, True, True, True, "mover"),
    (0, 0, 5, 0, True, True, True, "mover"),
    (0, 0, 0, 5, True, True, True, "mover"),
    (0, 0, 0, 0, True, True, False, None),
])
def test_politica_item(antes, depois, cab_antes, cab_depois, mudou, empresa, direito, erro):
    if erro:
        with pytest.raises(AccessError, match=erro):
            autorizar_item(antes, depois, cab_antes, cab_depois, mudou, empresa, direito)
    else:
        assert autorizar_item(antes, depois, cab_antes, cab_depois, mudou, empresa, direito) == (depois > antes)


@pytest.mark.parametrize("valor", [-1, 101, True, "", None, "NaN", "Infinity"])
def test_percentual_invalido(valor):
    with pytest.raises(ValueError, match="percentual"):
        autorizar_item(0, valor, 0, 0, False, True, True)


def _conceder(uid, grupo):
    with _admin() as adm:
        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (uid, grupo))


def test_os_origem_desconto_limite_grade_hook_e_revogacao(empresa_isolada, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_settings.models import set_values

    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "QA OS Cliente", "eh_cliente": True})
        set_values(env, {"servicos.permite_precadastro": True, "servicos.desconto_max_peca": 20,
                         "servicos.desconto_max_servico": 20})
        env.conn.execute("UPDATE core_user SET desconto_maximo_percentual=10 WHERE id=%s", (uid,))
        vals = {"parceiro_id": cli.id, "defeito": "QA OS", "atende": "nenhum"}
        ordem = env["svc.ordem"].create(vals)
        outra = env["svc.ordem"].create(vals)
        linha = env["svc.item"].create({"ordem_id": ordem.id, "tipo": "peca", "descricao": "Peça QA",
                                       "quantidade": D("1"), "preco_unitario": D("100")})
        oid, dest, iid = ordem.id, outra.id, linha.id
        dados = {"tipo": "peca", "descricao": "Linha QA", "quantidade": D("1"), "preco_unitario": D("100")}
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        grupo = O.grupos_desconto_servico_parcial_do_lab(env.conn)["servicos.desconto"]
        vendas = O.grupos_desconto_pedido_parcial_do_lab(env.conn)["vendas.desconto"]
    with _admin() as adm:
        base = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='servicos' AND nome='Usuário' AND ativo").fetchone()
        assert base, "grupo nativo de Serviços deve existir"
    _conceder(uid, base[0])
    _conceder(uid, vendas)
    try:
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["svc.ordem"], actor["svc.item"]
            assert O.desconto_pedido_parcial_no_lab(actor) is True
            assert O.desconto_servico_parcial_no_lab(actor) is False
            with pytest.raises(AccessError, match="aumentar o desconto"):
                M.create({**vals, "desconto_peca": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                M.browse([oid]).write({"desconto_peca": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                I.browse([iid]).write({"desconto": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                I.create({**dados, "ordem_id": oid, "desconto": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                M.browse([oid]).write({"item_ids": [("update", iid, {"descricao": "Não persistir"}),
                                                  ("update", iid, {"desconto": D("5")})]})
            assert I.browse([iid]).descricao == "Peça QA"
            def injetar(_model, vals, rec):
                return {**vals, "desconto": D("5")}
            with monkeypatch.context() as mp:
                mp.setattr(type(I), "_vals_hooks", [*type(I)._vals_hooks, injetar])
                with pytest.raises(AccessError, match="aumentar o desconto"):
                    I.create({**dados, "ordem_id": oid, "desconto": 0})
            assert I.browse([iid]).desconto == 0
        _conceder(uid, grupo)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["svc.ordem"], actor["svc.item"]
            assert O.desconto_servico_parcial_no_lab(actor) is True
            with pytest.raises(AccessError):
                I.create({**dados, "ordem_id": uuid4(), "desconto": 5})
            with pytest.raises(AccessError):
                I.create({**dados, "ordem_id": oid, "company_id": uuid4(), "desconto": 5})
            with pytest.raises(ValueError, match="seu limite"):
                M.browse([oid]).write({"desconto_peca": D("6"), "item_ids": [("update", iid, {"desconto": D("6")})]})
            assert M.browse([oid]).desconto_peca == 0
            assert I.browse([iid]).desconto == 0
            I.browse([iid]).write({"desconto": D("5")})
            with pytest.raises(ValueError, match="seu limite"):
                M.browse([oid])._do_write({"desconto_peca": D("6")}, "alterado")
            M.browse([oid]).write({"desconto_peca": D("4")})
            with pytest.raises(AccessError, match="mover ou reclassificar"):
                I.browse([iid]).write({"ordem_id": dest})
            with pytest.raises(AccessError, match="mover ou reclassificar"):
                I.browse([iid])._do_write({"tipo": "servico"}, "alterado")
            with actor.acesso.sistema():
                with pytest.raises(AccessError, match="aumentar o desconto"):
                    I.browse([iid]).write({"desconto": D("6")})
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, grupo))
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["svc.ordem"], actor["svc.item"]
            with pytest.raises(AccessError, match="aumentar o desconto"):
                I.browse([iid]).write({"desconto": D("6")})
            I.browse([iid]).write({"desconto": D("4")})
            M.browse([oid]).write({"desconto_peca": D("3")})
            assert M.browse([oid]).estado == "aberta"
            assert not M.browse([oid]).venda_id and not M.browse([oid]).movimento_id
            assert I.browse([iid]).desconto == D("4")
            assert I.search_count(Filter.eq("ordem_id", oid)) == 1
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
