"""Devolução de Compra e Devolução de Venda: parcial, por item, com estoque, contabilidade, financeiro e dados da nota."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_estoque import servico as E
from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import estoque as FE
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.orm import Filter
from tests.test_entrada import _produto
from tests.test_fatura import _cliente, _partidas


def _entrada(env, prod, qtd, custo):
    from mooduo.addons.mooduo_entrada.importacao import ponto_padrao

    env["estoque.movimento"].create({"ponto_id": ponto_padrao(env).id, "produto_id": prod.id, "tipo": "entrada",
                                     "quantidade": D(str(qtd)), "custo_unitario": D(str(custo)), "origem": "teste",
                                     "criado_em": clock.now()})


def _venda(env, qtd=10, preco="10", custo="4.00", cliente=None):
    cli = cliente or _cliente(env)
    prod = _produto(env, f"DV-{qtd}-{preco}", valor_compra=D(custo))
    _entrada(env, prod, 20, custo)
    ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D(str(qtd)), "preco_unitario": D(preco)})]})
    fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
    return fat, prod, cli


def _linha(env, fat):
    return next(i["linha_id"] for i in DV.itens_devolviveis(env, fat.id))


def _por_conta(env, mov):
    out = {}
    for c, d, k, _t in _partidas(env, mov):
        out[c] = out.get(c, D("0")) + d - k
    return out


def _regime(env, regime):
    env["core.company"].browse([env.company_id]).write({"regime_tributario": regime})
    R.limpar_cache(env)


# --------------------------------------------------------------------------- devolução de venda
def test_devolucao_de_venda_parcial_volta_estoque_reverte_cmv_e_abate_o_titulo(make_env):
    with make_env("A") as env:
        fat, prod, _cli = _venda(env)                                          # 10 × 10 = 100, custo 4
        assert E.saldo(env, prod.id) == D("10")
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "3"}, "Produto com defeito")
        assert dev.tipo == "devolucao_venda" and dev.estado == "lancado" and dev.valor_total == D("30.00")
        assert dev.devolucao_de_id == fat.id and dev.venda_id is None and dev.finalidade_nfe == 4
        saldo = _por_conta(env, dev)
        assert saldo[F.conta_do_item(env, "devolucao_venda", prod.id).codigo] == D("30.00")                           # devoluções de vendas (dedução da receita)
        assert saldo[F.conta(env, "cmv").codigo] == D("-12.00") and saldo[F.conta(env, "estoque").codigo] == D("12.00")
        assert sum(saldo.values()) == D("0")
        assert E.saldo(env, prod.id) == D("13")                               # 3 voltaram
        [volta] = [m for m in env["estoque.movimento"].search(Filter.eq("origem_id", dev.id)) if m.origem == FE.ORIGEM_DEV_VENDA]
        assert volta.tipo == "entrada" and volta.quantidade == D("3") and volta.custo_unitario == D("4.000000")
        # financeiro: o título de 100 passa a dever 70 e a devolução nasce paga (compensada)
        [orig] = env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))
        assert orig.saldo == D("70.00") and orig.situacao == "aberta"
        [pdev] = env["fin.parcela"].search(Filter.eq("movimento_id", dev.id))
        assert pdev.valor == D("30.00") and pdev.situacao == "paga"
        # nota fiscal: finalidade 4, CFOP 1202 (mesma UF), item e valor
        nota = DV.dados_da_nota(env, dev.id)
        assert nota["finalidade"] == 4 and nota["tipo_operacao"] == "entrada" and nota["total"] == D("30.00")
        assert [i["cfop"] for i in nota["itens"]] == ["1202"] and nota["itens"][0]["quantidade"] == D("3")


def test_devolucao_nao_passa_do_faturado_e_a_ultima_fecha_o_valor_exato(make_env):
    with make_env("A") as env:
        fat, prod, _cli = _venda(env, qtd=3, preco="3.33", custo="1.00")       # 3 × 3,33 = 9,99
        lid = _linha(env, fat)
        d1 = DV.devolver(env, fat.id, {lid: "1"}, "Cliente desistiu")
        d2 = DV.devolver(env, fat.id, {lid: "1"}, "Cliente desistiu")
        with pytest.raises(DV.DevolucaoErro, match="só dá para devolver 1"):
            DV.devolver(env, fat.id, {lid: "2"}, "Cliente desistiu")
        d3 = DV.devolver(env, fat.id, {lid: "1"}, "Cliente desistiu")
        assert d1.valor_total + d2.valor_total + d3.valor_total == D("9.99")   # sem sobra de centavo
        with pytest.raises(DV.DevolucaoErro, match="só dá para devolver 0"):
            DV.devolver(env, fat.id, {lid: "1"}, "Cliente desistiu")
        assert E.saldo(env, prod.id) == D("20")                                # tudo voltou


def test_motivo_item_e_fatura_em_vigor_sao_obrigatorios(make_env):
    with make_env("A") as env:
        fat, _prod, _cli = _venda(env)
        lid = _linha(env, fat)
        with pytest.raises(DV.DevolucaoErro, match="motivo"):
            DV.devolver(env, fat.id, {lid: "1"}, "")
        with pytest.raises(DV.DevolucaoErro, match="pelo menos um item"):
            DV.devolver(env, fat.id, {}, "Defeito de fabrica")
        with pytest.raises(DV.DevolucaoErro, match="maior que zero"):
            DV.devolver(env, fat.id, {lid: "0"}, "Defeito de fabrica")
        F.estornar_movimento(env, fat)
        with pytest.raises(DV.DevolucaoErro, match="em vigor"):
            DV.devolver(env, fat.id, {lid: "1"}, "Defeito de fabrica")


def test_fatura_ja_recebida_gera_titulo_da_devolucao_em_aberto(make_env):
    with make_env("A") as env:
        fat, _prod, _cli = _venda(env)
        dia = F.diarios_de_pagamento(env)[0]
        contra = next(ln for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", fat.id)) if ln.tipo_linha == "contrapartida")
        F.pagar_ou_receber(env, contra.id, dia.id)                             # recebeu os 100
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "2"}, "Produto errado")
        [p] = env["fin.parcela"].search(Filter.eq("movimento_id", dev.id))
        assert p.valor == D("20.00") and p.situacao == "aberta" and p.saldo == D("20.00")   # devolver o dinheiro ou crédito


def test_estornar_a_devolucao_desfaz_estoque_titulo_e_contabilidade(make_env):
    with make_env("A") as env:
        fat, prod, _cli = _venda(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "4"}, "Produto com defeito")
        assert E.saldo(env, prod.id) == D("14")
        rev = DV.estornar_devolucao(env, dev.id)
        assert env["fin.movimento"].browse([dev.id]).estornado and rev.estorno_de == dev.id
        assert E.saldo(env, prod.id) == D("10")                                # saiu de novo
        [orig] = env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))
        assert orig.saldo == D("100.00") and orig.situacao == "aberta" and orig.pago == D("0")
        assert all(p.situacao == "cancelada" for p in env["fin.parcela"].search(Filter.eq("movimento_id", rev.id)))
        with pytest.raises(DV.DevolucaoErro, match="já foi estornada"):
            DV.estornar_devolucao(env, dev.id)
        assert DV.itens_devolviveis(env, fat.id)[0]["disponivel"] == D("10")   # dá para devolver de novo


def test_cfop_de_devolucao_por_uf_e_substituicao_tributaria():
    assert DV.cfop_devolucao("compra", True, False) == "5202" and DV.cfop_devolucao("compra", False, False) == "6202"
    assert DV.cfop_devolucao("compra", True, True) == "5411" and DV.cfop_devolucao("compra", False, True) == "6411"
    assert DV.cfop_devolucao("venda", True, False) == "1202" and DV.cfop_devolucao("venda", False, False) == "2202"
    assert DV.cfop_devolucao("venda", True, True) == "1411" and DV.cfop_devolucao("venda", False, True) == "2411"


def test_devolucao_de_venda_para_outra_uf_usa_2202(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        cli.write({"estado": "SP"})
        env["core.company"].browse([env.company_id]).write({"uf": "AM"})
        fat, _prod, _cli = _venda(env, cliente=cli)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "1"}, "Produto com defeito")
        assert [i["cfop"] for i in DV.dados_da_nota(env, dev.id)["itens"]] == ["2202"]


# --------------------------------------------------------------------------- devolução de compra
def _compra_com_credito(env):
    """NF-e de entrada confirmada no regime normal, com crédito de ICMS, PIS e COFINS na fatura de fornecedor."""
    from tests.test_entrada import I, _config, _fornecedor, _grupo_dos_ncms, _itens, nfe_xml
    from tests.test_entrada import _regime as _definir_regime

    _fornecedor(env)
    _definir_regime(env, "normal")
    _grupo_dos_ncms(env)
    _config(env, entrada__aproveitar_credito_icms="1", entrada__aproveitar_credito_pis_cofins="1")
    grupo = env["fiscal.grupo_tributacao"].create({"nome": "Grupo com crédito", "pis_cst_entrada": "50", "cofins_cst_entrada": "50",
                                                   "pis_percentual_entrada": D("1.65"), "cofins_percentual_entrada": D("7.60")})
    nota = I.abrir_de_xml(env, nfe_xml())
    I.cadastrar_todos_os_produtos(env, nota)
    for it in _itens(env, nota).values():
        env["core.produto"].browse([it.produto_id]).write({"grupo_tributacao_id": grupo.id})
    nota = env["entrada.nota"].browse([nota.id])
    I.recalcular_nota(env, nota)
    nota = I.confirmar(env, I.configurar(env, nota, cfop_entrada="1102"))
    fat = env["fin.movimento"].browse([nota.movimento_id])
    item = next(i for i in DV.itens_devolviveis(env, fat.id)
                if env["fin.movimento_linha"].browse([i["linha_id"]]).icms_credito > 0)
    return nota, fat, item, env["fin.movimento_linha"].browse([item["linha_id"]])


def _imposto_por_conta(env, mov, item=None):
    """Soma débito − crédito das partidas de imposto da fatura, por conta (a conta de estoque fica de fora)."""
    out = {}
    for ln in env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", mov.id), Filter.eq("tipo_linha", "imposto")), limit=500):
        if item is not None and not 8000 + item.sequencia <= ln.sequencia < 8010 + item.sequencia:
            continue
        codigo = env["fin.conta"].browse([ln.conta_id]).codigo
        out[codigo] = out.get(codigo, D("0")) + ln.debito - ln.credito
    return {c: v for c, v in out.items() if c != F.conta(env, "estoque").codigo and v != 0}


def test_devolucao_de_compra_sai_do_estoque_estorna_credito_e_abate_a_duplicata(make_env):
    with make_env("A") as env:
        nota, fat, item, orig = _compra_com_credito(env)
        assert orig.icms_credito > 0
        antes = E.saldo(env, item["produto_id"])
        metade = item["faturado"] / 2
        dev = DV.devolver(env, fat.id, {item["linha_id"]: str(metade)}, "Mercadoria com defeito")
        assert dev.tipo == "devolucao_compra" and dev.estado == "lancado" and dev.compra_id is None
        assert dev.chave_referenciada == nota.chave and dev.finalidade_nfe == 4
        assert E.saldo(env, item["produto_id"]) == antes - metade             # saiu do estoque
        valor = DV._q(item["valor"] / 2)
        saldo = _por_conta(env, dev)
        # o que a compra lançou de imposto sobre o item volta pela metade, conta a conta (créditos e, se houver, ST/DIFAL)
        original = _imposto_por_conta(env, fat, orig)
        assert original and F.conta(env, "icms_recuperar").codigo in original
        for codigo, liquido in original.items():
            assert saldo[codigo] == -DV._q(liquido / 2) or abs(saldo[codigo] + liquido / 2) <= D("0.01")
        assert sum(saldo.values()) == D("0")
        # duplicata: abate as parcelas abertas, a mais antiga primeiro, pelo valor devolvido
        assert sum(p.pago for p in env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))) == valor
        [primeira, _segunda] = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id), order="numero"))
        assert primeira.pago > 0
        assert [i["cfop"] for i in DV.dados_da_nota(env, dev.id)["itens"]] == ["5202"]
        assert DV.dados_da_nota(env, dev.id)["tipo_operacao"] == "saida"
        # estornar a devolução devolve tudo ao que era
        DV.estornar_devolucao(env, dev.id)
        assert E.saldo(env, item["produto_id"]) == antes
        assert sum(p.pago for p in env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))) == D("0")


def test_compra_avulsa_so_devolve_o_que_foi_recebido_e_a_fatura_da_entrada_no_estoque(make_env):
    with make_env("A") as env:
        prod = _produto(env, "DV-COMPRA", valor_compra=D("5.00"))
        forn = env["core.parceiro"].create({"nome": "Fornecedor", "tipo_pessoa": "juridica", "eh_fornecedor": True})
        ped = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("10"), "preco_unitario": D("5.00")})]})
        fat = F.confirmar_compra(env, ped, gerar_fatura=True)
        fat = F.lancar(env, fat)
        assert E.saldo(env, prod.id) == D("10")                                # fatura avulsa deu entrada
        [vol] = [m for m in env["estoque.movimento"].search(Filter.eq("origem_id", fat.id)) if m.origem == FE.ORIGEM_COMPRA]
        assert vol.quantidade == D("10") and vol.custo_unitario == D("5.000000")
        car = env["ped.carrinho"].search(Filter.eq("compra_id", ped.id), limit=1)
        item = DV.itens_devolviveis(env, fat.id)[0]
        assert item["recebido"] == D("0") and item["disponivel"] == D("0")     # nada recebido ainda
        with pytest.raises(DV.DevolucaoErro, match="só dá para devolver 0"):
            DV.devolver(env, fat.id, {item["linha_id"]: "1"}, "Mercadoria errada")
        F.registrar_no_carrinho(env, car, {i.id: D("6") for i in env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id))})
        dev = DV.devolver(env, fat.id, {item["linha_id"]: "4"}, "Mercadoria errada")
        assert dev.valor_total == D("20.00") and E.saldo(env, prod.id) == D("6")
        saldo = _por_conta(env, dev)
        assert saldo[F.conta(env, "estoque").codigo] == D("-20.00")
        assert [i["cfop"] for i in DV.dados_da_nota(env, dev.id)["itens"]] == ["5202"]
        with pytest.raises(DV.DevolucaoErro, match="só dá para devolver 2"):
            DV.devolver(env, fat.id, {item["linha_id"]: "3"}, "Mercadoria errada")


def test_estoque_nao_aceita_mais_devolucao_solta_e_a_compra_manual_pede_custo_certo(make_env):
    with make_env("A") as env:
        prod = _produto(env, "DV-SOLTA", valor_compra=D("4.00"))
        with pytest.raises(E.EstoqueErro, match="Devolução de Compra"):
            E.lancar(env, produto_id=prod.id, tipo="entrada", quantidade_=D("1"), motivo="devolucao")
        assert "devolucao" not in {k for k, _ in E.MOTIVOS["entrada"]}
        with pytest.raises(E.EstoqueErro, match="só se informa na entrada por compra"):
            E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("1"), motivo="entrega", custo_unitario=D("1"))
        assert E.custo_informado("1.250,75") == D("1250.75") and E.custo_informado("") is None
        with pytest.raises(E.EstoqueErro):
            E.custo_informado("0")


# --------------------------------------------------------------------------- telas e menus
def test_menus_rotas_e_telas_da_devolucao_ficam_em_vendas_e_compras_nao_no_estoque():
    from mooduo.web import app as web

    apps = {a["key"]: a for a in web.APPS}
    assert ("Devolução de Venda", "/financeiro/movimentos?f=devolucoes_venda&app=vendas") in apps["vendas"]["menus"]
    assert ("Devoluções de compra", "/financeiro/movimentos?f=devolucoes_compra&app=compras") in apps["compras"]["menus"]
    assert "/devolucao-venda" in apps["vendas"]["prefixes"] and "/devolucao-compra" in apps["compras"]["prefixes"]
    assert not any("evolu" in rotulo for rotulo, _ in apps["estoque"]["menus"])
    from mooduo.web import devolucao_web

    assert web._devolucao_router is devolucao_web.router                     # ligado ao app, sem depender do Estoque
    caminhos = {r.path for r in devolucao_web.router.routes}
    for c in ("/devolucao-venda", "/devolucao-compra", "/vendas/{rid}/devolucao", "/compras/{rid}/devolucao",
              "/devolucao-venda/nova/{fid}", "/devolucao-compra/nova/{fid}"):
        assert c in caminhos
    for tela in ("devolucao_form.html", "estoque_lancar.html", "pdv_terminais.html", "_pdv_terminal.html"):
        web.templates.env.get_template(tela)
    with pytest.raises(Exception):                                            # a lista é a padrão de faturas, não uma tela própria
        web.templates.env.get_template("devolucao_lista.html")
    from pathlib import Path

    from mooduo import views

    todas = views.file_views(Path(web.__file__).resolve().parents[1] / "addons")
    arch, _prim, exts = views.resolve(None, "fin.movimento", "search", views=todas)           # base + extensão herdada
    assert {"devolucoes_venda", "devolucoes_compra", "vendas"} <= {f.get("name") for f in arch.iter("filter")}
    assert any(e.xml_id == "mooduo_fatura.movimento_search_devolucao" for e in exts)


def test_botoes_levam_a_devolucao_do_modulo(make_env):
    from mooduo.web import fatura_web as W

    with make_env("A") as env:
        fat, _prod, _cli = _venda(env)
        rotulos = {b["label"]: b["url"] for b in W.botoes_movimento(env["fin.movimento"].browse([fat.id]))}
        assert rotulos["Devolução de Venda"] == f"/devolucao-venda/nova/{fat.id}"
        ped = env["venda.pedido"].browse([fat.venda_id])
        assert {b["label"]: b["url"] for b in W.botoes_venda(ped)}["Devolução de Venda"] == f"/vendas/{ped.id}/devolucao"
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "1"}, "Produto com defeito")
        assert [b["label"] for b in W.botoes_movimento(env["fin.movimento"].browse([dev.id]))][:2] == ["Ver fatura original", "Estornar"]
