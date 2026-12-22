"""Regressões da DANFE RTC: estrutura aprovada e dados provenientes do XML.

XMLs sintéticos, sem comunicação com a SEFAZ.
"""
from xml.etree import ElementTree as ET

import pytest

from mooduo.addons.mooduo_dfe import impressao
from mooduo.addons.mooduo_dfe.danfe_rtc import DanfeMooduoRTC
from tests.test_qa_dfe_impressao import _nfe, _texto_pdf


RTC = (
    "<IBSCBS><CST>200</CST><cClassTrib>200001</cClassTrib><gIBSCBS><vBC>500.00</vBC>"
    "<gIBSUF><pIBSUF>0.1000</pIBSUF><gRed><pRedAliq>50.00</pRedAliq><pAliqEfet>0.0500</pAliqEfet></gRed><vIBSUF>0.25</vIBSUF></gIBSUF>"
    "<gIBSMun><pIBSMun>0.1000</pIBSMun><gRed><pAliqEfet>0.0250</pAliqEfet></gRed><vIBSMun>0.12</vIBSMun></gIBSMun>"
    "<gCBS><pCBS>0.9000</pCBS><gRed><pAliqEfet>0.4500</pAliqEfet></gRed><vCBS>2.25</vCBS></gCBS>"
    "</gIBSCBS></IBSCBS>"
)
TOTAL_RTC = (
    "<IBSCBSTot><vBCIBSCBS>500.00</vBCIBSCBS><gIBS><gIBSUF><vIBSUF>0.25</vIBSUF></gIBSUF>"
    "<gIBSMun><vIBSMun>0.12</vIBSMun></gIBSMun></gIBS><gCBS><vCBS>2.25</vCBS></gCBS></IBSCBSTot>"
)


def xml_rtc(*, orientacao="1", n_item=1, com_tributos=True):
    xml = (_nfe(tp_amb="2", n_item=n_item).replace("2026-09-14", "2026-12-22")
           .replace("<tpNF>1</tpNF>", f"<tpNF>1</tpNF><tpImp>{orientacao}</tpImp>")
           .replace("</enderEmit><IE>1234567</IE>", "</enderEmit><IE>1234567</IE><CRT>3</CRT>"))
    if com_tributos:
        xml = xml.replace("</imposto>", RTC + "</imposto>").replace("</ICMSTot>", "</ICMSTot>" + TOTAL_RTC + "<vNFTot>502.62</vNFTot>")
    return xml


def test_layout_rtc_retrato_aprovado_e_total():
    x = xml_rtc()
    rel = DanfeMooduoRTC(x)
    widths = rel._all_product_col_widths(rel.product_col_widths)
    assert len(widths) == 8 and sum(widths) == pytest.approx(rel.edw)
    assert widths[0] / rel.edw < .36
    assert widths[5] / rel.edw >= .13 and widths[6] / rel.edw >= .135
    assert rel._get_note_totals_lines()[-1] == [("VALOR TOTAL DA NOTA", "502,62")]
    assert "502,62" in rel._get_receipt_text()
    assert rel._get_ibs_cbs_is_lines()[1] == [
        ("VALOR DO IBS MONOFÁSICO", ""), ("VALOR DA CBS MONOFÁSICA", ""),
        ("IBS MONOFÁSICO POR RETENÇÃO", ""), ("CBS MONOFÁSICA POR RETENÇÃO", ""),
    ]
    bases, (esq, dir_), _ = rel._get_product_taxes(rel.det[0])
    assert ("IBS / CBS", "500,00") in bases
    assert ("IBS UF", "0,05%") in esq and ("IBS MUN", "0,025%") in esq and ("CBS", "0,45%") in dir_
    pdf = impressao.gerar("nfe", x)
    txt = _texto_pdf(pdf)
    for s in ("TOTAL DOS PRODUTOS", "TOTAL DO ICMS / IPI", "TOTAL DO IBS / CBS / IS",
              "VALOR TOTAL DA NOTA", "CÁLCULO DO ISSQN", "DADOS DOS PRODUTOS", "BASES DE CÁLCULO",
              "ALÍQUOTAS", "VALOR DOS TRIBUTOS", "502,62", "200001", "0,025%", "0,45%"):
        assert s in txt, s
    assert "preço comercial por item não informado" in txt


def test_issqn_quadro_vazio_sem_inventar_valor_e_moeda():
    x = xml_rtc(com_tributos=False)
    rel = DanfeMooduoRTC(x)
    assert all(not valor for _, valor in rel._get_ibs_cbs_is_lines()[0])
    assert "composição comercial" not in rel._get_additional_data_content()
    assert rel._get_note_totals_lines()[-1] == [("VALOR TOTAL DA NOTA", "500,00")]


def test_monofasia_arrem_e_advalorem_seletivo_com_duas_modalidades():
    # Tributação específica e monetária do PL_010i, sem criar alíquota por UF em Ad Rem.
    mono = (
        "<IBSCBS><CST>620</CST><cClassTrib>620001</cClassTrib><gIBSCBSMono>"
        "<gIBSMonoAdRem><gMonoPadrao><qBCMono>10.0000</qBCMono><adRemIBS>0.1234</adRemIBS><vIBSMono>1.23</vIBSMono></gMonoPadrao>"
        "<gMonoReten><qBCMonoReten>4.0000</qBCMonoReten><adRemIBSReten>0.5000</adRemIBSReten><vIBSMonoReten>2.00</vIBSMonoReten></gMonoReten>"
        "</gIBSMonoAdRem><gCBSMonoAdValorem><gMonoPadrao><vBCMono>500.00</vBCMono><pAliqMonoCBS>1.2000</pAliqMonoCBS><vCBSMono>6.00</vCBSMono></gMonoPadrao>"
        "</gCBSMonoAdValorem></gIBSCBSMono></IBSCBS>"
    )
    seletivo = "<IS><CSTIS>000</CSTIS><cClassTribIS>000001</cClassTribIS><vBCIS>50.00</vBCIS><pIS>2.0000</pIS><adRemIS>0.2500</adRemIS><uTrib>UN</uTrib><qTrib>8.0000</qTrib><vIS>3.00</vIS></IS>"
    x = xml_rtc(com_tributos=False).replace("</imposto>", seletivo + mono + "</imposto>")
    rel = DanfeMooduoRTC(x)
    bases, (esq, dir_), (vesq, vdir) = rel._get_product_taxes(rel.det[0])
    assert ("IBS Mono", "10,0000 UN") in bases
    assert ("IBS Mono", "0,1234/UN") in esq
    assert ("IBS Reten", "2,00") in vesq
    assert ("CBS Mono", "1,2000%") in dir_
    assert ("CBS Mono", "6,00") in vdir
    assert ("IS qtd.", "8,0000 UN") in bases
    assert ("IS", "2,0000%") in dir_ and ("IS esp.", "0,2500/UN") in dir_
    assert ("IS", "3,00") in vdir and ("IS esp.", "") in vdir
    assert not any(t.label == "IBS UF" for t in esq)
    assert impressao.gerar("nfe", x).startswith(b"%PDF")


def test_legacy_e_paisagem_mantidos_cancelamento_e_paginas():
    antigo = impressao.gerar("nfe", _nfe())
    assert "TOTAL DO IBS / CBS / IS" not in _texto_pdf(antigo)
    assert b"%PDF" == impressao.gerar("nfe", xml_rtc(orientacao="2"))[:4]
    x = xml_rtc(n_item=80)
    antes = ET.fromstring(x.encode())
    pdf = impressao.gerar("nfe", x, situacao="cancelada")
    assert "CANCELADA" in _texto_pdf(pdf)
    assert _texto_pdf(pdf).count("DADOS DOS PRODUTOS") > 1
    assert ET.tostring(ET.fromstring(x.encode())) == ET.tostring(antes)


def test_fatura_duplicatas_em_campos_identificados_e_pagamento_sem_cobr():
    x = xml_rtc(com_tributos=False)
    texto = _texto_pdf(impressao.gerar("nfe", x))
    assert "FATURA / DUPLICATAS" in texto and "FORMA DE PAGAMENTO" in texto and "Boleto" in texto
    com_duplicata = x.replace("</transp>", "</transp><cobr><fat><nFat>001</nFat><vOrig>500.00</vOrig><vLiq>500.00</vLiq></fat>"
                            "<dup><nDup>001</nDup><dVenc>2027-01-22</dVenc><vDup>500.00</vDup></dup></cobr>")
    texto = _texto_pdf(impressao.gerar("nfe", com_duplicata))
    assert "FATURA / DUPLICATA" in texto and "VENCIMENTO" in texto and "22/01/2027" in texto
    assert "FORMA DE PAGAMENTO" not in texto
