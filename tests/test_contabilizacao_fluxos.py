"""Auditoria da contabilização: PDV (venda, abertura e fechamento), NFS-e, CT-e e a OS de peça e serviço."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import lancamentos_auto as L
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter
from tests.contabil_asserts import cancelar_com_retorno
from tests.test_fatura import _partidas
from tests.test_lancamentos_auto import _por_conta
from tests.test_pdv_fluxo import _estoque, _forma, _liberar, _loja, _venda_com_itens
from tests.test_pdv_fluxo import _produto as _produto_pdv

CAIXA_PDV, CAIXA = "1.1.01.001.002", "1.1.01.001.001"


def _regime(env, regime):
    env["core.company"].browse([env.company_id]).write({"regime_tributario": regime})
    R.limpar_cache(env)


def _auto(env, codigo, chave):
    return list(env["fin.movimento"].search(Filter.eq("ref", L.referencia(codigo, chave)), limit=10))


def _pular_se_pdv_gera_fatura(env):
    """Com a fatura do PDV (pos.venda.movimento_id) a receita e o CMV vêm da fatura; este lançamento direto fica desligado."""
    if "movimento_id" in type(env["pos.venda"])._fields:
        pytest.skip("PDV com fatura: o lançamento direto da venda fica desligado")


def _saldo_conta(env, codigo):
    """Débito menos crédito de uma conta nos lançamentos automáticos da empresa."""
    total = D("0")
    for mov in env["fin.movimento"].search(Filter.and_(Filter.eq("origem", L.ORIGEM), Filter.eq("estado", "lancado")), limit=10000):
        for c, d, k, _t in _partidas(env, mov):
            if c == codigo:
                total += d - k
    return total


# --------------------------------------------------------------------------- PDV: venda
def test_venda_do_pdv_lanca_recebimento_por_forma_receita_e_cmv_e_o_cancelamento_estorna_uma_vez(make_env, monkeypatch):
    with make_env("C") as env:
        _pular_se_pdv_gera_fatura(env)
        plano_padrao.aplicar(env)
        dinheiro, pix = _forma(env, "dinheiro", "Dinheiro"), _forma(env, "pix", "PIX")
        arroz = _produto_pdv(env, preco="10.00")
        arroz.write({"valor_compra": D("4.00")})
        caixa, sessao, ponto = _loja(env)
        _estoque(env, arroz, ponto, 10)
        venda = _venda_com_itens(env, caixa, (arroz, 3))                       # 30,00
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "20.00", "valor_recebido": "50.00"},
                                    {"forma_id": pix.id, "valor": "10.00"}])
        [mov] = _auto(env, "pdv_venda", venda.id)
        assert mov.estado == "lancado" and mov.origem == L.ORIGEM
        saldo = _por_conta(env, mov)
        assert saldo[CAIXA_PDV] == D("20.00")                                  # dinheiro aplicado, sem o troco
        assert saldo[F.conta(env, "banco").codigo] == D("10.00")    # PIX no banco
        assert saldo[F.conta(env, "receita").codigo] == D("-30.00")
        assert saldo[F.conta(env, "cmv").codigo] == D("12.00") and saldo[F.conta(env, "estoque").codigo] == D("-12.00")
        assert sum(saldo.values()) == D("0")
        L.lancar_venda_pdv(env, env["pos.venda"].browse([venda.id]))           # de novo: não duplica
        assert len(_auto(env, "pdv_venda", venda.id)) == 1
        _liberar(monkeypatch)
        S.cancelar(env, venda.id, "Cliente desistiu da compra no balcao")
        mov = env["fin.movimento"].browse([mov.id])
        assert mov.estornado and env["fin.movimento"].search_count(Filter.eq("estorno_de", mov.id)) == 1
        [rev] = env["fin.movimento"].search(Filter.eq("estorno_de", mov.id))
        saldo_rev = _por_conta(env, rev)
        assert saldo_rev[CAIXA_PDV] == D("-20.00") and saldo_rev[F.conta(env, "receita").codigo] == D("30.00")
        assert all(saldo[c] + saldo_rev[c] == D("0") for c in saldo)              # o estorno zera cada conta


def test_venda_do_pdv_no_cartao_fica_a_receber_da_operadora_e_crediario_no_cliente(make_env):
    with make_env("C") as env:
        _pular_se_pdv_gera_fatura(env)
        plano_padrao.aplicar(env)
        cartao, cred = _forma(env, "cartao_credito", "Cartão de crédito"), _forma(env, "crediario", "Crediário")
        item = _produto_pdv(env, preco="10.00")
        caixa, _s, _p = _loja(env)
        v1 = _venda_com_itens(env, caixa, (item, 2))
        S.finalizar(env, v1.id, [{"forma_id": cartao.id, "valor": "20.00"}], ignorar_bloqueio=True)
        [m1] = _auto(env, "pdv_venda", v1.id)
        assert _por_conta(env, m1)[R.CARTAO_CREDITO] == D("20.00")
        cliente = env["core.parceiro"].create({"nome": "Cliente fiado", "tipo_pessoa": "fisica", "eh_cliente": True})
        v2 = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, v2.id, item.id, 1)
        env["pos.venda"].browse([v2.id]).write({"cliente_id": cliente.id})
        S.finalizar(env, v2.id, [{"forma_id": cred.id, "valor": "10.00"}], ignorar_bloqueio=True)
        [m2] = _auto(env, "pdv_venda", v2.id)
        assert m2.parceiro_id == cliente.id
        assert _por_conta(env, m2)[F.conta_do_parceiro(env, cliente.id, "receber").codigo] == D("10.00")


# --------------------------------------------------------------------------- PDV: abertura e fechamento
def test_abertura_leva_o_fundo_para_a_gaveta_e_o_fechamento_recolhe_e_zera(make_env):
    with make_env("C") as env:
        _pular_se_pdv_gera_fatura(env)
        plano_padrao.aplicar(env)
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto_pdv(env, preco="10.00")
        caixa, sessao, _p = _loja(env)                                         # fundo de troco 100,00
        [ab] = _auto(env, "pdv_abertura", sessao.id)
        assert _por_conta(env, ab) == {CAIXA_PDV: D("100.00"), CAIXA: D("-100.00")}
        venda = _venda_com_itens(env, caixa, (arroz, 2))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "20.00"}], ignorar_bloqueio=True)
        S.sangria(env, sessao.id, "30.00", "Retirada para o cofre")
        S.fechar_sessao(env, sessao.id, {dinheiro.id: D("89.00")})            # sistema 90,00: falta 1,00
        [conf] = list(env["fin.sessao_forma"].search(Filter.eq("sessao_id", sessao.id), limit=5))
        [rec] = _auto(env, "pdv_recolhimento_fechamento", conf.id)
        assert _por_conta(env, rec) == {CAIXA: D("89.00"), CAIXA_PDV: D("-89.00")}
        assert _saldo_conta(env, CAIXA_PDV) == D("0")                          # 100 + 20 venda − 30 sangria − 1 quebra − 89


# --------------------------------------------------------------------------- serviço (NFS-e), frete (CT-e) e a OS
NFSE = """<NFSe><infNFSe><valores><vBC>{base}</vBC><pAliqAplic>5.00</pAliqAplic>{iss}</valores>
<DPS><infDPS><valores><vServPrest><vServ>{base}</vServ></vServPrest><trib><tribMun><tribISSQN>1</tribISSQN>
<tpRetISSQN>1</tpRetISSQN><pAliq>5.00</pAliq></tribMun></trib></valores></infDPS></DPS></infNFSe></NFSe>"""
CTE = """<CTe><infCte><ide><tpCTe>{tp}</tpCTe></ide><vPrest><vTPrest>2000.00</vTPrest></vPrest>
<imp><ICMS><ICMS00><CST>00</CST><vBC>2000.00</vBC><pICMS>12.00</pICMS><vICMS>240.00</vICMS></ICMS00></ICMS></imp></infCte></CTe>"""


def _documento(env, documento, chave, xml, ambiente=1):
    return env["fiscal.emitido"].create({"company_id": env.company_id, "documento": documento, "chave": chave,
                                         "ambiente": ambiente, "serie": 1, "numero": 9, "situacao": "autorizada",
                                         "xml_autorizado": xml})


def test_nfse_lanca_iss_e_pis_cofins_do_regime_e_o_simples_deixa_para_o_das(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "presumido")
        em = _documento(env, "nfse_nacional", "DPS1", NFSE.format(base="1000.00", iss="<vISSQN>50.00</vISSQN>"))
        [mov] = _auto(env, "impostos_venda", em.chave)
        saldo = _por_conta(env, mov)
        assert saldo["3.2.03.001.001"] == D("50.00") and saldo["2.1.01.005.013"] == D("-50.00")        # ISSQN
        assert saldo["3.2.03.001.002"] == D("6.50") and saldo["3.2.03.001.003"] == D("30.00")          # PIS 0,65% e COFINS 3%
        sem_valor = _documento(env, "nfse_nacional", "DPS2", NFSE.format(base="200.00", iss=""))
        [mov2] = _auto(env, "impostos_venda", sem_valor.chave)                                         # alíquota × serviço
        assert _por_conta(env, mov2)["3.2.03.001.001"] == D("10.00")
        _regime(env, "simples")
        simples = _documento(env, "nfse_nacional", "DPS3", NFSE.format(base="1000.00", iss="<vISSQN>50.00</vISSQN>"))
        assert not _auto(env, "impostos_venda", simples.chave)
        cancelar_com_retorno(em)                                                            # cancelamento estorna
        assert env["fin.movimento"].browse([mov.id]).estornado


def test_cte_lanca_o_icms_do_frete_prestado(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        em = _documento(env, "cte", "CTE1", CTE.format(tp=0))
        [mov] = _auto(env, "impostos_venda", em.chave)
        saldo = _por_conta(env, mov)
        assert saldo["3.2.03.001.004"] == D("240.00") and saldo["2.1.01.005.001"] == D("-240.00")
        assert saldo["3.2.03.001.002"] == D("33.00") and saldo["3.2.03.001.003"] == D("152.00")        # 1,65% e 7,6% de 2.000
        anulacao = _documento(env, "cte", "CTE2", CTE.format(tp=1))
        assert not _auto(env, "impostos_venda", anulacao.chave)
        mdfe = _documento(env, "mdfe", "MDFE1", "<MDFe/>")
        assert not _auto(env, "impostos_venda", mdfe.chave)                                            # MDF-e não tem valor


def test_os_com_peca_e_servico_lanca_receita_de_cada_um_e_o_cmv_so_da_peca(make_env):
    from tests.test_servico import _cliente, _os, _produto
    from mooduo.addons.mooduo_service import servico as OS

    with make_env("C") as env:
        plano_padrao.aplicar(env)
        cli = _cliente(env, documento="12345678909")
        peca = _produto(env, "AUD-PECA", valor_compra=D("4"))
        mao = _produto(env, "AUD-MAO", mao_de_obra=True)
        env["estoque.ponto"].create({"nome": "Oficina", "padrao": True})
        ordem = _os(env, cli, item_ids=[
            ("create", {"produto_id": peca.id, "tipo": "peca", "quantidade": D("2"), "preco_unitario": D("10")}),
            ("create", {"produto_id": mao.id, "tipo": "servico", "quantidade": D("1"), "preco_unitario": D("30")})])
        mov = OS.receber(env, ordem)
        saldo = _por_conta(env, mov)
        assert saldo[F.conta(env, "cmv").codigo] == D("8.00") and saldo[F.conta(env, "estoque").codigo] == D("-8.00")
        assert saldo["3.1.01.001.001"] == D("-20.00") and saldo["3.1.01.002.001"] == D("-30.00")
        assert sum(saldo.values()) == D("0")
