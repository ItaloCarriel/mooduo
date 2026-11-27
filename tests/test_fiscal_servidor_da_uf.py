"""NF-e e NFC-e usam o servidor da UF do emitente: as 27 UFs têm autorizador, serviços e (NFC-e) endereço de QR Code."""

from __future__ import annotations

import pytest

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import roteamento
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao

UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PR", "PI", "RJ",
       "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"]
SERVICOS = ["autorizacao", "retautorizacao", "consulta", "status", "evento", "inutilizacao"]
PROPRIOS_NFE = {"AM", "BA", "GO", "MG", "MS", "MT", "PE", "PR", "RS", "SP"}


@pytest.mark.parametrize("uf", UFS)
def test_nfe_tem_servidor_em_homologacao_para_toda_uf(uf):
    for servico in SERVICOS:
        d = roteamento.destino("nfe", uf, servico, 2)
        assert d.url.startswith("https://") and "?wsdl" not in d.url, (uf, servico, d.url)
    esperado = uf if uf in PROPRIOS_NFE else ("SVAN" if uf == "MA" else "SVRS")
    assert roteamento.destino("nfe", uf, "autorizacao", 2).autorizador == esperado


@pytest.mark.parametrize("uf", UFS)
def test_nfce_tem_servidor_e_qrcode_em_homologacao_para_toda_uf(uf):
    d = roteamento.destino("nfce", uf, "autorizacao", 2)
    assert d.url.startswith("https://")
    u = roteamento.urls_qrcode("nfce", uf, 2)
    assert u.qr and u.consulta


def test_o_servidor_acompanha_a_uf_da_empresa():
    assert "svrs" in roteamento.destino("nfe", "RO", "autorizacao", 2).url
    assert "fazenda.sp.gov.br" in roteamento.destino("nfe", "SP", "autorizacao", 2).url
    assert "fazenda.mg.gov.br" in roteamento.destino("nfe", "MG", "autorizacao", 2).url
    assert "sefaz.ba.gov.br" in roteamento.destino("nfe", "ba", "autorizacao", 2).url          # minúscula também vale
    assert roteamento.destino("nfce", "SP", "autorizacao", 2).url != roteamento.destino("nfe", "SP", "autorizacao", 2).url


def test_uf_inexistente_continua_recusada():
    with pytest.raises(ErroConfiguracao, match="nenhum autorizador"):
        roteamento.destino("nfe", "XX", "autorizacao", 2)


def test_producao_da_nfce_segue_bloqueada_onde_o_vinculo_da_uf_nao_foi_confirmado():
    with pytest.raises(ErroConfiguracao, match="não conferida"):
        roteamento.destino("nfce", "RO", "autorizacao", 1)
