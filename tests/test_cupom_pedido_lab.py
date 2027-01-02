"""Cupom registrado no serviço, não em CRUD arbitrário; sem finalizar compra."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_entregas import cupom as CUP
from mooduo.addons.mooduo_entregas import fechamento as FEC
from mooduo.orm import AccessError, Environment, Filter
from mooduo.orm.registry import pre_write_hooks


def test_cupom_snapshot_e_origem(make_env, companies, monkeypatch):
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        cli = env["core.parceiro"].create({"nome":"Cliente QA cupom", "eh_cliente":True})
        outro = env["core.parceiro"].create({"nome":"Outro QA cupom", "eh_cliente":True})
        def pedido(cliente):
            return env["venda.pedido"].create({"parceiro_id": cliente.id, "item_ids": [("create", {
                "descricao": "Item QA cupom", "quantidade": D("1"), "preco_unitario": D("100")})]})
        ped, outro_ped = pedido(cli), pedido(outro)
        b_cli = env.with_company(b)["core.parceiro"].create({"nome":"Cliente B QA"})
        ped_b = env.with_company(b)["venda.pedido"].create({"parceiro_id":b_cli.id})
        env.apply_db_context()
        cupom = env["entrega.cupom"].create({"codigo":"QADEZ", "tipo":"percentual", "valor":D("10"), "ativo":True})
        env["entrega.cupom"].create({"codigo":"QAMAIS", "tipo":"percentual", "valor":D("20"), "ativo":True})
        uid = env["core.user"].create({"nome":"QA Comprador", "login":"qa.cupom."+uuid4().hex[:10],
                                      "company_id":a,"company_ids":[a,b],"nova_senha":"qa-descartavel-cupom",
                                      "desconto_maximo_percentual":D("10")}).id
        env["core.user"].browse([uid]).write({"parceiro_id":cli.id})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB","1")
        M = env["venda.pedido"]
        for vals in ({"cupom_codigo":"QADEZ"}, {"cupom_desconto_valor":D("90")}):
            with pytest.raises(AccessError, match="serviço de cupom"):
                M.create(vals)
            with pytest.raises(AccessError, match="serviço de cupom"):
                M.browse([ped.id]).write(vals)
        actor = Environment(env.conn,user_id=uid,company_id=a,company_ids=[a,b],node_id=env.node_id)
        actor.apply_db_context()
        M = actor["venda.pedido"]
        rec = M.browse([ped.id])
        with pytest.raises(FEC.FechamentoErro, match="não encontrado"):
            FEC.aplicar_cupom(actor, outro_ped.id, "QADEZ")
        with pytest.raises(FEC.FechamentoErro, match="não encontrado"):
            FEC.aplicar_cupom(actor, ped_b.id, "QADEZ")
        with pytest.raises(CUP.CupomErro, match="passa do seu limite"):
            CUP.aplicar(actor, rec, "QAMAIS")
        assert CUP.aplicar(actor, rec, "QADEZ")["desconto"] == D("10")
        rec = M.browse([ped.id])
        assert rec.cupom_codigo == "QADEZ" and rec.total == D("90")
        with pytest.raises(AccessError, match="serviço de cupom"):
            rec._do_write({"cupom_desconto_valor":D("90")}, "alterado")
        rec.write({"cupom_codigo":"QADEZ", "cupom_desconto_valor":D("10"), "ref":"QA comum"})
        item = actor["venda.item"].search(Filter.eq("pedido_id", ped.id), limit=1)
        item.write({"quantidade":D("2")})
        rec = M.browse([ped.id])
        assert CUP.recalcular(actor, rec)["desconto"] == D("20")
        rec = M.browse([ped.id])
        assert rec.total == D("180")

        def injeta(registros, vals):
            if registros._name == "venda.pedido" and "cupom_codigo" in vals:
                vals["cupom_desconto_valor"] = D("99")
        pre_write_hooks.append(injeta)
        try:
            with pytest.raises(AccessError, match="serviço de cupom"):
                CUP.remover(actor, rec)
        finally:
            pre_write_hooks.remove(injeta)
        rec = M.browse([ped.id])
        assert rec.cupom_desconto_valor == D("20")
        assert CUP.remover(actor, rec)["desconto"] == 0
        rec = M.browse([ped.id])
        assert rec.cupom_codigo is None and rec.cupom_desconto_valor is None and rec.total == D("200")
        # Revogação do cupom explora a revalidação sem gerar fatura.
        CUP.aplicar(actor, rec, "QADEZ")
        env.apply_db_context()
        cupom.write({"ativo":False})
        actor.apply_db_context()
        rec = M.browse([ped.id])
        assert CUP.recalcular(actor, rec)["removido"]
        assert M.browse([ped.id]).cupom_codigo is None
        assert M.browse([ped.id]).estado == "rascunho"
        env.apply_db_context()
        assert not env["fin.movimento"].search(Filter.eq("venda_id", ped.id))
