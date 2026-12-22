"""Documentos auxiliares de transporte: regressões reais de paginação.

Somente XMLs e protocolos artificiais, sem envio à SEFAZ.
"""
from datetime import datetime
from decimal import Decimal as D

from lxml import etree

import pytest

from mooduo.addons.mooduo_dfe.impressao import gerar
from mooduo.addons.mooduo_fiscal_br.emissor.cte import builder as C
from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import builder as M
from mooduo.addons.mooduo_fiscal_br.emissor.nfe.builder import calcular_ibscbs, digito_verificador
from tests.test_fiscal_cte import FUSO, cte, _prot as prot_cte
from tests.test_fiscal_mdfe import mdfe, prestador, _prot as prot_mdfe
from tests.test_qa_dfe_impressao import _texto_pdf


def _chaves(qtd):
    prefixo = "1126121234567800019555001"
    chaves = []
    for i in range(1, qtd + 1):
        corpo = prefixo + f"{i:09d}1{i:08d}"
        assert len(corpo) == 43
        chaves.append(corpo + str(digito_verificador(corpo)))
    return chaves


def _xml_cte(qtd=1, *, rtc=False, offline=False):
    ajustes = {}
    if rtc:
        ajustes = {
            "emissao": datetime(2026, 12, 22, 9, tzinfo=FUSO),
            "ibscbs": calcular_ibscbs(D("1000"), D("0.1"), D("0"), D("0.9"),
                                       cst="000", c_class_trib="000001"),
        }
    raiz, chave = C.montar(cte(chaves_nfe=_chaves(qtd), **ajustes))
    C.inf_cte_supl(raiz, "https://consulta.example/cte", chave, 2)
    if rtc:
        p = raiz.find(f".//{{{C.NS}}}vPrest")
        tax = raiz.find(f".//{{{C.NS}}}imp")
        etree.SubElement(p, f"{{{C.NS}}}vTPrestLiq").text = "925.55"
        etree.SubElement(tax, f"{{{C.NS}}}vTotDFe").text = "1003.75"
    if offline:
        raiz.find(f".//{{{C.NS}}}tpEmis").text = "2"
        return etree.tostring(raiz, encoding="unicode")
    proc = etree.Element(f"{{{C.NS}}}cteProc", nsmap={None: C.NS}, versao="4.00")
    proc.append(raiz)
    protocolo = prot_cte(chave)
    if rtc:
        protocolo = protocolo.replace("2026-11-20", "2026-12-22")
    proc.append(etree.fromstring(protocolo.encode()))
    return etree.tostring(proc, encoding="unicode")


def _xml_mdfe(qtd=1, *, remunerado=False):
    chaves = _chaves(qtd)
    doc = prestador() if remunerado else mdfe()
    if not remunerado:
        doc.descargas[0].docs = [M.DocTransportado(c) for c in chaves]
    raiz, chave = M.montar(doc)
    M.inf_mdfe_supl(raiz, "https://consulta.example/mdfe", chave, 2)
    proc = etree.Element(f"{{{M.NS}}}mdfeProc", nsmap={None: M.NS}, versao="3.00")
    proc.append(raiz)
    proc.append(etree.fromstring(prot_mdfe(chave).encode()))
    return etree.tostring(proc, encoding="unicode")


@pytest.mark.parametrize("tipo,xml", [("cte", _xml_cte), ("mdfe", _xml_mdfe)])
def test_trezentas_chaves_nao_truncadas(tipo, xml):
    documento = xml(300)
    texto = _texto_pdf(gerar(tipo, documento))
    assert all(chave in texto for chave in _chaves(300))
    assert "CONTINUAÇÃO" in texto
    assert texto.count("SEM VALOR FISCAL") > 2  # cada folha continua identificada
    assert documento == xml(300)


def test_dacte_campos_novos_apenas_quando_informados_e_cancelamento():
    texto = _texto_pdf(gerar("cte", _xml_cte(rtc=True)))
    assert "925,55" in texto and "1.003,75" in texto
    assert "Valor líquido da prestação" in texto
    assert "IBS: R$ 1,00" in texto and "CBS: R$ 9,00" in texto
    assert "Valor total do documento fiscal" in texto
    texto_antigo = _texto_pdf(gerar("cte", _xml_cte()))
    assert "925,55" not in texto_antigo and "1.003,75" not in texto_antigo
    cancelado = _texto_pdf(gerar("cte", _xml_cte(100), situacao="cancelada"))
    assert cancelado.count("CANCELADA") > 1


def test_damdfe_prestador_ciots_seguro_e_averbacao():
    texto = _texto_pdf(gerar("mdfe", _xml_mdfe(remunerado=True)))
    for trecho in ("123456789012", "SEGURADORA TESTE", "AP-123", "AV-1", "XYZ9K88",
                  "EMITIDO EM AMBIENTE DE HOMOLOGAÇÃO - SEM VALOR FISCAL"):
        assert trecho in texto

def test_dacte_offline_sem_protocolo_nao_simula_autorizacao():
    texto = _texto_pdf(gerar("cte", _xml_cte(offline=True)))
    assert "EMISSÃO EM CONTINGÊNCIA OFFLINE" in texto
    assert "AUTORIZAÇÃO PENDENTE" in texto
    assert "PROTOCOLO DE AUTORIZAÇÃO:" not in texto
