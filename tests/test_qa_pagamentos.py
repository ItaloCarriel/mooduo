"""QA — pagamentos e recebimentos (baixa de parcelas), diferença/juros/desconto, boleto, diários e contas,
estorno, saldos em aberto e concorrência de lançamentos simultâneos.

Os casos estão listados em docs/qa/financeiro.md.
"""

from __future__ import annotations

import datetime as dt
import threading
import uuid
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from tests.qa_helpers import empresa_isolada, env_commit  # noqa: F401  (fixture)
from tests.test_entrada import _fornecedor, _produto
from tests.test_fatura import _cliente, _fatura_a_receber, _partidas
from tests.test_qa_lancamentos import _contra, _lancamento, _por_conta, _venda


def _compra_lancada(env, preco="200", qtd="1", sku="QA-PG"):
    forn = _fornecedor(env) if not env["core.parceiro"].search_count(Filter.eq("cpf_cnpj", "12345678000195")) else \
        env["core.parceiro"].create({"nome": f"Forn {sku}", "tipo_pessoa": "fisica", "eh_fornecedor": True})
    ped = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
        "produto_id": _produto(env, sku).id, "descricao": "x", "quantidade": D(qtd), "preco_unitario": D(preco)})]})
    fat = F.lancar(env, F.confirmar_compra(env, ped))
    return fat, _contra(env, fat)[0]


def _despesa(env):
    return F.conta(env, "despesa_comissao")        # conta de despesa (tipo expense), criada se faltar


def _receita(env):
    return F.conta(env, "receita")                 # conta de receita (tipo income)


def _parcelas(env, fat):
    return list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id), order="numero"))


# ------------------------------------------------------------------ recebimento (venda)
def test_recebimento_total_deve_lancar_banco_a_debito_e_fechar_a_parcela(make_env):
    with make_env("A") as env:
        # Arrange
        fat, contra = _fatura_a_receber(env, "QA-R1")
        dia = F.diarios_de_pagamento(env)[0]
        # Act
        pag = F.pagar_ou_receber(env, contra.id, dia.id, data=dt.date(2026, 4, 10))
        # Assert
        assert pag.estado == "lancado" and pag.data == dt.date(2026, 4, 10) and pag.valor_total == D("150.00")
        assert pag.origem == fat.nome and "Recebimento" in pag.ref and pag.parceiro_id == fat.parceiro_id
        por = _por_conta(env, pag)
        assert por[env["fin.movimento_linha"].browse([contra.id]).conta_id] == (D("0"), D("150.00"))   # baixa o a receber
        assert sum(d for d, _k in por.values()) == sum(k for _d, k in por.values()) == D("150.00")
        p = _parcelas(env, fat)[0]
        assert (p.situacao, p.pago, p.saldo) == ("paga", D("150.00"), D("0"))
        assert str(fat.id) not in F.contas_em_aberto(env)["receber"]["movimentos"]


def test_pagamento_de_compra_deve_debitar_o_fornecedor_e_creditar_o_banco(make_env):
    with make_env("A") as env:
        fat, contra = _compra_lancada(env, "200", sku="QA-PC1")
        dia = F.diarios_de_pagamento(env)[0]
        pag = F.pagar_ou_receber(env, contra.id, dia.id)
        por = _por_conta(env, pag)
        conta_forn = env["fin.movimento_linha"].browse([contra.id]).conta_id
        assert por[conta_forn] == (D("200.00"), D("0")) and "Pagamento" in pag.ref
        banco = [c for c, (d, k) in por.items() if k == D("200.00")]
        assert len(banco) == 1 and banco[0] != conta_forn


def test_pagamento_deve_guardar_o_diario_escolhido_e_a_data_de_hoje_por_padrao(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-R2")
        dia = F.diarios_de_pagamento(env)[0]
        pag = F.pagar_ou_receber(env, contra.id, dia.id)
        assert pag.diario_id == dia.id and pag.data == F._hoje(env)


# ------------------------------------------------------------------ valores inválidos
@pytest.mark.parametrize("valor", ["0", "-10", "-0.01"])
def test_deve_recusar_valor_zero_ou_negativo_na_baixa(make_env, valor):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-R3")
        dia = F.diarios_de_pagamento(env)[0]
        with pytest.raises(F.FaturaErro, match="maior que zero"):
            F.pagar_ou_receber(env, contra.id, dia.id, valor=D(valor))
        assert F.residual_da_linha(env, env["fin.movimento_linha"].browse([contra.id])) == D("150.00")


def test_deve_recusar_baixa_de_linha_que_nao_e_a_pagar_ou_a_receber(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-R4")
        item = list(env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", fat.id),
                                                                  Filter.eq("tipo_linha", "produto"))))[0]
        with pytest.raises(F.FaturaErro, match="Só a linha a pagar ou a receber"):
            F.pagar_ou_receber(env, item.id, F.diarios_de_pagamento(env)[0].id)
        with pytest.raises(F.FaturaErro, match="Só a linha a pagar ou a receber"):
            F.pagar_ou_receber(env, uuid.uuid4(), F.diarios_de_pagamento(env)[0].id)


def test_fatura_em_rascunho_nao_tem_linha_a_receber_para_baixar(make_env):
    with make_env("A") as env:
        rasc = F.faturar_venda(env, F.confirmar_venda(env, _venda(env, sku="QA-R5B")))
        assert rasc.estado == "rascunho" and _contra(env, rasc) == []


def test_deve_recusar_diario_que_nao_e_de_banco_ou_caixa(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-R6")
        geral = env["fin.diario"].create({"codigo": "GER", "nome": "Diversos", "tipo": "geral"})
        with pytest.raises(F.FaturaErro, match="diário de banco ou caixa"):
            F.pagar_ou_receber(env, contra.id, geral.id)
        with pytest.raises(F.FaturaErro, match="diário de banco ou caixa"):
            F.pagar_ou_receber(env, contra.id, None)
        with pytest.raises(F.FaturaErro, match="diário de banco ou caixa"):
            F.pagar_ou_receber(env, contra.id, uuid.uuid4())


def test_deve_recusar_diario_de_banco_sem_conta_contabil(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-R7")
        sem_conta = env["fin.diario"].create({"codigo": "SCT", "nome": "Banco sem conta", "tipo": "banco"})
        with pytest.raises(F.FaturaErro, match="não tem conta bancária"):
            F.pagar_ou_receber(env, contra.id, sem_conta.id)


def test_diario_de_caixa_com_conta_padrao_deve_ser_aceito(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-R8")
        caixa = env["fin.diario"].create({"codigo": "CXA", "nome": "Caixa QA", "tipo": "caixa",
                                          "conta_padrao_id": F.conta(env, "banco").id})
        pag = F.pagar_ou_receber(env, contra.id, caixa.id)
        assert pag.diario_id == caixa.id and pag.estado == "lancado"


def test_nao_deve_baixar_duas_vezes_a_mesma_linha_quitada(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-R9")
        dia = F.diarios_de_pagamento(env)[0]
        F.pagar_ou_receber(env, contra.id, dia.id)
        with pytest.raises(F.FaturaErro, match="já foi baixada"):
            F.pagar_ou_receber(env, contra.id, dia.id, valor=D("10"))
        assert env["fin.movimento"].search_count(Filter.and_(
            Filter.eq("origem", fat.nome), Filter.eq("tipo", "lancamento"))) == 1


# ------------------------------------------------------------------ baixa parcial
def test_baixa_parcial_em_tres_pagamentos_deve_quitar_exatamente_o_total(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-P1")
        dia = F.diarios_de_pagamento(env)[0]
        for v in ("50", "50.00", "50"):
            F.pagar_ou_receber(env, contra.id, dia.id, valor=D(v))
        ln = env["fin.movimento_linha"].browse([contra.id])
        p = _parcelas(env, fat)[0]
        assert F.residual_da_linha(env, ln) == D("0") and ln.pagamento_id
        assert (p.situacao, p.pago, p.saldo) == ("paga", D("150.00"), D("0"))


def test_baixa_parcial_deve_manter_a_parcela_aberta_com_o_saldo_restante(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-P2")
        F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id, valor=D("49.99"))
        p = _parcelas(env, fat)[0]
        assert (p.situacao, p.pago, p.saldo) == ("aberta", D("49.99"), D("100.01"))
        assert env["fin.movimento_linha"].browse([contra.id]).pagamento_id is None


def test_pagamento_deve_quitar_as_parcelas_em_ordem_quando_ha_varias(make_env):
    from mooduo.addons.mooduo_settings import pagamento as P

    with make_env("A") as env:
        P.garantir_padroes(env)
        cond = env["pgto.condicao"].search(Filter.eq("nome", "30/60/90 dias"), limit=1)
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, _venda(env, preco="100", sku="QA-P3", condicao=cond.id))))
        contra = _contra(env, fat)[0]
        dia = F.diarios_de_pagamento(env)[0]
        # Act: 50 cobre a 1ª (33,33) e 16,67 da 2ª
        F.pagar_ou_receber(env, contra.id, dia.id, valor=D("50"))
        p1, p2, p3 = _parcelas(env, fat)
        assert (p1.situacao, p1.saldo) == ("paga", D("0"))
        assert (p2.situacao, p2.pago, p2.saldo) == ("aberta", D("16.67"), D("16.66"))
        assert (p3.situacao, p3.saldo) == ("aberta", D("33.34"))
        assert F.residual_da_linha(env, env["fin.movimento_linha"].browse([contra.id]), fat) == D("50.00")
        F.pagar_ou_receber(env, contra.id, dia.id)                      # o restante
        assert all(p.situacao == "paga" for p in _parcelas(env, fat))


# ------------------------------------------------------------------ diferença: juros, multa, desconto
def test_juros_no_pagamento_de_compra_deve_debitar_a_despesa(make_env):
    with make_env("A") as env:
        fat, contra = _compra_lancada(env, "100", sku="QA-J1")
        desp = _despesa(env)
        pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id, valor=D("112.50"),
                                 conta_diferenca_id=desp.id)
        por = _por_conta(env, pag)
        assert por[desp.id] == (D("12.50"), D("0"))
        assert sum(d for d, _ in por.values()) == sum(k for _, k in por.values()) == D("112.50")
        assert (_parcelas(env, fat)[0].situacao, _parcelas(env, fat)[0].saldo) == ("paga", D("0"))


def test_desconto_no_pagamento_de_compra_deve_creditar_a_receita(make_env):
    with make_env("A") as env:
        fat, contra = _compra_lancada(env, "100", sku="QA-J2")
        rec = _receita(env)
        pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id, valor=D("90"),
                                 diferenca="baixar", conta_diferenca_id=rec.id)
        por = _por_conta(env, pag)
        assert por[rec.id] == (D("0"), D("10.00"))
        assert sum(d for d, _ in por.values()) == sum(k for _, k in por.values()) == D("100.00")
        assert _parcelas(env, fat)[0].situacao == "paga"


def test_baixar_com_diferenca_exige_conta_quando_nao_ha_padrao(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        # a empresa nasce com as contas da diferença preenchidas (semear_configuracoes); aqui ela tira a do desconto
        set_values(env, {"financeiro.conta_desconto_concedido": None})
        fat, contra = _fatura_a_receber(env, "QA-J3")
        with pytest.raises(F.FaturaErro, match="conta da diferença"):
            F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id, valor=D("100"), diferenca="baixar")
        assert F.residual_da_linha(env, env["fin.movimento_linha"].browse([contra.id])) == D("150.00")


def test_conta_padrao_da_diferenca_deve_ser_escolhida_por_papel_e_sentido(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        desp, rec = _despesa(env), _receita(env)
        set_values(env, {"financeiro.conta_juros_pagos": str(desp.id), "financeiro.conta_desconto_obtido": str(rec.id),
                         "financeiro.conta_juros_recebidos": None})      # tira a conta que a empresa já traz por padrão
        assert F.conta_padrao_da_diferenca(env, False, True).id == desp.id       # pagar com juros
        assert F.conta_padrao_da_diferenca(env, False, False).id == rec.id       # pagar com desconto
        assert F.conta_padrao_da_diferenca(env, True, True) is None              # receber com juros: não configurada
        fat, contra = _compra_lancada(env, "100", sku="QA-J4")
        pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id, valor=D("105"))
        assert _por_conta(env, pag)[desp.id] == (D("5.00"), D("0"))


def test_valor_igual_ao_residual_nao_deve_gerar_linha_de_diferenca(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-J5")
        pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id, valor=D("150"),
                                 diferenca="baixar", conta_diferenca_id=_despesa(env).id)
        assert len(_partidas(env, pag)) == 2


@pytest.mark.parametrize("valor,juros", [("150.01", "0.01"), ("1500", "1350.00")])
def test_menor_acrescimo_e_acrescimo_enorme_devem_fechar_o_balanco(make_env, valor, juros):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-J6")
        rec = _receita(env)
        pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id, valor=D(valor), conta_diferenca_id=rec.id)
        por = _por_conta(env, pag)
        assert por[rec.id] == (D("0"), D(juros))
        assert sum(d for d, _ in por.values()) == sum(k for _, k in por.values()) == D(valor)


def test_pagamento_parcial_com_baixar_em_fatura_com_pagamento_anterior(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-J7")
        dia = F.diarios_de_pagamento(env)[0]
        F.pagar_ou_receber(env, contra.id, dia.id, valor=D("100"))                   # sobra 50
        pag = F.pagar_ou_receber(env, contra.id, dia.id, valor=D("30"), diferenca="baixar",
                                 conta_diferenca_id=_despesa(env).id)                 # 20 de desconto
        assert _por_conta(env, pag)[_despesa(env).id] == (D("20.00"), D("0"))
        assert _parcelas(env, fat)[0].situacao == "paga"


# ------------------------------------------------------------------ boleto
def test_boleto_deve_normalizar_codigo_e_aceitar_somente_pdf(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-B1")
        pid = env["fin.movimento_linha"].browse([contra.id]).parcela_id
        F.salvar_boleto(env, pid, "  23790.1   2345  ", None, None)
        assert F.boleto_da_parcela(env, pid) == {"codigo": "23790.1 2345", "pdf_nome": "", "tem_pdf": False}
        with pytest.raises(F.FaturaErro, match="PDF"):
            F.salvar_boleto(env, pid, None, b"MZ\x90\x00 exe", "virus.pdf")
        assert F.boleto_da_parcela(env, pid)["tem_pdf"] is False


def test_boleto_deve_limpar_o_codigo_e_substituir_o_pdf(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-B2")
        pid = env["fin.movimento_linha"].browse([contra.id]).parcela_id
        F.salvar_boleto(env, pid, "111", b"%PDF-1.4 a", "a.pdf")
        F.salvar_boleto(env, pid, "", b"%PDF-1.4 b", "b.pdf")
        b = F.boleto_da_parcela(env, pid)
        assert b["codigo"] == "" and b["pdf_nome"] == "b.pdf"
        assert env["fin.parcela_boleto"].search_count(Filter.eq("parcela_id", pid)) == 1       # substitui, não duplica


def test_boleto_de_parcela_inexistente_ou_nula(make_env):
    with make_env("A") as env:
        assert F.boleto_da_parcela(env, None) == {"codigo": "", "pdf_nome": "", "tem_pdf": False}
        F.salvar_boleto(env, None, "1")                                # sem parcela: ignora
        with pytest.raises(F.FaturaErro, match="Parcela não encontrada"):
            F.salvar_boleto(env, uuid.uuid4(), "1")


def test_boleto_deve_truncar_nome_do_arquivo_em_120_caracteres(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-B3")
        pid = env["fin.movimento_linha"].browse([contra.id]).parcela_id
        F.salvar_boleto(env, pid, None, b"%PDF-1.4", "x" * 300 + ".pdf")
        assert len(F.boleto_da_parcela(env, pid)["pdf_nome"]) == 120


# ------------------------------------------------------------------ diários e contas bancárias
def test_diario_com_conta_bancaria_deve_herdar_a_conta_contabil(make_env):
    with make_env("A") as env:
        conta = F.conta(env, "banco")
        cb = env["fin.conta_bancaria"].create({"nome": "CB QA", "conta_id": conta.id})
        dia = env["fin.diario"].create({"codigo": "DQA", "nome": "Diário QA", "tipo": "banco", "conta_bancaria_id": cb.id})
        assert dia.conta_padrao_id == conta.id
        outra = env["fin.conta"].create({"codigo": "1.1.01.099.001", "nome": "Outra", "tipo": "asset_cash"})
        cb2 = env["fin.conta_bancaria"].create({"nome": "CB QA2", "conta_id": outra.id})
        dia.write({"conta_bancaria_id": cb2.id})
        assert env["fin.diario"].browse([dia.id]).conta_padrao_id == outra.id


def test_conta_bancaria_deve_montar_o_nome_com_banco_agencia_e_conta(make_env):
    with make_env("A") as env:
        # a lista de bancos já vem semeada: usa o 341 que existir (ou cria)
        b = (env["fin.banco"].search(Filter.eq("codigo", "341"), limit=1)
             or env["fin.banco"].create({"codigo": "341", "nome": "Itaú"}))
        b.write({"nome": "Itaú"})
        cb = env["fin.conta_bancaria"].create({"banco_id": b.id, "agencia": " 0001 ", "numero_conta": "12 345", "digito": "9"})
        assert cb.nome == "Itaú | AG: 0001 | CC:12345-9"
        sem = env["fin.conta_bancaria"].create({"tipo_conta": "caixa"})
        assert sem.nome == "Conta bancária"
        cb.write({"agencia": "0002"})
        assert env["fin.conta_bancaria"].browse([cb.id]).nome == "Itaú | AG: 0002 | CC:12345-9"


def test_banco_deve_exibir_codigo_e_nome(make_env):
    with make_env("A") as env:
        b = (env["fin.banco"].search(Filter.eq("codigo", "756"), limit=1)      # lista de bancos já semeada
             or env["fin.banco"].create({"codigo": "756", "nome": "Sicoob"}))
        b.write({"nome": "Sicoob", "ativo": True})
        assert b.display_name == "756 — Sicoob" and b.ativo is True


def test_diarios_de_pagamento_deve_garantir_um_diario_de_banco_e_nao_duplicar(make_env):
    with make_env("A") as env:
        achados = F.diarios_de_pagamento(env)
        assert achados and all(d.tipo in ("banco", "caixa") for d in achados)
        assert len(F.diarios_de_pagamento(env)) == len(achados)         # segunda chamada não cria outro


def test_diarios_de_pagamento_nao_deve_listar_diario_de_vendas(make_env):
    with make_env("A") as env:
        env["fin.diario"].create({"codigo": "VND", "nome": "Vendas QA", "tipo": "venda"})
        assert all(d.tipo != "venda" for d in F.diarios_de_pagamento(env))


def test_contas_da_diferenca_deve_listar_so_despesa_e_receita_nao_obsoletas(make_env):
    with make_env("A") as env:
        obs = env["fin.conta"].create({"codigo": "3.9.99.099.001", "nome": "Receita antiga", "tipo": "income", "obsoleta": True})
        contas = F.contas_da_diferenca(env)
        tipos = {c.tipo for c in contas}
        assert tipos <= {"expense", "expense_direct_cost", "income"} and obs.id not in [c.id for c in contas]


# ------------------------------------------------------------------ saldo a pagar / a receber
def test_contas_em_aberto_deve_somar_saldo_de_parcelas_abertas_por_papel(make_env):
    with make_env("A") as env:
        antes = F.contas_em_aberto(env)
        fat, contra = _fatura_a_receber(env, "QA-S1", preco="200")
        cfat, ccontra = _compra_lancada(env, "80", sku="QA-S2")
        dia = F.diarios_de_pagamento(env)[0]
        F.pagar_ou_receber(env, contra.id, dia.id, valor=D("50"))
        depois = F.contas_em_aberto(env)
        assert depois["receber"]["total"] - antes["receber"]["total"] == D("150.00")
        assert depois["pagar"]["total"] - antes["pagar"]["total"] == D("80.00")
        assert depois["receber"]["quantidade"] - antes["receber"]["quantidade"] == 1
        F.pagar_ou_receber(env, ccontra.id, dia.id)
        assert F.contas_em_aberto(env)["pagar"]["total"] == antes["pagar"]["total"]


def test_fatura_cancelada_e_parcela_cancelada_nao_entram_no_saldo_em_aberto(make_env):
    with make_env("A") as env:
        antes = F.contas_em_aberto(env)["receber"]["total"]
        fat, contra = _fatura_a_receber(env, "QA-S3", preco="70")
        for p in _parcelas(env, fat):
            p.write({"situacao": "cancelada"})
        assert F.contas_em_aberto(env)["receber"]["total"] == antes


def test_residual_de_linha_que_nao_e_contrapartida_deve_ser_zero(make_env):
    with make_env("A") as env:
        fat, _contra_ = _fatura_a_receber(env, "QA-S4")
        item = list(env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", fat.id),
                                                                  Filter.eq("tipo_linha", "produto"))))[0]
        assert F.residual_da_linha(env, item) == D("0")


# ------------------------------------------------------------------ estorno depois do pagamento
def test_estorno_de_pagamento_deve_reabrir_a_parcela_e_o_saldo(make_env):
    """Estornar a baixa devolve o saldo à parcela e a fatura volta a ficar em aberto."""
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-E1")
        pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id)
        F.estornar_movimento(env, pag)
        p = _parcelas(env, fat)[0]
        assert (p.situacao, p.saldo, p.pago) == ("aberta", D("150.00"), D("0"))
        assert env["fin.movimento_linha"].browse([contra.id]).pagamento_id is None
        assert env["fin.movimento"].browse([fat.id]).estado == "lancado"


def test_estorno_de_pagamento_parcial_devolve_so_aquele_valor(make_env):
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-E1b")
        dia = F.diarios_de_pagamento(env)[0].id
        pag = F.pagar_ou_receber(env, contra.id, dia, valor=D("40"))
        F.pagar_ou_receber(env, contra.id, dia, valor=D("110"))
        F.estornar_movimento(env, pag)
        p = _parcelas(env, fat)[0]
        assert (p.situacao, p.saldo, p.pago) == ("aberta", D("40.00"), D("110.00"))


def test_estorno_de_fatura_ja_paga_estorna_o_pagamento(make_env):
    """Estornar a fatura paga estorna o pagamento junto. A parcela da fatura estornada não fica a receber."""
    with make_env("A") as env:
        fat, contra = _fatura_a_receber(env, "QA-E2")
        pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id)
        rev = F.estornar_movimento(env, fat)
        assert rev is not None and rev.estorno_de == fat.id
        assert env["fin.movimento"].browse([pag.id]).estornado
        assert env["fin.movimento"].browse([fat.id]).estornado
        p = _parcelas(env, fat)[0]
        assert p.situacao == "cancelada"


def test_estorno_exige_justificativa_quando_a_configuracao_esta_ligada(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"financeiro.exigir_justificativa": True})
        fat, contra = _fatura_a_receber(env, "QA-E3")
        pag = F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id)
        with pytest.raises(F.FaturaErro, match="justificativa"):
            F.estornar_movimento(env, pag)
        F.estornar_movimento(env, pag, justificativa="O cliente devolveu o valor no mesmo dia.")
        notas = list(env["settings.justificativa"].search(Filter.eq("registro_id", pag.id)))
        assert notas and "devolveu" in notas[0].texto


# ------------------------------------------------------------------ concorrência (conexões e transações reais)
_env_commit = env_commit


def test_dois_recebimentos_simultaneos_nao_podem_quitar_a_mesma_parcela_duas_vezes(empresa_isolada, monkeypatch):
    cid = empresa_isolada.id
    # Arrange: fatura lançada e confirmada no banco
    with _env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "Cliente conc", "tipo_pessoa": "fisica", "eh_cliente": True})
        prod = env["core.produto"].create({"sku": "CONC-1", "nome": "P", "preco_base": D("10")})
        ped = F.confirmar_venda(env, env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "i", "quantidade": D("1"), "preco_unitario": D("150")})]}))
        fat = F.lancar(env, F.faturar_venda(env, ped))
        linha = _contra(env, fat)[0].id
        dia = F.diarios_de_pagamento(env)[0].id
    # a barreira força os dois a ler o mesmo residual antes de qualquer gravação
    barreira = threading.Barrier(2, timeout=10)
    original = F.residual_da_linha
    primeira_chamada = threading.local()

    def residual_sincronizado(env, ln, mov=None):
        r = original(env, ln, mov)
        if not getattr(primeira_chamada, "ok", False):
            primeira_chamada.ok = True
            try:
                barreira.wait()
            except threading.BrokenBarrierError:
                pass
        return r

    monkeypatch.setattr(F, "residual_da_linha", residual_sincronizado)
    resultados = []

    def pagar():
        try:
            with _env_commit(cid) as env:
                F.pagar_ou_receber(env, linha, dia)
            resultados.append("ok")
        except Exception as exc:  # noqa: BLE001
            resultados.append(type(exc).__name__)

    # Act
    ts = [threading.Thread(target=pagar) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    monkeypatch.setattr(F, "residual_da_linha", original)
    # Assert: no máximo UM pagamento e a parcela com pago == valor
    with _env_commit(cid) as env:
        pagamentos = env["fin.movimento"].search_count(Filter.and_(Filter.eq("tipo", "lancamento"), Filter.eq("origem", fat.nome)))
        p = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id)))[0]
    assert resultados.count("ok") == 1 and pagamentos == 1 and p.pago == D("150.00"), (resultados, pagamentos, p.pago)


def test_numeracao_de_lancamentos_simultaneos_nao_repete_numero(empresa_isolada):
    cid = empresa_isolada.id
    with _env_commit(cid) as env:
        ids = []
        for i in range(6):
            m = env["fin.movimento"].create({"tipo": "lancamento", "ref": f"c{i}", "linha_ids": [
                ("create", {"conta_id": F.conta(env, "estoque").id, "debito": D("1")}),
                ("create", {"conta_id": F.conta(env, "receita").id, "credito": D("1")})]})
            ids.append(m.id)
    erros, nomes = [], []

    def lancar(mid):
        try:
            with _env_commit(cid) as env:
                nomes.append(F.lancar(env, env["fin.movimento"].browse([mid])).nome)
        except Exception as exc:  # noqa: BLE001
            erros.append(repr(exc))

    ts = [threading.Thread(target=lancar, args=(i,)) for i in ids]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert not erros and len(nomes) == 6 and len(set(nomes)) == 6, (erros, nomes)


def test_dois_lancamentos_do_mesmo_rascunho_nao_podem_gerar_dois_documentos_lancados(empresa_isolada):
    cid = empresa_isolada.id
    with _env_commit(cid) as env:
        m = env["fin.movimento"].create({"tipo": "lancamento", "linha_ids": [
            ("create", {"conta_id": F.conta(env, "estoque").id, "debito": D("9")}),
            ("create", {"conta_id": F.conta(env, "receita").id, "credito": D("9")})]})
        mid = m.id
    resultados, barreira = [], threading.Barrier(2, timeout=10)

    def lancar():
        try:
            with _env_commit(cid) as env:
                mov = env["fin.movimento"].browse([mid])
                barreira.wait()
                F.lancar(env, mov)
            resultados.append("ok")
        except Exception as exc:  # noqa: BLE001
            resultados.append(type(exc).__name__)

    ts = [threading.Thread(target=lancar) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert resultados.count("ok") == 1, resultados
