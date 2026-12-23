"""QA — impressão de DANFE / DANFE NFC-e / DACTE (mooduo/addons/mooduo_dfe/impressao.py).

Gera PDFs de verdade (brazilfiscalreport e fpdf) a partir de XMLs de teste, sem banco. As falhas da biblioteca
viram ErroImpressao com motivo legível. Casos em docs/qa/dfe.md.
"""

from __future__ import annotations

import sys

import pytest

from mooduo.addons.mooduo_dfe import impressao as P
from mooduo.addons.mooduo_dfe.impressao import ErroImpressao, gerar
from tests.test_entrada import CTE_XML


NS = "http://www.portalfiscal.inf.br/nfe"
CH = "35260912345678000195550010000012341000012345"
CH_NFCE = "35260912345678000195650010000000011000000011"


def _nfe(tp_amb="1", n_item=1):
    det = "".join(
        f'<det nItem="{i}"><prod><cProd>A{i}</cProd><cEAN>SEM GTIN</cEAN><xProd>Item {i}</xProd><NCM>23099090</NCM><CFOP>5102</CFOP>'
        f'<uCom>UN</uCom><qCom>10.0000</qCom><vUnCom>50.0000</vUnCom><vProd>500.00</vProd><uTrib>UN</uTrib><qTrib>10.0000</qTrib>'
        f'<vUnTrib>50.0000</vUnTrib></prod><imposto><ICMS><ICMS00><orig>0</orig><CST>00</CST><modBC>3</modBC><vBC>500.00</vBC>'
        f'<pICMS>12.00</pICMS><vICMS>60.00</vICMS></ICMS00></ICMS></imposto></det>' for i in range(1, n_item + 1))
    return (
        f'<nfeProc xmlns="{NS}" versao="4.00"><NFe><infNFe Id="NFe{CH}" versao="4.00"><ide><cUF>35</cUF><natOp>Venda</natOp><mod>55</mod>'
        f'<serie>1</serie><nNF>1234</nNF><dhEmi>2026-09-14T10:00:00-04:00</dhEmi><tpNF>1</tpNF><tpAmb>{tp_amb}</tpAmb></ide>'
        f'<emit><CNPJ>12345678000195</CNPJ><xNome>FORNECEDOR LTDA</xNome><enderEmit><xLgr>Rua A</xLgr><nro>10</nro><xBairro>Centro</xBairro>'
        f'<cMun>1100205</cMun><xMun>Porto Velho</xMun><UF>RO</UF><CEP>76800000</CEP></enderEmit><IE>1234567</IE></emit>'
        f'<dest><CNPJ>08777931000102</CNPJ><xNome>CLIENTE SA</xNome><enderDest><xLgr>Rua B</xLgr><nro>1</nro><xBairro>Centro</xBairro>'
        f'<xMun>Porto Velho</xMun><UF>RO</UF><CEP>76800000</CEP></enderDest></dest>{det}'
        f'<total><ICMSTot><vBC>500.00</vBC><vICMS>60.00</vICMS><vProd>500.00</vProd><vNF>500.00</vNF></ICMSTot></total>'
        f'<transp><modFrete>9</modFrete></transp><pag><detPag><tPag>15</tPag><vPag>500.00</vPag></detPag></pag></infNFe></NFe>'
        f'<protNFe versao="4.00"><infProt><tpAmb>{tp_amb}</tpAmb><chNFe>{CH}</chNFe><dhRecbto>2026-09-14T10:01:00-04:00</dhRecbto>'
        f'<nProt>135260000000001</nProt><cStat>100</cStat><xMotivo>Autorizado</xMotivo></infProt></protNFe></nfeProc>')


def _nfce(tp_amb="1", qr="https://www.sefaz.exemplo/qrcode?p=abc", itens=2, nome="PADARIA DO ZÉ ÇÃO"):
    det = "".join(f'<det nItem="{i}"><prod><cProd>P{i}</cProd><xProd>Pão {i}</xProd><qCom>2.0000</qCom><uCom>UN</uCom>'
                  f'<vUnCom>3.50</vUnCom><vProd>7.00</vProd></prod></det>' for i in range(1, itens + 1))
    suplemento = f"<infNFeSupl><qrCode>{qr}</qrCode></infNFeSupl>" if qr is not None else ""
    return (f'<nfeProc xmlns="{NS}"><NFe><infNFe Id="NFe{CH_NFCE}"><ide><serie>1</serie><nNF>11</nNF><tpAmb>{tp_amb}</tpAmb></ide>'
            f'<emit><CNPJ>12345678000195</CNPJ><IE>1234567</IE><xNome>{nome}</xNome><xFant>Padaria</xFant>'
            f'<enderEmit><xLgr>Rua A</xLgr><nro>10</nro><xBairro>Centro</xBairro><xMun>Porto Velho</xMun><UF>RO</UF><CEP>76800000</CEP></enderEmit></emit>'
            f'{det}<total><ICMSTot><vNF>{7 * itens}.00</vNF></ICMSTot></total></infNFe>{suplemento}</NFe>'
            f'<protNFe><infProt><nProt>135260000000009</nProt><chNFe>{CH_NFCE}</chNFe></infProt></protNFe></nfeProc>')


# ------------------------------------------------------------------ helpers puros
@pytest.mark.parametrize("tipo,esperado", [
    ("nfe", f"DANFE-{CH}.pdf"), ("nfce", f"DANFE-NFCe-{CH}.pdf"), ("cte", f"DACTE-{CH}.pdf"),
    ("resumo_nfe", f"documento-{CH}.pdf"), ("", f"documento-{CH}.pdf"),
])
def test_deve_nomear_o_arquivo_pelo_tipo_e_pela_chave(tipo, esperado):
    assert P.nome_arquivo(tipo, CH) == esperado


@pytest.mark.parametrize("entrada,esperado", [
    ("12345678901234567890", "1234 5678 9012 3456 7890"), ("1234 5678 90", "1234 5678 90"), ("", ""),
    ("ab-12.34", "ab12 34"), ("123", "123"),
])
def test_deve_formatar_chave_em_blocos_de_quatro(entrada, esperado):
    assert P._chave_formatada(entrada) == esperado


@pytest.mark.parametrize("entrada,esperado", [("Pão", "Pão"), ("日本", "??"), (None, ""), ("", ""), ("😀x", "?x")])
def test_deve_trocar_o_que_o_latin1_nao_tem_por_interrogacao(entrada, esperado):
    assert P._latin(entrada) == esperado


def test_deve_ler_texto_do_xml_por_nome_local_ignorando_namespace():
    from lxml import etree

    raiz = etree.fromstring(f'<a xmlns="{NS}"><b><c> valor </c></b></a>')
    assert P._t(raiz, "c") == "valor" and P._t(raiz, "nao-existe") == ""


# ------------------------------------------------------------------ gerar: tipos
@pytest.mark.parametrize("tipo", ["resumo_nfe", "evento", "", "xyz", "NFE"])
def test_deve_recusar_tipo_sem_layout_de_impressao(tipo):
    with pytest.raises(ErroImpressao, match="só a NF-e, a NFC-e, o CT-e, o MDF-e e a NFS-e completos"):
        gerar(tipo, _nfe())


def test_deve_gerar_pdf_do_danfe_a_partir_de_texto_e_de_bytes():
    por_texto = gerar("nfe", _nfe())
    por_bytes = gerar("nfe", _nfe().encode("utf-8"))
    por_bom = gerar("nfe", b"\xef\xbb\xbf" + _nfe().encode("utf-8"))
    for pdf in (por_texto, por_bytes, por_bom):
        assert isinstance(pdf, bytes) and pdf.startswith(b"%PDF-") and len(pdf) > 1500


def test_deve_gerar_danfe_com_varios_itens_e_homologacao():
    assert gerar("nfe", _nfe(tp_amb="2", n_item=30)).startswith(b"%PDF-")


@pytest.mark.parametrize("xml", ["<x/>", "", "texto", "<nfeProc xmlns='http://www.portalfiscal.inf.br/nfe'/>"])
def test_deve_explicar_quando_a_biblioteca_nao_consegue_montar_o_danfe(xml):
    with pytest.raises(ErroImpressao, match="não consegui montar o DANFE"):
        gerar("nfe", xml)


def test_deve_explicar_quando_a_biblioteca_nao_consegue_montar_o_dacte():
    with pytest.raises(ErroImpressao, match="não consegui montar o DACTE"):
        gerar("cte", "<x/>")


def test_deve_tratar_cte_incompleto_como_erro_de_impressao_e_nao_como_excecao_crua():
    # o CT-e dos testes de entrada é um resumo de campos: a biblioteca pode montar ou recusar, mas nunca estourar outra coisa
    try:
        pdf = gerar("cte", CTE_XML.replace("__CHAVE__", CH))
    except ErroImpressao as e:
        assert "DACTE" in str(e)
    else:
        assert pdf.startswith(b"%PDF-")


def test_deve_avisar_quando_falta_a_biblioteca_de_impressao(monkeypatch):
    monkeypatch.setitem(sys.modules, "brazilfiscalreport.danfe", None)           # import falha com ImportError
    with pytest.raises(ErroImpressao, match="falta a biblioteca de impressão"):
        gerar("nfe", _nfe())
    monkeypatch.setitem(sys.modules, "brazilfiscalreport.dacte", None)
    with pytest.raises(ErroImpressao, match="falta a biblioteca de impressão"):
        gerar("cte", "<x/>")


def test_deve_recusar_pdf_vazio_devolvido_pela_biblioteca(monkeypatch):
    class Vazio:
        def __init__(self, xml, config=None):
            pass

        def output(self):
            return b""

    import brazilfiscalreport.danfe as mod
    monkeypatch.setattr(mod, "Danfe", Vazio)
    with pytest.raises(ErroImpressao, match="PDF vazio"):
        gerar("nfe", _nfe())


def test_deve_recusar_pdf_vazio_da_nfce(monkeypatch):
    monkeypatch.setattr(P, "_gerar_nfce", lambda xml, *a, **k: b"")
    with pytest.raises(ErroImpressao, match="PDF vazio"):
        gerar("nfce", _nfce())


# ------------------------------------------------------------------ NFC-e (cupom 80 mm)
def test_deve_gerar_cupom_da_nfce_com_qr_code_e_itens():
    pdf = gerar("nfce", _nfce())
    assert pdf.startswith(b"%PDF-") and len(pdf) > 1000


def test_deve_gerar_cupom_da_nfce_a_partir_de_bytes_com_bom():
    assert gerar("nfce", b"\xef\xbb\xbf" + _nfce().encode("utf-8")).startswith(b"%PDF-")


def test_deve_marcar_nfce_de_homologacao_no_cupom():
    prod, homolog = gerar("nfce", _nfce(tp_amb="1")), gerar("nfce", _nfce(tp_amb="2"))
    assert homolog != prod and homolog.startswith(b"%PDF-")


def test_deve_gerar_cupom_sem_qr_code_e_sem_itens():
    assert gerar("nfce", _nfce(qr=None, itens=0)).startswith(b"%PDF-")


def test_deve_gerar_cupom_com_muitos_itens_em_varias_paginas_ou_linhas_longas():
    pdf = gerar("nfce", _nfce(itens=120, nome="X" * 300))
    assert pdf.startswith(b"%PDF-")


def test_deve_gerar_cupom_mesmo_quando_o_qr_code_falha(monkeypatch):
    import qrcode

    def quebra(*a, **k):
        raise RuntimeError("sem biblioteca de imagem")
    monkeypatch.setattr(qrcode, "make", quebra)
    assert gerar("nfce", _nfce()).startswith(b"%PDF-")                           # só um aviso no log: o cupom sai sem o QR


def test_deve_usar_a_chave_do_id_quando_o_protocolo_nao_traz_chnfe():
    xml = _nfce().replace(f"<chNFe>{CH_NFCE}</chNFe>", "")
    assert gerar("nfce", xml).startswith(b"%PDF-")


@pytest.mark.parametrize("xml", ["", "nao e xml", "<a><b></a>"])
def test_deve_explicar_quando_o_xml_da_nfce_e_invalido(xml):
    with pytest.raises(ErroImpressao, match="não consegui montar o DANFE NFC-e"):
        gerar("nfce", xml)


# ------------------------------------------------------------------ rodapé (data, site e versão)
def _texto_pdf(pdf: bytes) -> str:
    import re
    import zlib

    # Os PDFs sintéticos do FPDF têm /Length direto no dicionário de cada
    # stream. Não procure endstream dentro de bytes comprimidos: em particular,
    # o último byte do checksum zlib pode ser 0x0d. O antigo \r?\n descartava
    # esse CR legítimo e escondia uma página inteira conforme o horário do rodapé.
    textos = []
    cabecalho = re.compile(
        rb"(?m)^\d+ \d+ obj\r?\n<<(?P<dic>(?:(?!\bendobj\b).)*?)>>\r?\nstream\r?\n", re.S)
    pos = 0
    while m := cabecalho.search(pdf, pos):
        tamanho = re.search(rb"/Length\s+(\d+)\b(?!\s+\d+\s+R\b)", m["dic"])
        if not tamanho:
            pos = m.end()
            continue
        fim = m.end() + int(tamanho[1])
        pos = fim
        if not pdf.startswith((b"\nendstream", b"\r\nendstream"), fim):
            continue
        if b"/FlateDecode" not in m["dic"]:
            continue
        try:
            textos.append(zlib.decompress(pdf[m.end():fim]).decode("latin-1", "replace"))
        except zlib.error:
            continue
    return "\n".join(textos)


def test_leitura_pdf_preserva_byte_cr_do_checksum_zlib():
    import zlib

    # A soma Adler-32 termina em CR (13) sem depender de relógio, biblioteca
    # de PDF, fontes ou dados de cliente. A regex anterior descartava esse byte.
    original = b"BT (DANFE SIMPLIFICADO) Tj ET " + b"!" * 220
    fluxo = zlib.compress(original)
    assert fluxo[-1:] == b"\r"
    for quebra in (b"\n", b"\r\n"):
        pdf = (b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode /Length " +
               str(len(fluxo)).encode() + b" >>\nstream" + quebra +
               fluxo + quebra + b"endstream\nendobj\n")
        assert _texto_pdf(pdf) == original.decode("latin-1")


@pytest.mark.parametrize("minuto", [59, 109, 118])
def test_danfe_simplificado_nao_depende_do_horario_do_rodape(monkeypatch, minuto):
    import datetime as dt

    from mooduo import clock

    instante = dt.datetime(2026, 12, 22, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=minuto)
    monkeypatch.setattr(clock, "now", lambda: instante)
    texto = _texto_pdf(P.gerar_formato(_nfe(tp_amb="2"), "simplificado"))
    assert "DANFE SIMPLIFICADO" in texto and "mooduo.com.br" in texto


def test_deve_montar_rodape_com_data_site_e_versao(monkeypatch):
    import datetime as dt

    from mooduo import __version__
    from mooduo import clock

    monkeypatch.setattr(clock, "now", lambda: dt.datetime(2026, 12, 22, 10, 15, tzinfo=dt.timezone.utc))
    # sem empresa: fuso padrão America/Manaus (UTC-4)
    assert P.rodape() == f"Impresso em 22/12/2026 às 06:15 | mooduo.com.br | Mooduo v{__version__}"


def test_deve_imprimir_rodape_no_danfe_e_no_cupom_da_nfce():
    from mooduo import __version__

    for tipo, xml in (("nfe", _nfe()), ("nfce", _nfce())):
        texto = _texto_pdf(gerar(tipo, xml))
        assert "mooduo.com.br" in texto and f"Mooduo v{__version__}" in texto and "Impresso em" in texto


def _nfce_ibscbs():
    det = ('<det nItem="1"><prod><cProd>P1</cProd><xProd>Produto</xProd><qCom>1.0000</qCom><uCom>UN</uCom>'
           '<vUnCom>200.00</vUnCom><vProd>200.00</vProd></prod><imposto><IBSCBS><CST>000</CST>'
           '<cClassTrib>000001</cClassTrib><gIBSCBS><vBC>200.00</vBC>'
           '<gIBSUF><pIBSUF>0.1000</pIBSUF><vIBSUF>0.20</vIBSUF></gIBSUF>'
           '<gIBSMun><pIBSMun>0.0000</pIBSMun><vIBSMun>0.00</vIBSMun></gIBSMun><vIBS>0.20</vIBS>'
           '<gCBS><pCBS>0.9000</pCBS><vCBS>1.80</vCBS></gCBS></gIBSCBS></IBSCBS></imposto></det>')
    return (f'<nfeProc xmlns="{NS}"><NFe><infNFe Id="NFe{CH_NFCE}"><ide><serie>1</serie><nNF>11</nNF><tpAmb>2</tpAmb></ide>'
            '<emit><CNPJ>12345678000195</CNPJ><IE>1234567</IE><xNome>LOJA TESTE</xNome>'
            '<enderEmit><xLgr>Rua A</xLgr><nro>10</nro><xBairro>Centro</xBairro><xMun>Porto Velho</xMun><UF>RO</UF>'
            f'<CEP>76800000</CEP></enderEmit><CRT>3</CRT></emit>{det}'
            '<total><ICMSTot><vNF>200.00</vNF></ICMSTot><IBSCBSTot><vBCIBSCBS>200.00</vBCIBSCBS>'
            '<gIBS><gIBSUF><vIBSUF>0.20</vIBSUF></gIBSUF><gIBSMun><vIBSMun>0.00</vIBSMun></gIBSMun>'
            '<vIBS>0.20</vIBS></gIBS><gCBS><vCBS>1.80</vCBS></gCBS></IBSCBSTot></total>'
            '<pag><detPag><tPag>17</tPag><vPag>200.00</vPag></detPag></pag></infNFe>'
            '<infNFeSupl><qrCode>https://www.sefaz.exemplo/qrcode?p=abc</qrCode></infNFeSupl></NFe>'
            f'<protNFe><infProt><nProt>135260000000009</nProt><chNFe>{CH_NFCE}</chNFe></infProt></protNFe></nfeProc>')


def test_deve_imprimir_ibscbs_no_cupom_da_nfce_manual_61():
    texto = _texto_pdf(gerar("nfce", _nfce_ibscbs()))
    assert "IBS/CBS [000001] base 200,00" in texto
    assert "IBS UF 0,10% 0,20" in texto and "CBS 0,90% 1,80" in texto
    # valores em coluna à direita: rótulo e valor são células separadas no PDF
    assert "VALOR A PAGAR R$" in texto and "Pix" in texto and texto.count("200,00") >= 3
    assert "TRIBUTOS MERAMENTE INFORMATIVOS" in texto
    assert "IBS UF R$" in texto and "CBS R$" in texto
    assert "IBS Municipio" not in texto                       # linha sem valor é omitida (Manual v6.1)
    assert texto.index("VALOR A PAGAR") < texto.index("TRIBUTOS MERAMENTE INFORMATIVOS")


def test_cupom_sem_ibscbs_nao_ganha_bloco_informativo():
    assert "TRIBUTOS MERAMENTE INFORMATIVOS" not in _texto_pdf(gerar("nfce", _nfce()))


# ------------------------------------------------------------------ formatos do DANFE
@pytest.mark.parametrize("formato,titulo", [
    ("simplificado", "DANFE SIMPLIFICADO"),
    ("varejo", "DANFE SIMPLIFICADO - TIPO 2"),
    ("informe", "INFORME DE NOTA FISCAL"),
])
def test_deve_gerar_formatos_compactos_do_danfe(formato, titulo):
    xml = _nfe_tipo2() if formato == "varejo" else _nfe(tp_amb="2")
    texto = _texto_pdf(P.gerar_formato(xml, formato))
    assert titulo in texto
    assert "CLIENTE SA" in texto and ("VALOR TOTAL R$" if formato == "varejo" else "VALOR TOTAL DA NOTA R$") in texto
    assert "3526 0912 3456 7800 0195" in texto          # chave de acesso
    assert "135260000000001" in texto                   # protocolo
    assert "mooduo.com.br" in texto                     # rodapé


def test_deve_gerar_danfe_etiqueta():
    pdf = P.gerar_formato(_nfe(tp_amb="2"), "etiqueta")
    assert pdf.startswith(b"%PDF-")
    texto = _texto_pdf(pdf)
    assert "ETIQUETA" in texto and "FORNECEDOR LTDA" in texto


def test_deve_recusar_formato_desconhecido():
    with pytest.raises(ErroImpressao, match="formato desconhecido"):
        P.gerar_formato(_nfe(), "retrato")


def _nfe_tipo2():
    return (_nfe(tp_amb="2")
            .replace("<mod>55</mod>", "<mod>55</mod><tpImp>6</tpImp><indFinal>1</indFinal><indPres>1</indPres>")
            .replace("</NFe>", "<infNFeSupl><qrCode>https://consulta.example/qrcode?p=teste</qrCode>"
                     "<urlChave>https://consulta.example</urlChave></infNFeSupl></NFe>"))


def test_total_comercial_nt_2026_010_v110_na_nfe_e_canhoto():
    xml = _nfe().replace("2026-09-14", "2026-12-21").replace("</ICMSTot>", "</ICMSTot><vNFTot>505.00</vNFTot>")
    antes = xml
    texto = _texto_pdf(gerar("nfe", xml))
    assert texto.count("505,00") >= 2
    assert "500,00" in texto  # valores fiscais dos itens não foram inventados
    assert xml == antes


def test_cupom_exibe_totais_desconto_identificacao_consulta_e_hora():
    xml = (_nfce().replace("<tpAmb>1</tpAmb>", "<tpAmb>1</tpAmb><dhEmi>2026-12-21T12:34:56-04:00</dhEmi>")
           .replace("</emit>", "</emit><dest><CPF>12345678901</CPF><xNome>CLIENTE TESTE</xNome></dest>")
           .replace("<vNF>14.00</vNF>", "<vProd>14.00</vProd><vDesc>2.00</vDesc><vNF>12.00</vNF><vTotTrib>3.50</vTotTrib>")
           .replace("</qrCode>", "</qrCode><urlChave>https://consulta.example</urlChave>")
           .replace("<nProt>135260000000009</nProt>", "<nProt>135260000000009</nProt><dhRecbto>2026-12-21T12:35:01-04:00</dhRecbto>"))
    texto = _texto_pdf(gerar("nfce", xml))
    for trecho in ("14,00", "Desconto R$", "2,00", "12,00", "12345678901", "CLIENTE TESTE", "consulta.example",
                   "12:34:56", "12:35:01", "Tributos aproximados"):
        assert trecho in texto, trecho
    assert "CANCELADA" in _texto_pdf(gerar("nfce", xml, situacao="cancelada"))


def test_tipo2_requer_operacao_e_qr_do_xml(monkeypatch):
    with pytest.raises(ErroImpressao, match="tpImp=6"):
        P.gerar_formato(_nfe(), "varejo")
    xml = _nfe_tipo2()
    with pytest.raises(ErroImpressao, match="QR Code"):
        P.gerar_formato(xml.replace("<qrCode>https://consulta.example/qrcode?p=teste</qrCode>", ""), "varejo")
    def sem_barras(*args, **kwargs):
        pytest.fail("Tipo 2 não pode chamar o código de barras linear.")
    monkeypatch.setattr(P, "_codigo_barras_png", sem_barras)
    import qrcode
    orig = qrcode.make
    chamadas = []
    def qr(dados):
        chamadas.append(dados)
        return orig(dados)
    monkeypatch.setattr(qrcode, "make", qr)
    texto = _texto_pdf(gerar("nfe", xml))
    assert "TIPO 2" in texto and "consulta.example" in texto
    assert chamadas == ["https://consulta.example/qrcode?p=teste"]


def test_pdf_contingencia_tem_duas_vias_e_nao_imprime_protocolo():
    xml = _nfce().replace("<tpAmb>1</tpAmb>", "<tpAmb>1</tpAmb><tpEmis>9</tpEmis>")
    import re

    pdf = gerar("nfce", xml, situacao="contingencia")
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 2
    texto = _texto_pdf(pdf)
    assert texto.count("EMITIDA EM CONTINGÊNCIA") == 4
    assert "Via Consumidor" in texto and "Via do Estabelecimento" in texto
    assert "135260000000009" not in texto


def test_recebido_somente_leitura_gera_pdf_sem_gravar(monkeypatch):
    from types import SimpleNamespace as NS
    from mooduo.addons.mooduo_dfe import servico as S

    def nao_grava(*args, **kw):
        pytest.fail("consulta não pode tentar gravar sem permissão")
    doc = NS(tipo="nfe", chave=CH, nsu="1", situacao="Autorizada", xml=_nfe(), pdf=None, write=nao_grava)
    class Env(dict):
        acesso = NS(pode=lambda *a: False)

    env = Env({"dfe.documento": NS(browse=lambda *a: doc)})
    monkeypatch.setattr(P, "gerar", lambda *a, **kw: b"%PDF-Teste")
    pdf, nome = S.pdf_do_documento(env, "teste")
    assert pdf == b"%PDF-Teste" and nome == f"DANFE-{CH}.pdf"


def test_cupom_termico_usa_xml_e_nao_venda_mutavel():
    from types import SimpleNamespace as NS
    from mooduo.addons.mooduo_pos_base import impressao as IMP

    xml = (_nfce().replace("<tpAmb>1</tpAmb>", "<mod>65</mod><tpAmb>1</tpAmb>")
           .replace("<vNF>14.00</vNF>", "<vProd>14.00</vProd><vDesc>2.00</vDesc><vNF>12.00</vNF>")
           .replace("</total>", "</total><pag><detPag><tPag>17</tPag><vPag>12.00</vPag></detPag></pag>")
           .replace("</emit>", "</emit><dest><CPF>12345678901</CPF></dest>"))
    doc = NS(situacao="autorizada", protocolo="135260000000009", ambiente=1)
    for colunas in (32, 48, 80):
        texto = IMP._via_nfce(None, None, doc, xml, colunas, False)
        assert "14,00" in texto and "12,00" in texto and "Desconto R$" in texto
        assert "Pix" in texto and "12345678901" in texto
        assert "7,00" in texto and all(len(l) <= colunas for l in texto.splitlines())
