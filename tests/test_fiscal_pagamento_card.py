"""Rejeição 391 da NFC-e: cartão e PIX pedem o grupo ``card`` (tpIntegra) na forma de pagamento."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd

from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as V

from .test_fiscal_nfe import HOJE, assinador, nota  # noqa: F401


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")


def _pag(forma: str):
    nf = nota()
    nf.pagamentos = [B.Pagamento(forma, nf.itens[0].valor_produto, "OUTROS" if forma == "99" else "")]
    el, _ = B.montar(nf)
    return el, el.xpath("//*[local-name()='detPag']")[0]


@pytest.mark.parametrize("forma", ["03", "04", "17"])
def test_cartao_e_pix_levam_o_grupo_card_e_passam_no_xsd(forma, assinador):
    el, det = _pag(forma)
    assert det.xpath("string(*[local-name()='card']/*[local-name()='tpIntegra'])") == "2"
    assert [etree_nome for etree_nome in (c.tag.split("}")[1] for c in det)][-2:] == ["vPag", "card"]   # card depois de vPag
    T.assinar_nfe(el, assinador, em=HOJE)
    assert V.validar_nfe(el, em=HOJE).id == "PL_010h"


@pytest.mark.parametrize("forma", ["01", "15", "99"])
def test_outras_formas_nao_levam_card(forma):
    _el, det = _pag(forma)
    assert not det.xpath("*[local-name()='card']")
