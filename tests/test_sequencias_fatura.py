"""Pedido de venda numerado pela sequência configurada (depende do módulo mooduo_fatura)."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import datetime as dt

from mooduo.addons.mooduo_settings import sequencia as S


def test_pedido_de_venda_usa_a_sequencia_configurada(make_env):
    from mooduo.addons.mooduo_fatura import servico as F
    from mooduo.orm import Filter

    with make_env("A") as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Seq"})
        prod = env["core.produto"].create({"sku": "SEQ-1", "nome": "Produto"})
        S.garantir_padroes(env)
        seq = env["settings.sequencia"].search(Filter.eq("codigo", "venda.pedido"), limit=1)
        assert seq and seq.prefixo == "PED/{ano}/"
        seq.write({"prefixo": "VD-", "digitos": 6, "reiniciar": "nunca", "proximo": 100})
        p = env["venda.pedido"].create({"parceiro_id": cli.id, "data": dt.date(2026, 4, 1)})
        env["venda.item"].create({"pedido_id": p.id, "produto_id": prod.id, "descricao": "x", "quantidade": 1, "preco_unitario": 10})
        p = F.confirmar_venda(env, env["venda.pedido"].browse([p.id]))
        assert p.nome == "VD-000100"


def test_pedidos_em_rascunho_abrem_a_janela_de_produtos():
    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.web.app import app
    from mooduo.orm import Filter

    with TestClient(app) as web:
        web.post("/login", data={"login": "ana", "senha": "mooduo"})
        for base in ("/vendas", "/compras"):
            novo = web.get(f"{base}/novo")
            assert novo.status_code == 200
            assert 'data-grid-pick="produto_id"' in novo.text and "Valor final" in novo.text and "Subtotal" in novo.text, base
        busca = web.get("/selecionar/core.produto?q=").json()
        assert "itens" in busca


def test_confirmar_e_faturar_comissao_bloqueio_e_impressao(make_env):
    from decimal import Decimal as D

    import pytest
    from fastapi.testclient import TestClient

    from mooduo.addons.mooduo_fatura import servico as F
    from mooduo.web.app import app

    with make_env("A") as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Fluxo"})
        bloqueado = env["core.parceiro"].create({"nome": "Cliente Bloqueado", "solicitar_autorizacao_venda": True})
        vend = env["core.parceiro"].create({"nome": "Vendedor Fluxo"})
        prod = env["core.produto"].create({"sku": "FLX-1", "nome": "Prod", "preco_base": D("40")})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "vendedor_id": vend.id, "comissao_percentual": D("5"),
                                          "data": dt.date(2026, 4, 1)})
        env["venda.item"].create({"pedido_id": ped.id, "produto_id": prod.id, "quantidade": 3})
        ped = env["venda.pedido"].browse([ped.id])
        assert ped.total == D("120.00") and ped.comissao_valor == D("6.00")
        mov = F.confirmar_e_faturar_venda(env, ped)
        assert mov.valor_total == D("120.00") and env["venda.pedido"].browse([ped.id]).nome
        ruim = env["venda.pedido"].create({"parceiro_id": bloqueado.id})
        env["venda.item"].create({"pedido_id": ruim.id, "produto_id": prod.id, "quantidade": 1})
        with pytest.raises(F.FaturaErro, match="bloqueado"):
            F.confirmar_venda(env, env["venda.pedido"].browse([ruim.id]))


def test_fatura_gera_parcelas_pela_condicao_e_confere_a_soma(make_env):
    from decimal import Decimal as D

    import pytest

    from mooduo.addons.mooduo_fatura import servico as F
    from mooduo.addons.mooduo_settings import pagamento as P
    from mooduo.orm import Filter

    with make_env("A") as env:
        P.garantir_padroes(env)
        cond = env["pgto.condicao"].search(Filter.eq("nome", "30/60/90 dias"), limit=1)
        forma = env["pgto.forma"].search(Filter.eq("nome", "Boleto"), limit=1)
        cli = env["core.parceiro"].create({"nome": "Cliente Parcelas"})
        prod = env["core.produto"].create({"sku": "PAR-1", "nome": "P", "preco_base": D("100")})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "condicao_id": cond.id, "forma_pagamento_id": forma.id,
                                          "data": dt.date(2026, 1, 31)})
        env["venda.item"].create({"pedido_id": ped.id, "produto_id": prod.id, "quantidade": 1})
        mov = F.confirmar_e_faturar_venda(env, env["venda.pedido"].browse([ped.id]))
        ps = list(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), order="numero"))
        assert [p.valor for p in ps] == [D("33.33"), D("33.33"), D("33.34")]
        assert ps[0].vencimento == dt.date(2026, 3, 2) and ps[0].forma_id == forma.id
        mov = env["fin.movimento"].browse([mov.id])
        assert mov.data_vencimento == dt.date(2026, 3, 2) and mov.condicao_id == cond.id
        ps[0].write({"valor": D("40.00")})                       # parcela mexida: a soma não bate
        with pytest.raises(F.FaturaErro, match="parcelas somam"):
            F.lancar(env, mov)


def test_contrapartida_usa_a_conta_do_proprio_parceiro(make_env):
    from decimal import Decimal as D

    from mooduo.addons.mooduo_fatura import servico as F
    from mooduo.orm import Filter

    with make_env("A") as env:
        c_rec = env["fin.conta"].create({"codigo": "1.1.02.001.900", "nome": "CLIENTE CONTA PROPRIA", "tipo": "asset_receivable"})
        c_pag = env["fin.conta"].create({"codigo": "2.1.01.001.900", "nome": "FORNECEDOR CONTA PROPRIA", "tipo": "liability_payable"})
        cli = env["core.parceiro"].create({"nome": "Parceiro Contas", "conta_recebimento_id": c_rec.id, "conta_pagamento_id": c_pag.id})
        prod = env["core.produto"].create({"sku": "CTA-1", "nome": "P", "preco_base": D("10")})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "data": dt.date(2026, 4, 1)})
        env["venda.item"].create({"pedido_id": ped.id, "produto_id": prod.id, "quantidade": 2})
        mov = F.confirmar_e_faturar_venda(env, env["venda.pedido"].browse([ped.id]))
        F.lancar(env, mov)
        contra = [ln for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id)) if ln.tipo_linha == "contrapartida"]
        assert [ln.conta_id for ln in contra] == [c_rec.id]          # venda: conta de recebimento do cliente
        assert F.conta_do_parceiro(env, cli.id, "pagar").id == c_pag.id   # compra: conta de pagamento do fornecedor


def test_botao_faturas_do_pedido_abre_a_fatura(conn, companies):
    from decimal import Decimal as D

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_fatura import servico as F
    from mooduo.web.app import app

    def amb():
        return db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]])

    with amb() as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Botao"})
        prod = env["core.produto"].create({"sku": "BTN-1", "nome": "P", "preco_base": D("5")})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "data": dt.date(2026, 4, 1)})
        env["venda.item"].create({"pedido_id": ped.id, "produto_id": prod.id, "quantidade": 1})
        mov = F.confirmar_e_faturar_venda(env, env["venda.pedido"].browse([ped.id]))
        pid, mid, cid, prid = str(ped.id), str(mov.id), str(cli.id), str(prod.id)
    try:
        with TestClient(app) as web:
            web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            assert 'href="/vendas/' + pid + '/faturas"' in web.get(f"/vendas/{pid}").text
            r = web.get(f"/vendas/{pid}/faturas", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/financeiro/movimentos/{mid}"
    finally:
        with amb() as env:
            for tabela, rid in (("fin_movimento", mid), ("venda_pedido", pid), ("core_produto", prid), ("core_parceiro", cid)):
                env.conn.execute(f"DELETE FROM {tabela} WHERE id = %s", (rid,))


def test_contabilizacao_soma_debitos_e_creditos(make_env):
    from decimal import Decimal as D

    from mooduo.addons.mooduo_fatura import servico as F

    with make_env("A") as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Contab"})
        prod = env["core.produto"].create({"sku": "CTB-1", "nome": "P", "preco_base": D("150"), "valor_compra": D("30")})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "data": dt.date(2026, 4, 1)})
        env["venda.item"].create({"pedido_id": ped.id, "produto_id": prod.id, "quantidade": 1})
        mov = F.lancar(env, F.confirmar_e_faturar_venda(env, env["venda.pedido"].browse([ped.id])))
        mov = env["fin.movimento"].browse([mov.id])
        assert mov.total_debito == mov.total_credito and mov.diferenca == D("0")
        assert mov.total_debito >= D("150.00")                      # receita × clientes (mais custo × estoque)
