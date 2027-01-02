"""Casos sintéticos para conferência da mudança de regime do Simples em 2027."""
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal as D

import pytest

from mooduo.rtc_simples_virada import (
    CORTE, ConferenciaPendente, ConfirmacaoPA, Contexto, Operacao, Parcela, Recebimento,
    conferir_recebimentos_posteriores, demonstrar, indicar_revisao_periodo_original,
)


CTX = Contexto("empresa-a", "ME", "caixa", True, "opção 2026 conferida", True, date(2027, 2, 1))
R1 = Recebimento("baixa-1", CTX.empresa_id, date(2026, 12, 23), D("300"), "rastro 1")
R2 = Recebimento("baixa-2", CTX.empresa_id, date(2027, 1, 18), D("200"), "rastro 2")
P1 = Parcela("parcela-1", date(2027, 3, 1), D("500"), D("0"), "PA anterior conferido", (R1, R2))
P2 = Parcela("parcela-2", date(2026, 12, 31), D("400"), D("0"), "PA anterior conferido", ())
OP = Operacao("op-1", CTX.empresa_id, ("nf-e-ficticia", "fatura-ficticia"), date(2026, 12, 20),
              D("900"), "comercio-segregado-revisado", "conciliação sintética", (P1, P2), False)
C1 = ConfirmacaoPA(CTX.empresa_id, P1.parcela_id, D("200"), "PA 2026-12 conciliada")


def test_parcela_vincenda_e_vencida_recebimento_parcial_e_corte():
    dem = demonstrar(CTX, (OP,))
    assert dem.total_acrescimo == D("600.00")
    assert dem.acrescimo_por_segregacao == (("comercio-segregado-revisado", D("600")),)
    assert dem.periodo == "2026-12" and not dem.aplicar_automaticamente
    a, b = dem.linhas
    assert (a.recebido_ate_corte, a.saldo_corte, a.acrescimo_dezembro) == (D("300"), D("200"), D("200"))
    assert b.saldo_corte == D("400")
    assert conferir_recebimentos_posteriores(dem, (C1,)) == (("baixa-2", D("200")),)
    # Redeterminação do mesmo conjunto de operações é determinística (sem escrita).
    assert demonstrar(CTX, (OP,)) == dem


def test_anterior_ja_tributado_nao_repete_base():
    p = replace(P1, ja_tributado_sem_receber=D("100"))
    op = replace(OP, data_realizacao=date(2025, 12, 20), parcelas=(p, P2))
    dem = demonstrar(CTX, (op,))
    assert dem.total_acrescimo == D("500")
    assert conferir_recebimentos_posteriores(dem, (replace(C1, valor_acrescimo_dezembro=D("100")),)) == (
        ("baixa-2", D("200")),)


def test_ja_tributado_integralmente_sem_acrescimo():
    p = replace(P1, ja_tributado_sem_receber=D("200"))
    dem = demonstrar(CTX, (replace(OP, parcelas=(p, P2)),))
    assert dem.total_acrescimo == D("400")
    assert conferir_recebimentos_posteriores(dem, ()) == (("baixa-2", D("200")),)


def test_recebimento_no_limite_e_estorno_antes_de_corte():
    p = replace(P1, recebimentos=(replace(R1, data_recebimento=CORTE),))
    assert demonstrar(CTX, (replace(OP, parcelas=(p, P2)),)).total_acrescimo == D("600")
    p = replace(p, recebimentos=(replace(p.recebimentos[0], estorno_em=CORTE, evidencia_estorno="estorno confirmado"),))
    assert demonstrar(CTX, (replace(OP, parcelas=(p, P2)),)).total_acrescimo == D("900")


def test_estorno_posterior_nao_altera_saldo_historico_ou_exclui_sem_revisao():
    p = replace(P1, recebimentos=(replace(R1, estorno_em=date(2027, 1, 3), evidencia_estorno="estorno"), R2))
    dem = demonstrar(CTX, (replace(OP, parcelas=(p, P2)),))
    assert dem.total_acrescimo == D("600")
    with pytest.raises(ConferenciaPendente, match="estorno ou ajuste fiscal"):
        conferir_recebimentos_posteriores(dem, (C1,))


def test_devolucao_posterior_nao_inventa_periodo_ou_credito():
    dem = demonstrar(CTX, (replace(OP, ajuste_fiscal_posterior=True),))
    with pytest.raises(ConferenciaPendente, match="estorno ou ajuste fiscal"):
        conferir_recebimentos_posteriores(dem, (C1,))
    r = indicar_revisao_periodo_original(empresa_id=CTX.empresa_id, periodo_original="2026-11",
                                        evento="devolucao", data_evento=date(2027, 1, 1), evidencia="NF devolução",
                                        receita_original_tributada_confirmada=True)
    assert r["periodo_revisar"] == "2026-11" and not r["aplicar_automaticamente"]


@pytest.mark.parametrize("mudanca", [
    {"porte_2026": "MEI"}, {"porte_2026": ""}, {"regime_apuracao_2026": "competencia"},
    {"optante_simples_2026": False}, {"evidencia_regime": ""}, {"conciliacao_completa": False},
    {"data_conferencia": date(2026, 12, 30)}, {"data_conferencia": datetime(2027, 1, 1)},
])
def test_regime_historico_nao_inferido(mudanca):
    with pytest.raises(ConferenciaPendente):
        demonstrar(replace(CTX, **mudanca), (OP,))


@pytest.mark.parametrize("mudanca", [
    {"empresa_id": "empresa-b"}, {"data_realizacao": date(2027, 1, 1)},
    {"documentos": ()}, {"parcelas": ()}, {"segregacao": ""},
    {"evidencia_conciliacao": ""}, {"receita_liquida_corte": D("901")},
    {"ajuste_fiscal_posterior": None},
])
def test_operacao_incompleta_ou_fora_do_escopo(mudanca):
    with pytest.raises(ConferenciaPendente):
        demonstrar(CTX, (replace(OP, **mudanca),))


@pytest.mark.parametrize("outra", [
    OP, replace(OP, operacao_id="op-2"),
    replace(OP, operacao_id="op-2", documentos=("outros",)),
    replace(OP, operacao_id="op-2", documentos=("outros",),
            parcelas=(replace(P1, parcela_id="outra-1"), replace(P2, parcela_id="outra-2"))),
])
def test_duplicidade_em_qualquer_nivel_nao_soma(outra):
    with pytest.raises(ConferenciaPendente, match="duplicado"):
        demonstrar(CTX, (OP, outra))


@pytest.mark.parametrize("mudanca", [
    {"empresa_id": "empresa-b"}, {"principal": D("301.001")}, {"principal": 300.0},
    {"principal": D("NaN")}, {"principal": D("-1")}, {"principal": D("0")},
    {"data_recebimento": date(2027, 2, 2)}, {"evidencia": ""},
    {"estorno_em": date(2026, 12, 22), "evidencia_estorno": "incompatível"},
    {"estorno_em": CORTE}, {"evidencia_estorno": "sem data"}, {"principal": D("550")},
])
def test_recebimento_precisa_ser_principal_efetivo_e_conciliado(mudanca):
    p = replace(P1, recebimentos=(replace(R1, **mudanca), R2))
    with pytest.raises(ConferenciaPendente):
        demonstrar(CTX, (replace(OP, parcelas=(p, P2)),))


@pytest.mark.parametrize("mudanca", [
    {"ja_tributado_sem_receber": D("201")}, {"evidencia_base_anterior": ""},
    {"principal_liquido_corte": D("499.999")}, {"vencimento": None},
])
def test_parcelas_inconsistentes(mudanca):
    with pytest.raises(ConferenciaPendente):
        demonstrar(CTX, (replace(OP, parcelas=(replace(P1, **mudanca), P2)),))


@pytest.mark.parametrize("confirmacoes", [
    (), (replace(C1, valor_acrescimo_dezembro=D("100")),),
    (replace(C1, empresa_id="empresa-b"),), (replace(C1, comprovante_declaracao=""),),
    (C1, C1), (replace(C1, parcela_id="outra"),),
])
def test_sem_confirmacao_exata_nao_excluir_receita(confirmacoes):
    with pytest.raises(ConferenciaPendente):
        conferir_recebimentos_posteriores(demonstrar(CTX, (OP,)), confirmacoes)


@pytest.mark.parametrize("periodo", ["2027-01", "2026-13", "26-12", "2026-1", "0000-12", None])
def test_ajuste_exige_periodo_original_valido(periodo):
    with pytest.raises(ConferenciaPendente):
        indicar_revisao_periodo_original(empresa_id=CTX.empresa_id, periodo_original=periodo,
                                        evento="cancelamento", data_evento=date(2027, 1, 1), evidencia="registro",
                                        receita_original_tributada_confirmada=True)


def test_segregacao_explicita_e_total_canonico():
    seg = replace(OP, operacao_id="op-2", documentos=("nfse-ficticia",),
                  segregacao="servicos-segregados-revisados",
                  parcelas=(replace(P2, parcela_id="P3"),), receita_liquida_corte=D("400"))
    dem = demonstrar(CTX, (seg, OP))
    assert dem.total_acrescimo == D("1000")
    assert dict(dem.acrescimo_por_segregacao) == {"comercio-segregado-revisado": D("600"),
                                                "servicos-segregados-revisados": D("400")}
    assert demonstrar(CTX, (OP, seg)) == dem


def test_ajuste_sem_prova_de_tributacao_original_exige_revisao():
    with pytest.raises(ConferenciaPendente, match="Confirme a tributação"):
        indicar_revisao_periodo_original(empresa_id=CTX.empresa_id, periodo_original="2026-12",
                                        evento="cancelamento", data_evento=date(2027, 1, 1), evidencia="evento",
                                        receita_original_tributada_confirmada=False)


def test_recebimento_e_estorno_posteriores_exigem_revisao():
    p = replace(P1, recebimentos=(R1, replace(R2, estorno_em=date(2027, 1, 20), evidencia_estorno="evento")))
    dem = demonstrar(CTX, (replace(OP, parcelas=(p, P2)),))
    assert dem.total_acrescimo == D("600")
    with pytest.raises(ConferenciaPendente, match="estorno ou ajuste fiscal"):
        conferir_recebimentos_posteriores(dem, (C1,))
