"""Documento auxiliar em PDF de tudo o que o Mooduo emite: DANFE, DANFE NFC-e, DACTE, DAMDFE e DANFSe.

Os XMLs autorizados vêm dos mesmos dublês de SEFAZ/ADN dos testes de emissão: o que sai do emissor é o que se imprime."""

from __future__ import annotations

import datetime as dt

import pytest

from mooduo.addons.mooduo_dfe import impressao
from mooduo.addons.mooduo_fiscal_br.emissor.cte import transmitter as TC
from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import transmitter as TM
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import transmitter as TN
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd

from .test_fiscal_cte import HOJE as HOJE_CTE
from .test_fiscal_cte import _ret as ret_cte
from .test_fiscal_cte import _soap as soap_cte
from .test_fiscal_cte import assinador, cte  # noqa: F401
from .test_fiscal_cte import sefaz as sefaz_cte
from .test_fiscal_mdfe import _ret as ret_mdfe
from .test_fiscal_mdfe import _soap as soap_mdfe
from .test_fiscal_mdfe import mdfe
from .test_fiscal_mdfe import sefaz as sefaz_mdfe
from .test_fiscal_nfse import adn, dps


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfse_nacional") or xsd.faltando("cte") or xsd.faltando("mdfe"):
        pytest.skip("XSD oficiais não instalados")


def _pdf(tipo: str, xml) -> bytes:
    pdf = impressao.gerar(tipo, xml)
    assert pdf[:5] == b"%PDF-" and len(pdf) > 2000
    from mooduo import __version__
    from tests.test_qa_dfe_impressao import _texto_pdf
    texto = _texto_pdf(pdf)
    assert "Impresso em" in texto and "mooduo.com.br" in texto and f"Mooduo v{__version__}" in texto
    return pdf


def test_rotulos_dos_documentos_auxiliares():
    assert [impressao.rotulo(t) for t in ("nfe", "nfce", "cte", "mdfe", "nfse_nacional")] == [
        "DANFE", "DANFE NFC-e", "DACTE", "DAMDFE", "DANFSe"]
    assert impressao.nome_arquivo("mdfe", "1" * 44) == "DAMDFE-" + "1" * 44 + ".pdf"
    with pytest.raises(impressao.ErroImpressao):
        impressao.gerar("resnfe", "<x/>")


def test_dacte_do_cte_emitido(assinador):
    soap, _ = sefaz_cte(lambda s, ch: soap_cte(ret_cte(ch)))
    r = TC.emitir(cte(), assinador, soap, TC.RepositorioMemoria(), em=HOJE_CTE)
    _pdf("cte", r.xml_autorizado)


def test_damdfe_do_mdfe_emitido(assinador):
    soap, _ = sefaz_mdfe(lambda s, ch, raiz: soap_mdfe(ret_mdfe(ch)))
    r = TM.emitir(mdfe(), assinador, soap, TM.RepositorioMemoria(), em=dt.date(2026, 11, 20))
    _pdf("mdfe", r.xml_autorizado)


def test_danfse_da_nfse_nacional(assinador):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as TNFE

    from .test_fiscal_nfse import ADN_ASSINADOR, HOJE, sucesso

    ADN_ASSINADOR[:] = [assinador]                                       # o "fisco" do dublê assina a NFS-e
    rest, _ = adn(sucesso)
    r = TN.emitir(dps(), assinador, rest, TNFE.RepositorioMemoria(), em=HOJE)
    _pdf("nfse_nacional", r.xml_nfse)


def test_tela_do_fiscal_oferece_o_pdf_de_cada_documento():
    import mooduo.web.app  # noqa: F401  (carrega o app antes das rotas)
    import mooduo.web.fiscal_web as web

    for tipo in ("nfe", "nfce", "cte", "mdfe", "nfse_nacional"):
        assert tipo in impressao.EMITIDOS_IMPRIMIVEIS
    assert web.impressao is impressao
