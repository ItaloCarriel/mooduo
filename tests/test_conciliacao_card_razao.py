"""Conciliação card × razão e trava da parcela (seção 9.5 do parecer do Contador sobre A Pagar/A Receber).

1. Relatório só leitura: contas de parceiro (próprias e padrão dos papéis, inclusive ``2.1.01.002.003``), saldos
   devedores e credores por parceiro sem compensar, parcelas incoerentes e recebimentos de faturas estornadas.
2. Situação da parcela conferida contra ``valor − pago``; o valor de parcela de fatura lançada não muda.
3. Estorno de fatura com recebimento sem ``fin.parcela_baixa``: só sinaliza, não estorna nem lança nada."""

from __future__ import annotations

import datetime as dt
import types
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fatura import conciliacao_card_razao as CR
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from tests.test_devolucao_modulos import _venda


def _contra(env, mov):
    return [ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida"]


def _parcela(env, mov):
    return list(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=10))[0]


def _lancamento(env, linhas, ref):
    mov = env["fin.movimento"].create({"tipo": "lancamento", "data": dt.date.today(), "ref": ref})
    mov.write({"linha_ids": [("create", {"sequencia": 10 * (i + 1), "tipo_linha": "lancamento", **ln})
                             for i, ln in enumerate(linhas)]})
    return F.lancar(env, env["fin.movimento"].browse([mov.id]))


def _receber_tudo(env, fat):
    dia = F.diarios_de_pagamento(env)[0]
    return F.pagar_ou_receber(env, _contra(env, fat)[0].id, dia.id)


def _num(env):
    return env["fin.movimento"].search_count(Filter.eq("company_id", env.company_id))


# --------------------------------------------------------------------------- 2. trava da parcela
def test_parcela_paga_com_valor_menos_pago_positivo_e_recusada(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        p = _parcela(env, fat)
        with pytest.raises(F.FaturaErro, match="paga com R\\$ 100,00"):
            p.write({"situacao": "paga"})


def test_parcela_aberta_ja_quitada_e_recusada(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        p = _parcela(env, fat)
        with pytest.raises(F.FaturaErro, match="aberta já quitada"):
            p.write({"pago": D("100.00")})
        p.write({"pago": D("100.00"), "situacao": "paga"})                 # coerente passa
        assert env["fin.parcela"].browse([p.id]).saldo == D("0")


def test_valor_de_parcela_de_fatura_lancada_nao_muda(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        p = _parcela(env, fat)
        with pytest.raises(F.FaturaErro, match="fatura lançada"):
            p.write({"valor": D("60.00")})
        p.write({"valor": D("100.00")})                                    # mesmo valor não é troca
        with F.permitir_valor_de_parcela_lancada():                        # só a correção com rastro libera
            p.write({"valor": D("90.00")})
        assert env["fin.parcela"].browse([p.id]).valor == D("90.00")
        with pytest.raises(F.FaturaErro, match="fatura lançada"):
            p.write({"valor": D("80.00")})                                 # a liberação acaba com o bloco


def test_baixa_parcial_total_e_estorno_continuam_coerentes(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        dia = F.diarios_de_pagamento(env)[0]
        ln = _contra(env, fat)[0]
        F.pagar_ou_receber(env, ln.id, dia.id, valor=D("30.00"))
        p = _parcela(env, fat)
        assert (p.situacao, p.pago, p.saldo) == ("aberta", D("30.00"), D("70.00"))
        pag = F.pagar_ou_receber(env, ln.id, dia.id)
        p = _parcela(env, fat)
        assert (p.situacao, p.pago, p.saldo) == ("paga", D("100.00"), D("0"))
        F.estornar_movimento(env, pag)
        p = _parcela(env, fat)
        assert (p.situacao, p.pago, p.saldo) == ("aberta", D("30.00"), D("70.00"))


def test_parcela_antiga_incoerente_nao_trava_outra_edicao_nem_e_corrigida(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        p = _parcela(env, fat)
        env.conn.execute("UPDATE fin_parcela SET situacao = 'paga', saldo = 0 WHERE id = %s", (p.id,))   # como a D2
        env["fin.parcela"].browse([p.id]).write({"boleto_codigo": "123"})
        p = env["fin.parcela"].browse([p.id])
        assert (p.situacao, p.pago, p.saldo, p.boleto_codigo) == ("paga", D("0"), D("0"), "123")


# --------------------------------------------------------------------------- 1. relatório
def test_conciliacao_inclui_conta_padrao_e_nao_compensa_devedor_com_credor(make_env):
    with make_env("A") as env:
        padrao = F.conta(env, "pagar")
        assert padrao.codigo == "2.1.01.002.003"
        estoque, banco = F.conta(env, "estoque"), F.conta(env, "banco")
        f1 = env["core.parceiro"].create({"nome": "Fornecedor Conta Padrao", "tipo_pessoa": "juridica"})
        f2 = env["core.parceiro"].create({"nome": "Fornecedor Com Credito", "tipo_pessoa": "juridica"})
        conta_f2 = F.conta_do_parceiro(env, f2.id, "pagar")
        _lancamento(env, [{"conta_id": estoque.id, "nome": "Compra", "debito": D("300"), "credito": D("0")},
                          {"conta_id": padrao.id, "parceiro_id": f1.id, "nome": "Duplicata", "debito": D("0"),
                           "credito": D("300")}], "teste:d1")
        _lancamento(env, [{"conta_id": conta_f2.id, "parceiro_id": f2.id, "nome": "Crédito devolução",
                           "debito": D("45"), "credito": D("0")},
                          {"conta_id": banco.id, "nome": "Banco", "debito": D("0"), "credito": D("45")}], "teste:d3")
        doc = CR.conciliar(env, env.company_id)
        assert padrao.id in CR.contas_de_parceiro(env)
        [credor] = [x for x in doc["saldos_credores"] if x["parceiro"] == "Fornecedor Conta Padrao"]
        [devedor] = [x for x in doc["saldos_devedores"] if x["parceiro"] == "Fornecedor Com Credito"]
        assert (credor["grupo"], credor["saldo"], [c["conta"] for c in credor["contas"]]) == (
            "fornecedores", "300.00", ["2.1.01.002.003"])
        assert (devedor["grupo"], devedor["saldo"]) == ("fornecedores", "45.00")   # fornecedor devedor: a receber
        assert not [x for x in doc["saldos_credores"] if x["parceiro"] == "Fornecedor Com Credito"]
        r = doc["resumo"]
        assert D(r["razao_pagar_a_fornecedores"]) >= D("300") and D(r["razao_receber_de_fornecedores"]) >= D("45")
        assert D(r["razao_receber_saldos_devedores"]) == D(r["razao_receber_de_clientes"]) + D(
            r["razao_receber_de_fornecedores"])
        assert any(x["conta"] == "2.1.01.002.003" and x["parceiro"] == "Fornecedor Conta Padrao"
                   for x in doc["detalhe_por_conta"])


def test_conciliacao_soma_contas_do_mesmo_fornecedor_mas_nao_cliente_com_fornecedor(make_env):
    with make_env("A") as env:
        padrao, banco = F.conta(env, "pagar"), F.conta(env, "banco")
        estoque = F.conta(env, "estoque")
        forn = env["core.parceiro"].create({"nome": "Fornecedor Duas Contas", "tipo_pessoa": "juridica"})
        propria = F.conta_do_parceiro(env, forn.id, "pagar")
        clientes = F.conta(env, "receber")
        _lancamento(env, [{"conta_id": estoque.id, "nome": "Compra", "debito": D("100"), "credito": D("0")},
                          {"conta_id": padrao.id, "parceiro_id": forn.id, "nome": "Duplicata", "debito": D("0"),
                           "credito": D("100")}], "teste:padrao")
        _lancamento(env, [{"conta_id": propria.id, "parceiro_id": forn.id, "nome": "Abatimento", "debito": D("80"),
                           "credito": D("0")},
                          {"conta_id": estoque.id, "nome": "Devolução", "debito": D("0"), "credito": D("80")}],
                    "teste:abatimento")
        _lancamento(env, [{"conta_id": banco.id, "nome": "Banco", "debito": D("30"), "credito": D("0")},
                          {"conta_id": clientes.id, "parceiro_id": forn.id, "nome": "Adiantamento", "debito": D("0"),
                           "credito": D("30")}], "teste:cliente")
        doc = CR.conciliar(env, env.company_id)
        meus = [x for x in doc["saldos_credores"] + doc["saldos_devedores"] if x["parceiro"] == "Fornecedor Duas Contas"]
        por_grupo = {x["grupo"]: x for x in meus}
        assert set(por_grupo) == {"fornecedores", "clientes"}
        assert por_grupo["fornecedores"]["saldo"] == "20.00"                    # 100 na padrão − 80 na própria
        assert len(por_grupo["fornecedores"]["contas"]) == (1 if propria.id == padrao.id else 2)
        assert por_grupo["fornecedores"] in doc["saldos_credores"]
        assert por_grupo["clientes"] in doc["saldos_credores"] and por_grupo["clientes"]["saldo"] == "30.00"


def test_conciliacao_lista_parcela_incoerente(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        p = _parcela(env, fat)
        env.conn.execute("UPDATE fin_parcela SET situacao = 'paga', saldo = 0 WHERE id = %s", (p.id,))
        [item] = [x for x in CR.parcelas_incoerentes(env) if x["parcela_id"] == str(p.id)]
        assert (item["motivo"], item["valor_menos_pago"], item["documento"]) == (
            "paga com valor − pago > 0", "100.00", fat.nome)
        assert CR.conciliar(env, env.company_id)["resumo"]["parcelas_incoerentes"] >= 1


# --------------------------------------------------------------------------- 3. estorno com recebimento sem baixa
def test_aviso_sem_baixa_preserva_referencia_e_formata_so_o_valor():
    pags = [
        types.SimpleNamespace(nome="LCT/XVD5/2026/00001", valor_total=D("1234.56")),
        types.SimpleNamespace(nome="LCT/A.B/2026/00002", valor_total=D("10.01")),
    ]
    aviso = CR.aviso_pagamentos_sem_baixa(pags)
    assert "LCT/XVD5/2026/00001 (R$ 1.234,56), LCT/A.B/2026/00002 (R$ 10,01)" in aviso
    assert "Nenhum lançamento automático" in aviso


def test_estorno_com_recebimento_sem_baixa_so_sinaliza(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        pag = _receber_tudo(env, fat)
        # recebimento antigo (como o LCT/2026/00002): sem baixa viva na parcela, só o vínculo da linha
        env.conn.execute("UPDATE fin_parcela_baixa SET estornada = true WHERE pagamento_id = %s", (pag.id,))
        assert [p.id for p in CR.pagamentos_sem_baixa(env, fat)] == [pag.id]
        antes = _num(env)
        rev = F.estornar_movimento(env, fat)
        assert _num(env) == antes + 1                                      # só o documento de estorno; nada lançado
        pag = env["fin.movimento"].browse([pag.id])
        assert pag.estado == "lancado" and not pag.estornado               # não estornou o recebimento
        nota = env["fin.movimento"].browse([rev.id]).narracao
        assert "Atenção" in nota and pag.nome in nota and "Nenhum lançamento automático" in nota
        [item] = [x for x in CR.recebimentos_de_faturas_estornadas(env) if x["fatura_id"] == str(fat.id)]
        assert (item["pagamento"], item["com_baixa"], item["valor"]) == (pag.nome, False, "100.00")
        assert item["estorno"] == env["fin.movimento"].browse([rev.id]).nome


def test_estorno_com_baixa_continua_estornando_o_recebimento_sem_aviso(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        pag = _receber_tudo(env, fat)
        assert CR.pagamentos_sem_baixa(env, fat) == []
        rev = F.estornar_movimento(env, fat)
        assert env["fin.movimento"].browse([pag.id]).estornado
        assert "Atenção" not in (env["fin.movimento"].browse([rev.id]).narracao or "")
        assert not [x for x in CR.recebimentos_de_faturas_estornadas(env) if x["fatura_id"] == str(fat.id)]


def test_comando_conciliacao_e_so_leitura(make_env):
    from mooduo.addons.mooduo_financeiro import comandos as C

    assert "conciliacao" in C.SO_LEITURA and "conciliacao" in C.ACOES
    args = types.SimpleNamespace(empresa="01a1e9e8-0f3b-73fb-ac01-8006372371cb", aplicar=True, por="x",
                                 acao="conciliacao", saida="/tmp")
    assert C.executar(args) == 2                                           # recusa --aplicar antes de abrir o banco
    with make_env("A") as env:
        doc = C.ACOES["conciliacao"](env, env.company_id, types.SimpleNamespace(aplicar=False))
        assert doc["so_leitura"] and doc["aplicado"] is False
        assert env.conn.execute("SHOW transaction_read_only").fetchone()[0] == "on"
        with pytest.raises(Exception):                                    # noqa: B017 — qualquer gravação falha
            env["core.parceiro"].create({"nome": "Não grava"})
