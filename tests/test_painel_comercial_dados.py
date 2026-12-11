"""O painel não ignora os filtros da Lista nem aproxima o valor final."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from psycopg import sql

from mooduo.orm import Filter
from mooduo.web.painel_comercial_dados import dados


@pytest.mark.parametrize("model,campo_resp", [("venda.pedido", "vendedor_id"), ("compra.pedido", "comprador_id")])
def test_dados_conferem_total_do_pedido_e_recorte(make_env, model, campo_resp):
    ref = uuid.uuid4().hex
    dia = dt.date(2026, 12, 5)
    with make_env("A", allowed="AB") as env:
        responsavel = env["core.parceiro"].create({"nome": f"Operador teste {ref}", "ativo": True,
                                                    "eh_funcionario": True, "eh_comprador": True, "eh_vendedor": True})
        base = {"ref": ref, "data": dia, campo_resp: responsavel.id, "desconto_percentual": "7.5",
                "item_ids": [("create", {"descricao": "Fictício", "quantidade": "1.005", "preco_unitario": "50.135",
                                         "desconto": "9.5"})]}
        pedidos = {e: env[model].create(base) for e in ("rascunho", "confirmado", "faturado", "cancelado")}
        # Monte os estados sintéticos depois dos itens, sem gerar faturas ou movimentos.
        for estado, r in pedidos.items():
            env.conn.execute(sql.SQL("UPDATE {} SET estado=%s WHERE id=%s").format(sql.Identifier(r._table)),
                             (estado, r.id))
        env[model].create({**base, "data": dia + dt.timedelta(days=1)})
        recorte = Filter.and_(Filter.eq("ref", ref), Filter.eq("data", dia), Filter.eq("company_id", env.company_id))
        r = dados(env, model, recorte, lambda **kw: kw)
        assert [c["valor"] for c in r["cards"][:2]] == [4, 1]
        for i, e in ((2, "confirmado"), (3, "faturado")):
            assert r["cards"][i]["valor"] == env[model].browse(pedidos[e].id).total
            assert isinstance(r["cards"][i]["valor"], Decimal)
            assert r["cards"][i]["href"] == {"estado": e}
        assert [x["numero"] for x in r["graficos"][0]["itens"]] == [1, 1, 1, 1]
        [ponto] = r["graficos"][1]["itens"]
        assert ponto["numero"] == 4 and ponto["href"] == {"dia": "2026-12-05"}
        [pessoa] = r["graficos"][2]["itens"]
        assert pessoa["rotulo"] == responsavel.nome and pessoa["href"] == {"responsavel": str(responsavel.id)}
        vazio = dados(env, model, Filter.eq("ref", "inexistente"), lambda **kw: kw)
        assert [c["valor"] for c in vazio["cards"]] == [0, 0, 0, 0]
        assert all(not g["itens"] for g in vazio["graficos"])
