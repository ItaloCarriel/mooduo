"""Lacunas da contabilidade fechadas: ICMS-ST e IPI da venda, DAS do Simples, apuração e guias, cartão, transferência,
linhas do extrato sem título e o recebimento da venda do PDV que vira fatura."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import apuracao as AP
from mooduo.addons.mooduo_financeiro import lancamentos_auto as L
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro import tesouraria as T
from mooduo.orm import Filter
from tests.contabil_asserts import cancelar_com_retorno
from tests.test_fatura import _partidas

NFE = """<NFe><infNFe><ide><tpNF>1</tpNF><finNFe>1</finNFe></ide><total><ICMSTot><vBC>1000.00</vBC>
<vICMS>{icms}</vICMS><vST>{st}</vST><vFCPST>0.00</vFCPST><vProd>1000.00</vProd><vDesc>0.00</vDesc><vIPI>{ipi}</vIPI>
<vPIS>16.50</vPIS><vCOFINS>76.00</vCOFINS><vNF>1000.00</vNF></ICMSTot></total></infNFe></NFe>"""


def _regime(env, regime):
    env["core.company"].browse([env.company_id]).write({"regime_tributario": regime})
    R.limpar_cache(env)


def _auto(env, codigo, chave):
    return list(env["fin.movimento"].search(Filter.eq("ref", L.referencia(codigo, chave)), limit=10))


def _saldo(env, mov):
    out = {}
    for c, d, k, _t in _partidas(env, mov):
        out[c] = out.get(c, D("0")) + d - k
    return out


def _emitido(env, chave, *, icms="180.00", st="0.00", ipi="0.00", documento="nfe", **extra):
    return env["fiscal.emitido"].create({"company_id": env.company_id, "documento": documento, "chave": chave,
                                         "modelo": 55, "ambiente": 1, "serie": 1, "numero": 9, "situacao": "autorizada",
                                         "xml_autorizado": NFE.format(icms=icms, st=st, ipi=ipi), **extra})


# --------------------------------------------------------------------------- ICMS-ST e IPI
def test_st_e_ipi_da_venda_viram_titulo_do_cliente_e_estornam_no_cancelamento(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        em = _emitido(env, "35261100000000000100550010000000121000000121", st="50.00", ipi="30.00")
        [mov] = _auto(env, "st_ipi_venda", em.chave)
        s = _saldo(env, mov)
        assert s[R.CLIENTES] == D("80.00")
        assert s["2.1.01.005.003"] == D("-50.00") and s["2.1.01.005.015"] == D("-30.00")
        em.write({"motivo": "regravado"})
        assert len(_auto(env, "st_ipi_venda", em.chave)) == 1
        cancelar_com_retorno(em)
        assert env["fin.movimento"].browse([mov.id]).estornado


def test_st_da_venda_com_fatura_gera_parcela_a_receber_do_cliente(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "simples")
        cli = env["core.parceiro"].create({"nome": "Cliente ST", "tipo_pessoa": "juridica", "eh_cliente": True})
        fat = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": cli.id, "valor_total": D("1000")})
        em = _emitido(env, "35261100000000000100550010000000131000000131", icms="0.00", st="45.00",
                      origem_modelo="fin.movimento", origem_id=str(fat.id))
        [mov] = _auto(env, "st_ipi_venda", em.chave)
        [parcela] = list(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=5))
        assert parcela.valor == D("45.00") and parcela.situacao == "aberta"
        contra = [ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida"]
        assert len(contra) == 1 and contra[0].parcela_id == parcela.id and F.acao_da_linha("lancamento", contra[0]) == "receber"


# --------------------------------------------------------------------------- DAS
def test_aliquota_efetiva_do_simples_pelo_anexo():
    assert L.aliquota_efetiva_simples(0) == D("4.00")
    assert L.aliquota_efetiva_simples(D("500000")) == D("6.7280")          # (500000 × 9,5% − 13.860) / 500000
    assert L.aliquota_efetiva_simples(D("100000"), "III") == D("6.0000")


def test_das_estimado_na_venda_do_simples_e_estornado_no_cancelamento(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "simples")
        em = _emitido(env, "35261100000000000100550010000000141000000141")
        [mov] = _auto(env, "das_venda", em.chave)
        s = _saldo(env, mov)
        assert s["3.2.03.001.007"] == D("40.00") and s["2.1.01.005.017"] == D("-40.00")      # 1ª faixa: 4%
        assert not _auto(env, "impostos_venda", em.chave)                                      # sem ICMS/PIS/COFINS
        cancelar_com_retorno(em)
        assert env["fin.movimento"].browse([mov.id]).estornado


# --------------------------------------------------------------------------- apuração e guias
def test_apuracao_compensa_credito_e_gera_guia_uma_vez(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        hoje = F._hoje(env)
        _emitido(env, "35261100000000000100550010000000151000000151")                           # ICMS 180 a recolher
        recolher, recuperar = R.contas_da_regra(env, "apuracao_icms")
        estoque = F.conta(env, "estoque")
        L.lancar_partidas(env, "teste:credito", [(recuperar, D("50"), D("0"), "Crédito"), (estoque, D("0"), D("50"), "Crédito")])
        res = {r["imposto"]: r for r in AP.apurar_mes(env, hoje.year, hoje.month)}
        assert res["icms"]["compensado"] == D("50.00") and res["icms"]["guia"] == D("130.00")
        assert res["pis"]["guia"] == D("16.50") and res["cofins"]["guia"] == D("76.00")
        guia = res["icms"]["guia_movimento"]
        [parcela] = list(env["fin.parcela"].search(Filter.eq("movimento_id", guia.id), limit=5))
        assert parcela.valor == D("130.00") and parcela.vencimento == AP._vencimento(hoje.year, hoje.month, 10)
        assert AP.guias_em_aberto(env, "icms", AP._fim_do_mes(hoje.year, hoje.month)) == D("130.00")
        de_novo = {r["imposto"]: r for r in AP.apurar_mes(env, hoje.year, hoje.month)}
        assert de_novo["icms"]["guia"] == 0 and len(_auto(env, "guia_icms", AP.competencia(hoje.year, hoje.month))) == 1
        assert AP.saldo_conta(env, recuperar, AP._fim_do_mes(hoje.year, hoje.month)) == D("0.00")


def test_apuracao_do_simples_acerta_o_das_pelo_pgdas(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "simples")
        hoje = F._hoje(env)
        _emitido(env, "35261100000000000100550010000000161000000161")                           # DAS estimado 40
        res = {r["imposto"]: r for r in AP.apurar_mes(env, hoje.year, hoje.month, das_real="42.50")}
        assert res["das"]["guia"] == D("42.50") and res["icms"]["guia"] == 0


# --------------------------------------------------------------------------- cartão, transferência, extrato
def test_liquidacao_do_cartao_lanca_liquido_taxa_e_baixa_o_bruto(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        mov = T.liquidar_cartao(env, "credito", "100.00", "97.00", chave="lote-1")
        s = _saldo(env, mov)
        assert s[R.BANCO] == D("97.00") and s["5.1.04.001.006"] == D("3.00") and s[R.CARTAO_CREDITO] == D("-100.00")
        assert T.liquidar_cartao(env, "credito", "100.00", "97.00", chave="lote-1").id == mov.id
        with pytest.raises(T.TesourariaErro):
            T.liquidar_cartao(env, "debito", "90.00", "97.00", chave="lote-2")


def test_transferencia_entre_contas_bancarias(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        [dia] = F.diarios_de_pagamento(env)[:1]
        a = env["fin.conta_bancaria"].browse([dia.conta_bancaria_id])
        outra = R.conta_por_codigo(env, R.CAIXA_PDV)
        b = env["fin.conta_bancaria"].create({"nome": "Banco 2", "tipo_conta": "corrente", "conta_id": outra.id})
        mov = T.transferir(env, a.id, b.id, "250.00", chave="t1")
        s = _saldo(env, mov)
        assert s[R.CAIXA_PDV] == D("250.00") and sum(s.values()) == 0
        dep = T.transferir(env, "caixa", a.id, "40.00", chave="t2")
        assert _saldo(env, dep)[R.CAIXA] == D("-40.00")
        with pytest.raises(T.TesourariaErro):
            T.transferir(env, a.id, a.id, "1.00")


def test_classificacao_das_linhas_do_extrato():
    assert T.classificar("TARIFA PACOTE SERVICOS", "debito") == "tarifa_bancaria"
    assert T.classificar("Tar. cobrança boleto", "debito") == "tarifa_boleto"
    assert T.classificar("IOF S/ SALDO DEVEDOR", "debito") == "iof"
    assert T.classificar("RENDIMENTO APLIC AUTOMATICA", "credito") == "rendimento_aplicacao"
    assert T.classificar("CIELO S.A. VENDAS DEBITO", "credito") == "repasse_cartao_debito"
    assert T.classificar("REDE CREDITO LOTE 123", "credito") == "repasse_cartao_credito"
    assert T.classificar("PIX RECEBIDO MARIA", "credito") is None


def test_linha_do_extrato_sem_titulo_lanca_e_concilia(make_env):
    with make_env("C") as env:
        if "fin.extrato_bancario" not in env:
            pytest.skip("extrato bancário não instalado nesta versão")
        plano_padrao.aplicar(env)
        [dia] = F.diarios_de_pagamento(env)[:1]
        ext = env["fin.extrato"].create({"conta_bancaria_id": dia.conta_bancaria_id, "nome": "Extrato", "formato": "ofx"})
        tarifa = env["fin.extrato_bancario"].create({"extrato_id": ext.id, "conta_bancaria_id": dia.conta_bancaria_id,
                                                     "identificador_externo": "x1", "data": F._hoje(env), "valor": D("12.90"),
                                                     "tipo": "debito", "descricao": "TARIFA MENSALIDADE"})
        pix = env["fin.extrato_bancario"].create({"extrato_id": ext.id, "conta_bancaria_id": dia.conta_bancaria_id,
                                                  "identificador_externo": "x2", "data": F._hoje(env), "valor": D("5"),
                                                  "tipo": "credito", "descricao": "PIX RECEBIDO"})
        assert T.lancar_extrato_automatico(env, ext) == 1
        linha = env["fin.extrato_bancario"].browse([tarifa.id])
        assert linha.conciliado and linha.movimento_id
        s = _saldo(env, env["fin.movimento"].browse([linha.movimento_id]))
        assert s["5.1.04.001.004"] == D("12.90")
        assert not env["fin.extrato_bancario"].browse([pix.id]).conciliado
        with pytest.raises(T.TesourariaErro):
            T.lancar_linha(env, pix.id)                       # texto não diz o que é: pede a regra


# --------------------------------------------------------------------------- PDV com fatura
def test_venda_do_pdv_faturada_baixa_o_titulo_do_que_foi_pago_no_caixa(make_env):
    from mooduo.addons.mooduo_pos_retail import servico as S
    from tests.test_pdv_fluxo import _forma, _loja, _produto, _venda_com_itens

    with make_env("C") as env:
        if "movimento_id" not in env["pos.venda"]._fields:
            pytest.skip("venda do PDV ainda não vira fatura nesta versão")
        plano_padrao.aplicar(env)
        pix = _forma(env, "pix", "PIX")
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (_produto(env), 2))
        S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": "20.00"}])
        v = env["pos.venda"].browse([venda.id])
        [parcela] = list(env["fin.parcela"].search(Filter.eq("movimento_id", v.movimento_id), limit=5))
        assert parcela.situacao == "paga"
        [mov] = _auto(env, "pdv_recebimento", venda.id)
        assert _saldo(env, mov)[R.BANCO] == D("20.00")
        assert L.regularizar_recebimentos_pdv(env) == 0                                       # nada pendente, não duplica
