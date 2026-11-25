"""Fatura (account.move), pedido de venda, pedido de compra e lançamento.

A nota de entrada confirmada gera a compra, e a compra gera a fatura ligada a ela.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_entrada import importacao as I
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from tests.test_entrada import _confirmada, _fornecedor, _produto, nfe_xml


def _partidas(env, mov):
    out = []
    for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id), order="sequencia"):
        conta = env["fin.conta"].browse([ln.conta_id]) if ln.conta_id else None
        out.append((conta.codigo if conta else None, ln.debito or D("0"), ln.credito or D("0"), ln.tipo_linha))
    return out


def _cliente(env):
    return env["core.parceiro"].create({"nome": "Cliente da venda", "tipo_pessoa": "fisica", "eh_cliente": True})


def test_lancamento_precisa_fechar_e_trava_depois(make_env):
    with make_env("A") as env:
        estoque, receita = F.conta(env, "estoque"), F.conta(env, "receita")
        mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "Ajuste", "linha_ids": [
            ("create", {"conta_id": estoque.id, "nome": "Entra", "debito": D("15.00")}),
            ("create", {"conta_id": receita.id, "nome": "Sai", "credito": D("15.00")}),
        ]})
        mov = F.lancar(env, mov)
        assert mov.estado == "lancado" and mov.nome.startswith("LCT/") and mov.valor_total == D("15.00")
        assert sum(d for _c, d, _k, _t in _partidas(env, mov)) == sum(c for _c, _d, c, _t in _partidas(env, mov)) == D("15.00")
        with pytest.raises(F.FaturaErro, match="já confirmado"):
            mov.write({"ref": "outro"})
        torto = env["fin.movimento"].create({"tipo": "lancamento", "linha_ids": [
            ("create", {"conta_id": estoque.id, "debito": D("10")}),
            ("create", {"conta_id": receita.id, "credito": D("4")}),
        ]})
        with pytest.raises(F.FaturaErro, match="não fecham"):
            F.lancar(env, torto)
        assert env["fin.movimento"].browse([torto.id]).estado == "rascunho"


def test_venda_confirma_e_lancar_gera_receber_receita_e_custo(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        prod = _produto(env, "VENDA-1", valor_compra=D("4.00"))
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "ref": "PV", "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item vendido", "quantidade": D("3"), "preco_unitario": D("10"),
        })]})
        ped = F.confirmar_venda(env, ped)
        assert ped.estado == "confirmado" and ped.nome.startswith("PED/")
        assert env["fin.movimento"].search_count(Filter.eq("venda_id", ped.id)) == 0
        fat = F.lancar(env, F.faturar_venda(env, ped))
        assert fat.tipo == "venda" and fat.estado == "lancado" and fat.origem == ped.nome and fat.valor_total == D("30.00")
        assert env["venda.pedido"].browse([ped.id]).estado == "faturado"
        por_conta = {}
        for codigo, debito, credito, _tipo in _partidas(env, fat):
            por_conta.setdefault(codigo, [D("0"), D("0")])
            por_conta[codigo][0] += debito
            por_conta[codigo][1] += credito
        assert por_conta["3.1.01.001.001"] == [D("0"), D("30.00")]          # receita
        cod_cli = env["fin.conta"].browse([env["core.parceiro"].browse([cli.id]).conta_recebimento_id]).codigo                  # conta de recebimento do cliente
        assert por_conta[cod_cli] == [D("30.00"), D("0")]
        assert por_conta["4.1.01.001.001"] == [D("12.00"), D("0")]          # CMV
        assert por_conta["1.1.02.008.001"] == [D("0"), D("12.00")]          # estoque


def test_compra_confirmada_gera_fatura_de_fornecedor(make_env):
    with make_env("A") as env:
        forn = _fornecedor(env)
        prod = _produto(env, "COMP-1")
        ped = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Mercadoria", "quantidade": D("2"), "preco_unitario": D("10"),
        })]})
        fat = F.confirmar_compra(env, ped)
        assert fat.tipo == "compra" and fat.estado == "rascunho" and fat.compra_id == ped.id
        assert env["compra.pedido"].browse([ped.id]).estado == "confirmado"
        fat = F.lancar(env, fat)
        assert fat.estado == "lancado" and fat.valor_total == D("20.00")
        assert env["compra.pedido"].browse([ped.id]).estado == "faturado"
        codigos = {(c, d, k) for c, d, k, _t in _partidas(env, fat)}
        assert ("1.1.02.008.001", D("20.00"), D("0")) in codigos
        cod_forn = env["fin.conta"].browse([env["core.parceiro"].browse([forn.id]).conta_pagamento_id]).codigo                  # conta de pagamento do fornecedor
        assert (cod_forn, D("0"), D("20.00")) in codigos


def test_entrada_confirmada_gera_compra_e_fatura_ligada(make_env):
    with make_env("A") as env:
        nota, _prod = _confirmada(env)
        ped = env["compra.pedido"].browse([nota.compra_id])
        fat = env["fin.movimento"].browse([nota.movimento_id])
        assert ped.estado == "faturado" and ped.nota_entrada_id == nota.id and ped.chave == nota.chave
        assert ped.parceiro_id == nota.fornecedor_id and ped.ref == nota.numero and ped.forma_pagamento_id
        itens = list(env["compra.item"].search(Filter.eq("pedido_id", ped.id), order="sequencia"))
        assert len(itens) == 2 and all(it.produto_id and it.quantidade and it.preco_unitario and it.descricao for it in itens)
        assert fat.tipo == "compra" and fat.estado == "lancado" and fat.compra_id == ped.id
        assert fat.forma_pagamento_id == ped.forma_pagamento_id
        parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id), order="numero"))
        assert [(p.valor, str(p.vencimento)) for p in parcelas] == [(D("563.75"), "2026-10-14"), (D("563.75"), "2026-11-14")]
        assert fat.origem == ped.nome and fat.valor_total == D("1127.50")
        linhas = [ln for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", fat.id), order="sequencia")]
        dups = [(ln.credito, str(ln.vencimento)) for ln in linhas if ln.tipo_linha == "contrapartida"]
        assert dups == [(D("563.75"), "2026-10-14"), (D("563.75"), "2026-11-14")]
        assert sum(ln.debito for ln in linhas) == sum(ln.credito for ln in linhas) == D("1127.50")
        nota = I.estornar(env, nota)
        assert nota.estado == "estornada"
        assert env["compra.pedido"].browse([ped.id]).estado == "cancelado"
        assert env["fin.movimento"].browse([fat.id]).estornado
        rev = env["fin.movimento"].search(Filter.eq("estorno_de", fat.id), limit=1)
        assert rev.tipo == "devolucao_compra" and rev.estado == "lancado"
        assert sum(ln.debito for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", rev.id))) == D("1127.50")


def test_fatura_adiada_deixa_a_compra_sem_fatura_ate_pedir(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        _produto(env, "ADIA-FAT", gtin="7891000100103")
        nota = I.abrir_de_xml(env, nfe_xml())
        I.cadastrar_produto_do_item(env, nota, {i.n: i for i in env["entrada.item"].search(Filter.eq("nota_id", nota.id))}[2],
                                    sku="SAL-ADIA")
        nota = I.confirmar(env, I.configurar(env, nota, cfop_entrada="1102", fatura_adiada=True))
        assert nota.compra_id and not nota.movimento_id
        assert env["fin.movimento"].search_count(Filter.eq("compra_id", nota.compra_id)) == 0
        assert env["compra.pedido"].browse([nota.compra_id]).estado == "confirmado"
        I.gerar_fatura_adiada(env, nota)
        nota = env["entrada.nota"].browse([nota.id])
        assert not nota.fatura_adiada and nota.movimento_id
        assert env["fin.movimento"].browse([nota.movimento_id]).estado == "lancado"
        assert env["entrada.parcela"].search_count(Filter.eq("chave", nota.chave)) == 2


def test_fatura_da_empresa_a_nao_aparece_na_b(make_env, companies):
    with make_env("A") as env:
        nota, _prod = _confirmada(env)
        from mooduo.orm import Environment

        outra = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]],
                            node_id=env.node_id, node_tag=env.node_tag)
        outra.apply_db_context()
        assert outra["compra.pedido"].search_count(Filter.eq("id", nota.compra_id)) == 0
        assert outra["fin.movimento"].search_count(Filter.eq("id", nota.movimento_id)) == 0
        env.apply_db_context()
        assert env["compra.pedido"].search_count(Filter.eq("id", nota.compra_id)) == 1


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_menus_de_venda_compra_e_lancamento(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    vendas = web.get("/vendas")
    assert vendas.status_code == 200
    assert "Pedidos de venda" in vendas.text and 'class="o-menu-brand"' in vendas.text and ">Vendas<" in vendas.text
    compras = web.get("/compras")
    assert compras.status_code == 200 and "Pedidos de compra" in compras.text and ">Compras<" in compras.text
    fin = web.get("/financeiro/contas")
    assert "Faturas de cliente" in fin.text and "Faturas de fornecedor" in fin.text and "Lançamentos" in fin.text
    assert "Pedidos de venda" not in fin.text and "Pedidos de compra" not in fin.text
    lista = web.get("/financeiro/movimentos?f=lancamentos")
    assert lista.status_code == 200 and "Lançamentos" in lista.text
    novo = web.get("/financeiro/movimentos/novo?filtro=compras").text
    assert "Fatura de fornecedor" in novo and "Contabilizações" in novo and "Parcelamento" in novo and "Produtos/Serviços" in novo


def test_contas_do_tipo_de_produto_valem_na_venda_e_na_compra(make_env):
    """Receita, CMV e estoque vêm do tipo do cadastro do produto (e não das contas padrão)."""
    with make_env("A") as env:
        rec = env["fin.conta"].create({"codigo": "3.9.99.001.001", "nome": "Receita do tipo", "tipo": "income"})
        cmv = env["fin.conta"].create({"codigo": "4.9.99.001.001", "nome": "CMV do tipo", "tipo": "expense_direct_cost"})
        est = env["fin.conta"].create({"codigo": "1.9.99.001.001", "nome": "Estoque do tipo", "tipo": "asset_current"})
        tipo = env["catalogo.tipo_produto"].create({"nome": "Tipo de teste", "conta_receita_id": rec.id,
                                                    "conta_cmv_id": cmv.id, "conta_estoque_id": est.id})
        prod = _produto(env, "TIPO-CONTAS", valor_compra=D("4.00"), tipo_produto=tipo.id)
        cli = _cliente(env)
        ped = F.confirmar_venda(env, env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("3"), "preco_unitario": D("10")})]}))
        venda = F.lancar(env, F.faturar_venda(env, ped))
        pv = {c: (d, k) for c, d, k, _t in _partidas(env, venda)}
        assert pv["3.9.99.001.001"] == (D("0"), D("30.00"))                  # receita do tipo
        assert pv["4.9.99.001.001"] == (D("12.00"), D("0"))                  # CMV do tipo (débito)
        assert pv["1.9.99.001.001"] == (D("0"), D("12.00"))                  # estoque do tipo (crédito)
        forn = _fornecedor(env)
        compra = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("2"), "preco_unitario": D("5")})]})
        fat = F.lancar(env, F.confirmar_compra(env, compra))      # confirmar a compra já devolve a fatura
        pc = {c: (d, k) for c, d, k, _t in _partidas(env, fat)}
        assert pc["1.9.99.001.001"] == (D("10.00"), D("0"))                  # compra entra no estoque do tipo


def test_comissao_provisiona_na_fatura_e_a_fatura_de_comissao_baixa_a_provisao(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        vend = env["core.parceiro"].create({"nome": "Fulano Vendedor", "tipo_pessoa": "fisica", "eh_funcionario": True,
                                            "eh_vendedor": True})
        prod = _produto(env, "COMISSAO-1", valor_compra=D("40.00"))
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "vendedor_id": vend.id, "comissao_percentual": D("10"),
                                          "item_ids": [("create", {"produto_id": prod.id, "descricao": "Item",
                                                                   "quantidade": D("1"), "preco_unitario": D("150")})]})
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
        assert fat.vendedor_id == vend.id and fat.comissao_valor == D("15.00")
        por_nome = {}
        for ln in env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "comissao"))):
            por_nome[ln.nome] = (ln.debito, ln.credito, ln.parceiro_id)
        assert por_nome["DESPESA COMISSAO"][:2] == (D("15.00"), D("0"))
        assert por_nome["PROVISAO COMISSAO DE VENDAS"][:2] == (D("0"), D("15.00"))
        prov = env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "comissao"),
                                                             Filter.gt("credito", 0)), limit=1)
        faturas = F.gerar_fatura_comissao(env, [list(prov)[0].id])
        assert len(faturas) == 1 and faturas[0].estado == "rascunho"
        com = F.lancar(env, faturas[0])
        pc = _partidas(env, com)
        assert sum(d for _c, d, _k, _t in pc) == sum(k for _c, _d, k, _t in pc) == D("15.00")
        debito = [x for x in pc if x[1] == D("15.00")][0]
        assert debito[0] == "2.1.04.001.001"                                 # baixa a provisão
        with pytest.raises(F.FaturaErro, match="já foi faturada"):
            F.gerar_fatura_comissao(env, [list(prov)[0].id])


def test_pagar_e_receber_baixam_a_linha_da_fatura_com_banco_e_fecham_parcelas(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        prod = _produto(env, "PAGAR-1", valor_compra=D("4.00"))
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("150")})]})
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
        contra = list(env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", fat.id),
                                                                    Filter.eq("tipo_linha", "contrapartida")), limit=1))[0]
        assert F.acao_da_linha(fat.tipo) == "receber"
        banco_sicoob = env["fin.banco"].create({"codigo": "756", "nome": "Sicoob"})
        cb = env["fin.conta_bancaria"].create({"banco_id": banco_sicoob.id, "agencia": "3001",
                                                "numero_conta": "12345", "digito": "6", "tipo_conta": "corrente"})
        assert cb.nome == "Sicoob | AG: 3001 | CC:12345-6"                           # nome automático: banco + agência + conta
        from mooduo.addons.mooduo_studio import regras_conta_bancaria as R

        R._sincronizar(env)                                               # a regra de automação abre a conta contábil
        R.preencher_existentes(env)
        cb = env["fin.conta_bancaria"].browse([cb.id])
        cc = env["fin.conta"].browse([cb.conta_id])
        assert cc.codigo.startswith("1.1.01.002.") and cc.nome == cb.nome                # nasce sozinha, no grupo de bancos, com o mesmo nome
        cb.write({"agencia": "3002"})
        assert env["fin.conta"].browse([cb.conta_id]).nome == "Sicoob | AG: 3002 | CC:12345-6"       # e acompanha se o nome mudar
        conta_codigo = cc.codigo
        sicoob = env["fin.diario"].create({"tipo": "banco", "codigo": "SIC", "nome": "Banco Sicoob", "conta_bancaria_id": cb.id})
        conta_codigo = env["fin.conta"].browse([cb.conta_id]).codigo
        pag = F.pagar_ou_receber(env, contra.id, sicoob.id)
        assert pag.estado == "lancado" and pag.diario_id == sicoob.id      # o pagamento sai no diário escolhido
        pc = {c: (d, k) for c, d, k, _t in _partidas(env, pag)}
        assert pc[conta_codigo] == (D("150.00"), D("0"))             # recebimento: conta do diário a débito
        assert env["fin.movimento_linha"].browse([contra.id]).pagamento_id == pag.id
        with pytest.raises(F.FaturaErro, match="já foi baixada"):
            F.pagar_ou_receber(env, contra.id, sicoob.id)


def test_baixa_parcial_desconta_do_residual_e_so_fecha_quando_zera(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        prod = _produto(env, "PARC-1", valor_compra=D("4.00"))
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("150")})]})
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
        busca = Filter.and_(Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "contrapartida"))
        contra = list(env["fin.movimento_linha"].search(busca, limit=1))[0]
        dia = F.diarios_de_pagamento(env)[0]
        assert F.residual_da_linha(env, contra) == D("150.00")
        F.pagar_ou_receber(env, contra.id, dia.id, valor=D("50"))
        contra = env["fin.movimento_linha"].browse([contra.id])
        assert F.residual_da_linha(env, contra) == D("100.00") and not contra.pagamento_id     # sobrou 100 em aberto
        assert F.contas_em_aberto(env)["receber"]["total"] == D("100.00")
        with pytest.raises(F.FaturaErro, match="conta da diferença"):             # a mais pede a conta de juros/multa
            F.pagar_ou_receber(env, contra.id, dia.id, valor=D("101"))
        F.pagar_ou_receber(env, contra.id, dia.id)                                              # o resto
        contra = env["fin.movimento_linha"].browse([contra.id])
        assert F.residual_da_linha(env, contra) == D("0") and contra.pagamento_id
        assert all(p.situacao == "paga" for p in env["fin.parcela"].search(Filter.eq("movimento_id", fat.id)))


def _fatura_a_receber(env, codigo, preco="150"):
    cli = _cliente(env)
    prod = _produto(env, codigo, valor_compra=D("4.00"))
    ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D(preco)})]})
    fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
    busca = Filter.and_(Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "contrapartida"))
    return fat, list(env["fin.movimento_linha"].search(busca, limit=1))[0]


def test_pagar_a_mais_lanca_a_diferenca_na_conta_de_despesa_e_a_menos_pode_virar_desconto(make_env):
    with make_env("A") as env:
        dia = F.diarios_de_pagamento(env)[0]
        despesa = list(env["fin.conta"].search(Filter.eq("tipo", "expense"), limit=1))[0]
        receita = list(env["fin.conta"].search(Filter.eq("tipo", "income"), limit=1))[0]
        # recebe R$ 160 de uma parcela de R$ 150: R$ 10 de juros recebidos vão para a conta escolhida (crédito)
        fat, contra = _fatura_a_receber(env, "DIF-1")
        with pytest.raises(F.FaturaErro, match="conta da diferença"):
            F.pagar_ou_receber(env, contra.id, dia.id, valor=D("160"))
        pag = F.pagar_ou_receber(env, contra.id, dia.id, valor=D("160"), conta_diferenca_id=receita.id)
        pc = _partidas(env, pag)
        assert sum(d for _c, d, _k, _t in pc) == sum(k for _c, _d, k, _t in pc) == D("160.00")
        assert [k for c, _d, k, _t in pc if c == receita.codigo] == [D("10.00")]
        assert F.residual_da_linha(env, env["fin.movimento_linha"].browse([contra.id])) == D("0")
        # conta padrão nas Configurações: dispensa a escolha na hora
        from mooduo.addons.mooduo_settings.models import set_values

        set_values(env, {"financeiro.conta_juros_recebidos": str(receita.id)})
        assert F.conta_padrao_da_diferenca(env, True, True).id == receita.id
        assert F.conta_padrao_da_diferenca(env, True, False) is None
        fat, contra = _fatura_a_receber(env, "DIF-0")
        pag = F.pagar_ou_receber(env, contra.id, dia.id, valor=D("155"))                 # sem escolher: usa a padrão
        assert [k for c, _d, k, _t in _partidas(env, pag) if c == receita.codigo] == [D("5.00")]
        # paga R$ 100 de R$ 150 e dá baixa total: R$ 50 de desconto concedido vão para a conta escolhida (débito)
        fat, contra = _fatura_a_receber(env, "DIF-2")
        pag = F.pagar_ou_receber(env, contra.id, dia.id, valor=D("100"), diferenca="baixar", conta_diferenca_id=despesa.id)
        pc = _partidas(env, pag)
        assert sum(d for _c, d, _k, _t in pc) == sum(k for _c, _d, k, _t in pc) == D("150.00")
        assert [d for c, d, _k, _t in pc if c == despesa.codigo] == [D("50.00")]
        assert all(p.situacao == "paga" for p in env["fin.parcela"].search(Filter.eq("movimento_id", fat.id)))
        # manter em aberto: só o pago sai do saldo
        fat, contra = _fatura_a_receber(env, "DIF-3")
        F.pagar_ou_receber(env, contra.id, dia.id, valor=D("100"))
        assert F.residual_da_linha(env, env["fin.movimento_linha"].browse([contra.id])) == D("50.00")


def test_boleto_da_parcela_guarda_codigo_e_pdf_em_tabela_propria(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "BOL-1")
        pid = env["fin.movimento_linha"].browse([contra.id]).parcela_id
        assert pid and F.boleto_da_parcela(env, pid) == {"codigo": "", "pdf_nome": "", "tem_pdf": False}
        with pytest.raises(F.FaturaErro, match="PDF"):
            F.salvar_boleto(env, pid, "123", b"nao e pdf", "x.pdf")
        F.salvar_boleto(env, pid, "23790.12345  60000.000003", b"%PDF-1.4 teste", "boleto-1.pdf")
        b = F.boleto_da_parcela(env, pid)
        assert b == {"codigo": "23790.12345 60000.000003", "pdf_nome": "boleto-1.pdf", "tem_pdf": True}
        F.salvar_boleto(env, pid, "outro", None, None)                 # trocar só o código mantém o PDF
        assert F.boleto_da_parcela(env, pid)["tem_pdf"] and F.boleto_da_parcela(env, pid)["codigo"] == "outro"


def test_financeiro_vai_para_a_nuvem_com_parcelas_pagas_e_pdf_do_boleto(make_env):
    import base64

    from mooduo.addons.mooduo_fatura import sincronizacao as S

    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "NUV-1")
        pid = env["fin.movimento_linha"].browse([contra.id]).parcela_id
        F.salvar_boleto(env, pid, "23790 12345", b"%PDF-1.4 conteudo", "b.pdf")
        F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id, valor=D("50"))
        S._publicar_faturas(env)                                    # o que roda no fim da transação
        evs = list(env["sync.outbox"].search(Filter.eq("aggregate_id", fat.id), order="seq"))
        assert evs and evs[-1].event_type == "fin.movimento.alterado"
        parcela = evs[-1].payload["parcela_ids"][0]                 # a parcela viaja dentro da fatura, com o pago e o código
        assert str(parcela["pago"]).startswith("50") and parcela["boleto_codigo"] == "23790 12345"
        assert evs[-1].payload["linha_ids"]
        boletos = list(env["sync.outbox"].search(Filter.eq("aggregate_type", "fin.parcela_boleto")))
        assert boletos and base64.b64decode(boletos[-1].payload["pdf_base64"]) == b"%PDF-1.4 conteudo"
        assert boletos[-1].payload["nome"] == "b.pdf"


def test_confirmar_pedido_gera_o_carrinho_que_controla_entrega_e_recebimento(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        prod = _produto(env, "CARR-1")
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [
            ("create", {"produto_id": prod.id, "descricao": "A", "quantidade": D("4"), "preco_unitario": D("10")}),
            ("create", {"produto_id": prod.id, "descricao": "B", "quantidade": D("2"), "preco_unitario": D("5")})]})
        ped = F.confirmar_venda(env, ped)
        car = env["ped.carrinho"].search(Filter.eq("venda_id", ped.id), limit=1)
        assert car and car.tipo == "entrega" and car.nome.startswith("CAR/") and car.estado == "pendente"
        assert env["fin.movimento"].search_count(Filter.eq("venda_id", ped.id)) == 0      # sem lançamento contábil
        itens = list(env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id), order="sequencia, id"))
        assert [i.quantidade for i in itens] == [D("4"), D("2")] and all(i.pendente == i.quantidade for i in itens)
        F.registrar_no_carrinho(env, car, {itens[0].id: D("3")})
        car = env["ped.carrinho"].browse([car.id])
        assert car.estado == "parcial"
        assert env["ped.carrinho_item"].browse([itens[0].id]).pendente == D("1")
        with pytest.raises(F.FaturaErro, match="passa do que o pedido tem"):
            F.registrar_no_carrinho(env, car, {itens[0].id: D("5")})
        car = F.concluir_carrinho(env, car)
        assert car.estado == "concluido"
        car = F.cancelar_carrinho(env, car)
        assert car.estado == "cancelado" and F.reabrir_carrinho(env, car).estado == "concluido"
        forn = _fornecedor(env)
        compra = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "C", "quantidade": D("2"), "preco_unitario": D("5")})]})
        F.confirmar_compra(env, compra)
        rec = env["ped.carrinho"].search(Filter.eq("compra_id", compra.id), limit=1)
        assert rec and rec.tipo == "recebimento"



def test_botao_notas_do_pedido_conta_nfe_e_nfce_das_faturas(make_env):
    with make_env("A") as env:
        prod = _produto(env, "NOTAS-BTN", valor_compra=D("4.00"))
        cli = _cliente(env)
        ped = F.confirmar_venda(env, env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("10")})]}))
        assert env["venda.pedido"].browse([ped.id]).notas_qtd == 0       # sem fatura, sem notas
        fat = F.lancar(env, F.faturar_venda(env, ped))
        env["fiscal.emitido"].create({"documento": "nfce", "chave": "C" * 44, "ambiente": 2,
                                      "origem_modelo": "fin.movimento", "origem_id": str(fat.id)})
        env["fiscal.emitido"].create({"documento": "nfse_nacional", "chave": "S" * 50, "ambiente": 2,
                                      "origem_modelo": "fin.movimento", "origem_id": str(fat.id)})
        assert env["venda.pedido"].browse([ped.id]).notas_qtd == 1       # NFC-e conta; NFS-e não entra aqui


def _saldo_do_livro(env, produto_id):
    return sum((D(str(m.quantidade)) for m in env["estoque.movimento"].search(Filter.eq("produto_id", produto_id), limit=5000)),
               D("0"))


def test_compra_entra_no_estoque_venda_sai_e_estorno_desfaz(make_env):
    with make_env("A") as env:
        forn = _fornecedor(env)
        prod = _produto(env, "ESTQ-FAT-1", valor_compra=D("4.00"))
        cli = _cliente(env)
        compra = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("10"), "preco_unitario": D("5")})]})
        F.lancar(env, F.confirmar_compra(env, compra))                 # compra sem nota: a fatura entra no estoque
        assert _saldo_do_livro(env, prod.id) == D("10")
        entrada = list(env["estoque.movimento"].search(Filter.eq("produto_id", prod.id), limit=10))[0]
        assert entrada.custo_unitario == D("5.000000")                  # custo da linha da compra
        ped = F.confirmar_venda(env, env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("3"), "preco_unitario": D("9")})]}))
        venda = F.lancar(env, F.faturar_venda(env, ped))
        assert _saldo_do_livro(env, prod.id) == D("7")                  # a fatura de saída tira do estoque
        F.estornar_movimento(env, venda)
        assert _saldo_do_livro(env, prod.id) == D("10")                 # o estorno devolve
        assert env["core.produto"].browse([prod.id]).estoque_disponivel == D("10")   # aparece no cadastro do produto
