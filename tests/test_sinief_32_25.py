"""Ajuste SINIEF 32/25, cláusula 3ª, §9º (desde 14/12/2026): NF-e de saída sobre NFC-e e CFOP 5929/6929.

Nada aqui fala com a SEFAZ: a trava roda antes da transmissão."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fiscal_br import servico
from mooduo.addons.mooduo_fiscal_br import sinief_32_25 as S
from tests.test_fiscal_nfe import nota

pytest_plugins = ("tests.test_fiscal_nfe",)

# cUF 11 · AAMM 2612 · CNPJ · modelo · série · número · tpEmis · cNF · DV (o DV não importa para a regra)
CHAVE_NFCE = "11" + "2612" + "12345678000195" + "65" + "001" + "000000123" + "1" + "12345678" + "9"
CHAVE_NFE = "11" + "2612" + "12345678000195" + "55" + "001" + "000000456" + "1" + "12345678" + "9"
DEPOIS = dt.date(2026, 12, 14)


def _com_cfop(cfop, **kw):
    nf = nota(**kw)
    nf.itens[0].cfop = cfop
    return nf


def test_chaves_de_teste_tem_o_modelo_certo():
    assert len(CHAVE_NFCE) == 44 and S.modelo_da_chave(CHAVE_NFCE) == 65
    assert len(CHAVE_NFE) == 44 and S.modelo_da_chave(CHAVE_NFE) == 55
    assert S.modelo_da_chave("123") is None


def test_saida_referenciando_nfce_e_bloqueada():
    nf = nota(tp_nf=1, fin_nfe=1, chaves_referenciadas=[CHAVE_NFCE])
    msgs = S.violacoes(nf, DEPOIS)
    assert len(msgs) == 1 and "NFC-e (modelo 65)" in msgs[0] and "SINIEF 32/25" in msgs[0] and CHAVE_NFCE in msgs[0]
    with pytest.raises(S.NotaVedadaSinief3225, match="NF-e bloqueada antes da transmissão"):
        S.exigir_permitida(nf, DEPOIS)
    # devolução de compra (finalidade 4, saída) também não pode referenciar NFC-e
    assert S.violacoes(nota(tp_nf=1, fin_nfe=4, chaves_referenciadas=[CHAVE_NFCE]), DEPOIS)


def test_complementar_finnfe_2_referenciando_nfce_passa():
    nf = nota(tp_nf=1, fin_nfe=2, chaves_referenciadas=[CHAVE_NFCE])
    assert S.violacoes(nf, DEPOIS) == []
    S.exigir_permitida(nf, DEPOIS)


@pytest.mark.parametrize("cfop", ["5929", "6929"])
def test_cfop_5929_6929_bloqueado(cfop):
    msgs = S.violacoes(_com_cfop(cfop), DEPOIS)
    assert len(msgs) == 1 and f"CFOP {cfop}" in msgs[0]
    with pytest.raises(S.NotaVedadaSinief3225):
        S.exigir_permitida(_com_cfop(cfop), DEPOIS)
    # vale também na entrada e na complementar
    assert S.violacoes(_com_cfop(cfop, tp_nf=0, fin_nfe=4), DEPOIS)
    assert S.violacoes(_com_cfop(cfop, fin_nfe=2), DEPOIS)


def test_as_duas_vedacoes_juntas_saem_na_mesma_mensagem():
    nf = _com_cfop("5929", tp_nf=1, chaves_referenciadas=[CHAVE_NFCE])
    assert len(S.violacoes(nf, DEPOIS)) == 2


def test_devolucao_de_venda_tpnf_0_referenciando_nfce_passa():
    nf = nota(tp_nf=0, fin_nfe=4, chaves_referenciadas=[CHAVE_NFCE])
    nf.itens[0].cfop = "1202"
    assert S.violacoes(nf, DEPOIS) == []
    S.exigir_permitida(nf, DEPOIS)


def test_saida_referenciando_nfe_modelo_55_passa():
    nf = nota(tp_nf=1, fin_nfe=4, chaves_referenciadas=[CHAVE_NFE])
    nf.itens[0].cfop = "5202"
    assert S.violacoes(nf, DEPOIS) == []


def test_nfce_e_periodo_anterior_nao_sao_objeto_da_regra():
    assert S.violacoes(_com_cfop("5929", modelo=65), DEPOIS) == []
    assert S.violacoes(nota(tp_nf=1, chaves_referenciadas=[CHAVE_NFCE]), dt.date(2026, 12, 13)) == []
    assert S.violacoes(nota(tp_nf=1, chaves_referenciadas=[CHAVE_NFCE]),
                       dt.datetime(2026, 12, 14, 0, 1)) != []
    assert S.violacoes(nota(tp_nf=1, chaves_referenciadas=[CHAVE_NFCE])) != []   # sem data: aplica


class _PassouDaTrava(Exception):
    pass


def _contexto_que_marca(env, documento):
    raise _PassouDaTrava(documento)


def test_emitir_nfe_recusa_antes_de_qualquer_contato_com_a_sefaz(monkeypatch):
    monkeypatch.setattr(servico, "contexto_emissao", _contexto_que_marca)
    for nf in (nota(tp_nf=1, chaves_referenciadas=[CHAVE_NFCE]), _com_cfop("5929"), _com_cfop("6929")):
        with pytest.raises(S.NotaVedadaSinief3225):
            servico.emitir_nfe(None, nf, em=DEPOIS)


def test_emitir_nfe_deixa_passar_devolucao_tpnf_0_e_complementar(monkeypatch):
    monkeypatch.setattr(servico, "contexto_emissao", _contexto_que_marca)
    dev = nota(tp_nf=0, fin_nfe=4, chaves_referenciadas=[CHAVE_NFCE])
    dev.itens[0].cfop = "1202"
    for nf in (dev, nota(tp_nf=1, fin_nfe=2, chaves_referenciadas=[CHAVE_NFCE])):
        with pytest.raises(_PassouDaTrava):
            servico.emitir_nfe(None, nf, em=DEPOIS)


def test_mensagem_em_portugues_e_erro_fiscal_para_a_tela():
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
    assert issubclass(S.NotaVedadaSinief3225, ErroFiscal)   # a tela /fiscal/fatura/<id>/emitir mostra ErroFiscal
    try:
        S.exigir_permitida(_com_cfop("6929"), DEPOIS)
    except S.NotaVedadaSinief3225 as exc:
        assert "não pode mais ser usado na NF-e" in str(exc) and "troque o CFOP" in str(exc)


# --------------------------------------------------------------------------- fluxo real da devolução
def _devolucao_de_venda_sobre_nfce(env):
    from mooduo.addons.mooduo_fatura import devolucao as DV
    from mooduo.addons.mooduo_fatura import servico as F
    from tests.test_devolucao_modulos import _linha
    from tests.test_fiscal_faturamento import preparar
    from tests.test_sm14_vinculo_cfop_nfe import _impostos_na_linha

    ped, _prod = preparar(env)
    fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
    lid = _linha(env, fat)
    _impostos_na_linha(env, lid, cfop="5102", cst_icms="00", icms_base=D("100"), icms_aliquota=D("17.5"),
                       icms_valor=D("17.50"), pis_valor=D("1.65"), cofins_valor=D("7.60"),
                       pis_base=D("100"), pis_aliquota=D("1.65"), cofins_base=D("100"), cofins_aliquota=D("7.6"))
    env["fiscal.emitido"].create({
        "company_id": env.company_id, "documento": "nfe", "chave": CHAVE_NFCE, "modelo": 55, "ambiente": 2,
        "serie": 1, "numero": 123, "situacao": "autorizada",
        "origem_modelo": "fin.movimento", "origem_id": str(fat.id),
    })
    env.conn.execute("UPDATE core_company SET fiscal_emite_nfe=true WHERE id=%s", (env.company_id,))
    return DV.devolver(env, fat.id, {lid: "1"}, "Devolução do cliente sobre NFC-e", frete={"frete_modalidade": "9"})


def test_devolucao_de_venda_real_sobre_nfce_monta_tpnf_0_e_passa(make_env):
    from mooduo.addons.mooduo_fatura import nfe_devolucao as ND

    with make_env("A") as env:
        dev = _devolucao_de_venda_sobre_nfce(env)
        nf = ND.montar_nota_da_devolucao(env, dev.id, serie=1, numero=9)
        assert nf.tp_nf == 0 and nf.fin_nfe == 4
        assert CHAVE_NFCE in nf.chaves_referenciadas
        assert S.violacoes(nf, DEPOIS) == []
        ND.preparar_rascunho(env, dev.id)          # não levanta a trava do SINIEF


def test_rascunho_da_devolucao_recusa_saida_sobre_nfce(make_env, monkeypatch):
    from mooduo.addons.mooduo_fatura import nfe_devolucao as ND

    with make_env("A") as env:
        dev = _devolucao_de_venda_sobre_nfce(env)
        # devolução de compra (tpNF=1) cuja origem informada é uma NFC-e
        monkeypatch.setattr(ND, "montar_nota_da_devolucao",
                            lambda *a, **k: nota(tp_nf=1, fin_nfe=4, chaves_referenciadas=[CHAVE_NFCE]))
        with pytest.raises(S.NotaVedadaSinief3225):
            ND.preparar_rascunho(env, dev.id)


def test_docs_nt_2025_002_e_e211120():
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    doc = (raiz / "docs/fiscal/ETAPA1_PL010I.md").read_text(encoding="utf-8")
    assert "NT 2025.002 v1.60 + v1.61" in doc
    assert "não implementar" in doc and "extinto na NT 2025.002 v1.40" in doc
    matriz = (raiz / "mooduo/addons/mooduo_fiscal_br/emissor/config/matriz_versoes.yaml").read_text(encoding="utf-8")
    assert matriz.count("2025.002 v1.60 + v1.61") == 2
