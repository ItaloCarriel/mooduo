"""O número do documento segue a empresa do documento, não a empresa ativa.

Pedido da filial confirmado com a matriz ativa usa a sequência da filial (e o carrinho nasce na filial)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_settings import sequencia as S
from mooduo.orm import Filter
from tests.test_entrada import _produto


def _seq(env, codigo):
    return env["settings.sequencia"].search(Filter.and_(Filter.eq("codigo", codigo),
                                                        Filter.eq("company_id", env.company_id)), limit=1)


def test_pedido_da_filial_confirmado_com_a_matriz_ativa_usa_a_sequencia_da_filial(make_env, companies):
    matriz, filial = companies["A"], companies["B"]
    data_pedido = dt.date(2026, 11, 24)
    # O período configurado é o da data do pedido, não o ano do relógio da CI.
    periodo = S.periodo("ano", data_pedido)
    with make_env("B", allowed="AB") as env_filial:
        S.obter(env_filial, "venda.pedido").write({"prefixo": "FIL/{ano}/", "proximo": 50, "periodo_atual": periodo})
        cli = env_filial["core.parceiro"].create({"nome": "Cliente da filial", "tipo_pessoa": "fisica", "eh_cliente": True})
        prod = _produto(env_filial, "FIL-1", valor_compra=D("4.00"))
        ped = env_filial["venda.pedido"].create({"parceiro_id": cli.id, "data": data_pedido, "item_ids": [
            ("create", {"produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("10")})]})
        env_matriz = env_filial.with_company(matriz)                 # o usuário troca para a matriz e confirma
        S.obter(env_matriz, "venda.pedido").write({"prefixo": "MAT/{ano}/", "proximo": 7, "periodo_atual": periodo})
        ped = F.confirmar_venda(env_matriz, ped)
        assert ped.company_id == filial and ped.nome == "FIL/2026/00050"
        assert _seq(env_filial, "venda.pedido").proximo == 51
        assert _seq(env_matriz, "venda.pedido").proximo == 7          # a sequência da matriz não andou
        car = env_filial["ped.carrinho"].search(Filter.eq("venda_id", ped.id), limit=1)
        assert car and car.company_id == filial


def test_proximo_com_company_id_usa_a_sequencia_daquela_empresa(make_env, companies):
    with make_env("A", allowed="AB") as env:
        a = S.proximo(env, "teste.emp", dt.date(2026, 1, 1))
        b = S.proximo(env, "teste.emp", dt.date(2026, 1, 1), company_id=companies["B"])
        b2 = S.proximo(env, "teste.emp", dt.date(2026, 1, 1), company_id=str(companies["B"]))
        assert (a, b, b2) == ("00001", "00001", "00002")
        assert S.na_empresa(env, None) is env and S.na_empresa(env, companies["A"]) is env
