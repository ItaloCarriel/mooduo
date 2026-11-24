"""Rejeição 395 da NFC-e: o QR Code leva o endereço que a própria UF cadastrou (Rondônia: portal oficial da NFC-e)."""

from __future__ import annotations

import pytest

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import roteamento
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao

RO_QR = "http://www.nfce.sefin.ro.gov.br/consultanfce/consulta.jsp"
RO_CHAVE = "www.sefin.ro.gov.br/nfce/consulta"


@pytest.mark.parametrize("ambiente", [2])
def test_rondonia_usa_os_enderecos_do_portal_da_nfce(ambiente):
    u = roteamento.urls_qrcode("nfce", "ro", ambiente)
    assert (u.qr, u.consulta) == (RO_QR, RO_CHAVE)


def test_endereco_da_uf_vale_mais_que_o_do_autorizador():
    tab = roteamento.tabela()
    assert tab["qrcode_uf"]["nfce"]["RO"]["qrcode"][1] == RO_QR and tab["qrcode_uf"]["nfce"]["RO"]["qrcode"][2] == RO_QR
    assert "qrcode" not in tab["autorizadores"]["SVRS"]["nfce"]                                   # o QR Code é por UF, não por autorizador


def test_producao_segue_bloqueada_ate_conferir_a_uf():
    with pytest.raises(ErroConfiguracao, match="não conferida"):
        roteamento.urls_qrcode("nfce", "RO", 1)
