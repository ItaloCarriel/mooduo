"""Plano A Pagar/A Receber, etapa 1: critério único de lado do título (defeitos a e b do parecer do Contador).

Card, filtro da lista de itens de diário e botão Pagar/Receber usam o lado da partida da contrapartida (débito = a
receber, crédito = a pagar), não o tipo do documento. Títulos em documento ``lancamento`` entram."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from tests.test_devolucao_modulos import _compra_com_credito, _linha, _venda


def _contra(env, mov):
    return [ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida"]


def _lado_no_card(env, mov):
    n = F.contas_em_aberto(env)
    return {p for p in ("pagar", "receber") if str(mov.id) in n[p]["movimentos"]}


def _confere_card_filtro_botao(env, mov, lado):
    """O card, o filtro da lista e o botão da linha dizem o mesmo lado."""
    assert _lado_no_card(env, mov) == {lado}
    contras = _contra(env, mov)
    assert contras and all(F.acao_da_linha(mov.tipo, ln) == lado for ln in contras)
    linhas = set(F.linhas_em_aberto(env, lado))
    outro = set(F.linhas_em_aberto(env, "receber" if lado == "pagar" else "pagar"))
    assert {str(ln.id) for ln in contras} <= linhas and not ({str(ln.id) for ln in contras} & outro)
    for p in env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=50):
        assert F.lado_do_titulo(env, p) == lado


def _titulo_lancamento(env, *, a_receber: bool, valor="50.00", nome="Guia"):
    """Lançamento com título (como guia de imposto, ICMS-ST/IPI do cliente ou débito de comissão)."""
    parceiro = env["core.parceiro"].create({"nome": f"Parceiro {nome}", "tipo_pessoa": "juridica"})
    conta_parc = F.conta_do_parceiro(env, parceiro.id, "receber" if a_receber else "pagar")
    outra = F.conta(env, "despesa_comissao")
    v = D(valor)
    mov = env["fin.movimento"].create({"tipo": "lancamento", "parceiro_id": parceiro.id, "data": dt.date.today(),
                                       "ref": f"teste:{nome}", "valor_total": v})
    mov.write({"linha_ids": [
        ("create", {"sequencia": 10, "tipo_linha": "contrapartida", "conta_id": conta_parc.id, "parceiro_id": parceiro.id,
                    "nome": nome, "debito": v if a_receber else D("0"), "credito": D("0") if a_receber else v,
                    "vencimento": dt.date.today()}),
        ("create", {"sequencia": 20, "tipo_linha": "lancamento", "conta_id": outra.id, "parceiro_id": parceiro.id,
                    "nome": nome, "debito": D("0") if a_receber else v, "credito": v if a_receber else D("0")})]})
    env["fin.parcela"].create({"movimento_id": mov.id, "numero": 1, "vencimento": dt.date.today(), "valor": v})
    return F.lancar(env, env["fin.movimento"].browse([mov.id]))


def test_venda_e_compra_continuam_cada_uma_no_seu_lado(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        _confere_card_filtro_botao(env, fat, "receber")
        _nota, compra, _item, _orig = _compra_com_credito(env)
        _confere_card_filtro_botao(env, compra, "pagar")


def test_devolucao_de_venda_ja_paga_fica_a_pagar_ao_cliente(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        dia = F.diarios_de_pagamento(env)[0]
        F.pagar_ou_receber(env, _contra(env, fat)[0].id, dia.id)                 # recebeu os 100
        antes = F.contas_em_aberto(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "2"}, "Produto errado")
        _confere_card_filtro_botao(env, dev, "pagar")
        depois = F.contas_em_aberto(env)
        assert depois["pagar"]["total"] - antes["pagar"]["total"] == D("20.00")
        assert depois["receber"]["total"] == antes["receber"]["total"]


def test_devolucao_de_compra_ja_paga_fica_a_receber_do_fornecedor(make_env):
    with make_env("A") as env:
        _nota, fat, item, _orig = _compra_com_credito(env)
        dia = F.diarios_de_pagamento(env)[0]
        for ln in _contra(env, fat):
            if F.residual_da_linha(env, ln, fat) > 0:
                F.pagar_ou_receber(env, ln.id, dia.id)                               # pagou a duplicata inteira
        antes = F.contas_em_aberto(env)
        dev = DV.devolver(env, fat.id, {item["linha_id"]: str(item["faturado"] / 2)}, "Mercadoria com defeito")
        _confere_card_filtro_botao(env, dev, "receber")
        depois = F.contas_em_aberto(env)
        assert depois["receber"]["total"] - antes["receber"]["total"] == dev.valor_total
        assert depois["pagar"]["total"] == antes["pagar"]["total"]


def test_guia_de_imposto_em_lancamento_entra_a_pagar(make_env):
    with make_env("A") as env:
        antes = F.contas_em_aberto(env)["pagar"]["total"]
        guia = _titulo_lancamento(env, a_receber=False, valor="80.00", nome="Guia ICMS")
        _confere_card_filtro_botao(env, guia, "pagar")
        assert F.contas_em_aberto(env)["pagar"]["total"] - antes == D("80.00")


def test_icms_st_ipi_do_cliente_e_debito_de_comissao_entram_a_receber(make_env):
    with make_env("A") as env:
        antes = F.contas_em_aberto(env)["receber"]["total"]
        st = _titulo_lancamento(env, a_receber=True, valor="45.00", nome="ICMS-ST do cliente")
        deb = _titulo_lancamento(env, a_receber=True, valor="12.00", nome="Débito de comissão")
        _confere_card_filtro_botao(env, st, "receber")
        _confere_card_filtro_botao(env, deb, "receber")
        assert F.contas_em_aberto(env)["receber"]["total"] - antes == D("57.00")


def test_estorno_nao_aparece_aberto_em_nenhum_lado(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        rev = F.estornar_movimento(env, fat)
        n = F.contas_em_aberto(env)
        for papel in ("pagar", "receber"):
            assert str(fat.id) not in n[papel]["movimentos"] and str(rev.id) not in n[papel]["movimentos"]
        assert not ({str(ln.id) for ln in _contra(env, fat)} & set(F.linhas_em_aberto(env, "receber")))


def test_rascunho_nao_e_titulo_em_aberto(make_env):
    with make_env("A") as env:
        guia = _titulo_lancamento(env, a_receber=False, nome="Guia em rascunho")
        rasc = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": guia.parceiro_id, "valor_total": D("30")})
        env["fin.parcela"].create({"movimento_id": rasc.id, "numero": 1, "vencimento": dt.date.today(), "valor": D("30")})
        assert not _lado_no_card(env, rasc)


def test_lado_da_partida_sem_valor_cai_no_tipo_do_documento():
    assert F.lado_da_partida(0, 0, "venda") == "receber"
    assert F.lado_da_partida(0, 0, "devolucao_compra") == "receber"
    assert F.lado_da_partida(0, 0, "compra") == "pagar"
    assert F.lado_da_partida(0, 0, "devolucao_venda") == "pagar"
    assert F.lado_da_partida(D("1"), 0, "devolucao_venda") == "receber"
    assert F.lado_da_partida(0, D("1"), "venda") == "pagar"
