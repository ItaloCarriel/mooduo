"""Emissor fiscal, fase 1 (núcleo): assinatura XMLDSIG, matriz de versões, validação XSD, roteamento e transporte.

Os XSD usados aqui são FIXTURES de teste escritas só para exercitar o mecanismo (escolha por assinatura,
erro de schema, artefato ausente). Os schemas oficiais não são reescritos: ficam em emissor/xsd/.
"""

from __future__ import annotations

import datetime as dt

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, matriz, roteamento, transporte, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import (
    ErroArtefatoAusente, ErroAssinatura, ErroConfiguracao, ErroSchema, ErroTransporte)

NS = "http://www.portalfiscal.inf.br/nfe"
CHAVE = "1" * 44


@pytest.fixture(scope="module")
def par():
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA TESTE:12345678000195")])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=30)).sign(chave, hashes.SHA256()))
    return chave, cert


def nfe_xml() -> etree._Element:
    return etree.fromstring(
        f'<NFe xmlns="{NS}"><infNFe Id="NFe{CHAVE}" versao="4.00"><ide><nNF>1</nNF></ide></infNFe></NFe>'.encode())


# --------------------------------------------------------------------------- assinatura
@pytest.mark.parametrize("algoritmo", ["sha1", "sha256"])
def test_assina_e_verifica(par, algoritmo):
    raiz = nfe_xml()
    ass = assinatura.AssinadorA1(*par)
    sig = assinatura.assinar(raiz, id_referencia=f"NFe{CHAVE}", assinador=ass, algoritmo=algoritmo)
    assert sig.getparent() is raiz                     # Signature irmã de infNFe, filha de NFe
    assert assinatura.verificar(raiz) == []
    # reserializa e relê, como acontece depois de gravar o XML
    assert assinatura.verificar(etree.fromstring(etree.tostring(raiz))) == []


def test_detecta_adulteracao(par):
    raiz = nfe_xml()
    assinatura.assinar(raiz, id_referencia=f"NFe{CHAVE}", assinador=assinatura.AssinadorA1(*par), algoritmo="sha1")
    raiz.find(f".//{{{NS}}}nNF").text = "2"
    probs = assinatura.verificar(raiz)
    assert any("DigestValue" in p for p in probs)


def test_assinatura_adulterada_e_chave_errada(par):
    raiz = nfe_xml()
    assinatura.assinar(raiz, id_referencia=f"NFe{CHAVE}", assinador=assinatura.AssinadorA1(*par), algoritmo="sha256")
    outra = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "outro")])
    agora = dt.datetime.now(dt.timezone.utc)
    cert2 = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(outra.public_key())
             .serial_number(1).not_valid_before(agora).not_valid_after(agora + dt.timedelta(days=1))
             .sign(outra, hashes.SHA256()))
    assert any("SignatureValue" in p for p in assinatura.verificar(raiz, certificado=cert2))


def test_nao_assina_duas_vezes_nem_sem_id(par):
    raiz = nfe_xml()
    ass = assinatura.AssinadorA1(*par)
    assinatura.assinar(raiz, id_referencia=f"NFe{CHAVE}", assinador=ass, algoritmo="sha1")
    with pytest.raises(ErroAssinatura, match="já está assinado"):
        assinatura.assinar(raiz, id_referencia=f"NFe{CHAVE}", assinador=ass, algoritmo="sha1")
    with pytest.raises(ErroAssinatura, match="exatamente uma vez"):
        assinatura.assinar(nfe_xml(), id_referencia="NFeinexistente", assinador=ass, algoritmo="sha1")
    with pytest.raises(ErroAssinatura, match="desconhecido"):
        assinatura.assinar(nfe_xml(), id_referencia=f"NFe{CHAVE}", assinador=ass, algoritmo="md5")


def test_compativel_com_a_assinatura_da_manifestacao(par):
    """A manifestação do mooduo_dfe já é aceita pela SEFAZ; nosso verificador tem de aprová-la
    (garante que a canonicalização daqui é a mesma)."""
    from mooduo.addons.mooduo_dfe.sefaz import manifestacao

    evento = manifestacao.montar_evento(2, "12345678000195", CHAVE)
    manifestacao.assinar(evento, par[0], par[1])
    assert assinatura.verificar(evento) == []


# --------------------------------------------------------------------------- matriz de versões
def test_matriz_escolhe_pacote_pela_vigencia():
    assert matriz.pacote_vigente("nfe", dt.date(2026, 8, 2)).id == "PL_009g"
    assert matriz.pacote_vigente("nfe", dt.date(2026, 8, 3)).id == "PL_010h"
    assert "2025.002" in matriz.pacote_vigente("nfe", dt.date(2026, 8, 3)).nt
    # virada do PL_010i (NT 2025.002 v1.60 etapa 1): por data, nos dois documentos
    for doc in ("nfe", "nfce"):
        assert matriz.pacote_vigente(doc, dt.date(2026, 12, 13)).id == "PL_010h"
        assert matriz.pacote_vigente(doc, dt.date(2026, 12, 14)).id == "PL_010i"
    # homologar o leiaute novo antes da vigência
    assert matriz.pacote_vigente("nfe", dt.date(2026, 1, 1), forcar="PL_010h").id == "PL_010h"
    with pytest.raises(ErroConfiguracao):
        matriz.pacote_vigente("nfe", forcar="PL_999")
    with pytest.raises(ErroConfiguracao):
        matriz.pacote_vigente("xyz")


def test_matriz_cobre_os_cinco_documentos():
    assert set(matriz.documentos()) >= {"nfe", "nfce", "cte", "mdfe", "nfse_nacional"}
    for doc in matriz.documentos():
        p = matriz.pacote_vigente(doc)
        assert p.algoritmo_assinatura in ("sha1", "sha256") and p.elemento_assinado


# --------------------------------------------------------------------------- validação XSD
XSD_SEM = f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="{NS}" xmlns="{NS}"
  elementFormDefault="qualified"><xs:element name="NFe"><xs:complexType><xs:sequence>
  <xs:element name="infNFe" type="xs:anyType"/></xs:sequence></xs:complexType></xs:element></xs:schema>"""
XSD_COM = XSD_SEM.replace('<xs:element name="infNFe" type="xs:anyType"/>',
                          '<xs:element name="infNFe" type="xs:anyType"/><xs:any namespace="##other"/>')


@pytest.fixture
def pasta_xsd(tmp_path, monkeypatch):
    monkeypatch.setattr(matriz, "PASTA_XSD", tmp_path)
    xsd._schema.cache_clear()
    return tmp_path


def test_xsd_ausente_explica_onde_colocar(pasta_xsd):
    with pytest.raises(ErroArtefatoAusente) as e:
        xsd.validar(nfe_xml(), "nfe", "nfe", em=dt.date(2026, 1, 1))
    assert "PL_009g" in str(e.value) and str(pasta_xsd) in str(e.value)
    assert "nfe/PL_009g/nfe_v4.00.xsd" in xsd.faltando("nfe")


def test_xsd_valida_e_aponta_erro(pasta_xsd, par):
    pasta = pasta_xsd / "nfe" / "PL_009g"
    pasta.mkdir(parents=True)
    (pasta / "nfe_v4.00.xsd").write_text(XSD_SEM)
    xsd.validar(nfe_xml(), "nfe", "nfe", em=dt.date(2026, 1, 1))
    ruim = etree.fromstring(f'<NFe xmlns="{NS}"><outra/></NFe>'.encode())
    with pytest.raises(ErroSchema) as e:
        xsd.validar(ruim, "nfe", "nfe", em=dt.date(2026, 1, 1))
    assert e.value.erros and e.value.erros[0][0] >= 1


def test_xsd_escolhido_pela_presenca_de_assinatura(pasta_xsd, par):
    """Papel com dois XSD ({assinado, sem_assinatura}): o validador escolhe pela presença de <ds:Signature>."""
    import dataclasses

    p = dataclasses.replace(matriz.pacote_vigente("cte"), xsd={"cte": {"sem_assinatura": "a.xsd", "assinado": "b.xsd"}})
    assert xsd.tem_assinatura(nfe_xml()) is False
    assinado = nfe_xml()
    assinatura.assinar(assinado, id_referencia=f"NFe{CHAVE}", assinador=assinatura.AssinadorA1(*par), algoritmo="sha1")
    assert xsd.tem_assinatura(assinado) is True
    p.pasta.mkdir(parents=True)
    (p.pasta / "a.xsd").write_text(XSD_SEM)
    (p.pasta / "b.xsd").write_text(XSD_SEM)
    assert xsd.arquivo_xsd(p, "cte", assinado=False).name == "a.xsd"
    assert xsd.arquivo_xsd(p, "cte", assinado=True).name == "b.xsd"
    (p.pasta / "b.xsd").unlink()
    with pytest.raises(ErroArtefatoAusente, match="b.xsd"):
        xsd.arquivo_xsd(p, "cte", assinado=True)


# --------------------------------------------------------------------------- contrato com os XSD OFICIAIS instalados
@pytest.fixture
def xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando():
        pytest.skip("pacotes XSD oficiais não instalados (scripts/fiscal_baixar_artefatos.py --instalar-todos)")


def test_todos_os_xsd_da_matriz_existem_e_compilam(xsd_oficial):
    from lxml import etree as et

    for doc in matriz.documentos():
        for p in matriz.pacotes(doc):
            for papel in p.xsd:
                for assinado in (False, True):
                    et.XMLSchema(et.parse(str(xsd.arquivo_xsd(p, papel, assinado=assinado))))


def test_todos_os_xsd_instalados_compilam(xsd_oficial):
    """Todo .xsd das pastas oficiais compila (pega mistura de pacotes de eventos, includes quebrados)."""
    from lxml import etree as et

    n = 0
    for pasta in {p.pasta for d in matriz.documentos() for p in matriz.pacotes(d)}:
        for f in pasta.rglob("*.xsd"):
            et.XMLSchema(et.parse(str(f)))
            n += 1
    assert n > 150


def test_valida_mensagem_real_contra_o_xsd_oficial(xsd_oficial):
    ok = f'<consStatServ xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><cUF>11</cUF><xServ>STATUS</xServ></consStatServ>'
    xsd.validar(ok, "nfe", "status_servico", em=dt.date(2026, 11, 19))
    xsd.validar(ok, "nfce", "status_servico", em=dt.date(2026, 11, 19))     # NFC-e usa a pasta da NF-e
    ruim = ok.replace("<tpAmb>2</tpAmb>", "<tpAmb>9</tpAmb>")
    with pytest.raises(ErroSchema) as e:
        xsd.validar(ruim, "nfe", "status_servico", em=dt.date(2026, 11, 19))
    assert "tpAmb" in e.value.erros[0][1]


def test_xsd_de_eventos_por_tipo(xsd_oficial):
    p = matriz.pacote_vigente("nfe", dt.date(2026, 11, 19))
    assert p.id == "PL_010h"
    assert xsd.arquivo_evento(p, "110111").parent.name == "evento_cancelamento"
    assert xsd.arquivo_evento(p, "110110").parent.name == "evento_cce"
    assert xsd.arquivo_evento(p, "112110").parent.name == "evento_rtc"          # evento da Reforma Tributária
    with pytest.raises(ErroArtefatoAusente):
        xsd.arquivo_evento(p, "999999")


# --------------------------------------------------------------------------- roteamento
def test_roteamento_homologacao_e_bloqueio_em_producao():
    d = roteamento.destino("nfe", "RO", "autorizacao", 2)
    assert d.autorizador == "SVRS" and "homologacao" in d.url and d.verificado is True       # lido na relação oficial (24/11/2026)
    assert roteamento.destino("nfe", "RO", "autorizacao", 1).url == "https://nfe.svrs.rs.gov.br/ws/NfeAutorizacao/NFeAutorizacao4.asmx"
    with pytest.raises(ErroConfiguracao, match="não conferida"):
        roteamento.destino("nfce", "RO", "autorizacao", 1)      # produção só com vínculo UF -> autorizador conferido


def test_roteamento_qrcode_nfce_em_homologacao():
    roteamento._tabela.cache_clear()
    u = roteamento.urls_qrcode("nfce", "RO", 2)
    assert u.autorizador == "SVRS" and u.qr.endswith("/consultanfce/consulta.jsp") and u.consulta == "www.sefin.ro.gov.br/nfce/consulta"
    with pytest.raises(ErroConfiguracao, match="não conferida"):
        roteamento.urls_qrcode("nfce", "RO", 1)


def test_roteamento_nunca_chuta():
    with pytest.raises(ErroConfiguracao, match="nenhum autorizador"):
        roteamento.destino("nfe", "XX", "autorizacao", 2)
    with pytest.raises(ErroConfiguracao, match="serviço"):
        roteamento.destino("nfe", "RO", "naoexiste", 2)
    with pytest.raises(ErroConfiguracao, match="ambiente"):
        roteamento.destino("nfe", "RO", "autorizacao", 3)
    assert roteamento.contingencias("nfe") == ["SVC-AN", "SVC-RS"]


# --------------------------------------------------------------------------- transporte
def soap_ok(texto="<retConsSitNFe xmlns='http://www.portalfiscal.inf.br/nfe'><cStat>100</cStat></retConsSitNFe>"):
    return ('<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
            f'<nfeResultMsg>{texto}</nfeResultMsg></soap:Body></soap:Envelope>')


def cliente(handler, **kw):
    pausas: list[float] = []
    soap = transporte.ClienteSoap(httpx.Client(transport=httpx.MockTransport(handler)), dormir=pausas.append, **kw)
    return soap, pausas


def test_soap_envelope_e_resposta():
    vistos = []

    def h(req):
        vistos.append(req)
        return httpx.Response(200, text=soap_ok())

    soap, _ = cliente(h)
    r = soap.chamar("https://x.test/ws", "http://www.portalfiscal.inf.br/nfe/wsdl/NFeConsultaProtocolo4",
                    "nfeDadosMsg", "<consSitNFe/>", acao="http://acao")
    assert vistos[0].headers["content-type"].startswith("application/soap+xml")
    assert b"<nfeDadosMsg" in vistos[0].content and b"<consSitNFe/>" in vistos[0].content
    assert etree.QName(r.corpo).localname == "nfeResultMsg" and r.tentativas == 1


def test_retentativa_so_em_falha_transitoria():
    chamadas = []

    def h(req):
        chamadas.append(1)
        return httpx.Response(503, text="indisponivel") if len(chamadas) < 3 else httpx.Response(200, text=soap_ok())

    soap, pausas = cliente(h)
    r = soap.chamar("https://x.test/ws", "ns", "nfeDadosMsg", "<a/>")
    assert r.tentativas == 3 and pausas == [2.0, 4.0]            # backoff exponencial

    chamadas.clear()
    soap, pausas = cliente(lambda req: (chamadas.append(1), httpx.Response(400, text="x"))[1])
    with pytest.raises(ErroTransporte) as e:
        soap.chamar("https://x.test/ws", "ns", "nfeDadosMsg", "<a/>")
    assert len(chamadas) == 1 and not pausas and e.value.status == 400   # 4xx não se repete

    def sempre_cai(req):
        raise httpx.ConnectError("sem rota")

    soap, pausas = cliente(sempre_cai, politica=transporte.PoliticaRetentativa(tentativas=3, base=1))
    with pytest.raises(ErroTransporte) as e:
        soap.chamar("https://x.test/ws", "ns", "nfeDadosMsg", "<a/>")
    assert e.value.transitorio and len(pausas) == 2 and e.value.tentativas == 3


def test_soap_fault_nao_repete():
    falha = ('<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body><s:Fault><s:Reason>'
             '<s:Text>certificado recusado</s:Text></s:Reason></s:Fault></s:Body></s:Envelope>')
    soap, pausas = cliente(lambda req: httpx.Response(200, text=falha))
    with pytest.raises(ErroTransporte, match="certificado recusado") as e:
        soap.chamar("https://x.test/ws", "ns", "nfeDadosMsg", "<a/>")
    assert not e.value.transitorio and not pausas


def test_rest_devolve_corpo_de_rejeicao_4xx_e_repete_5xx():
    n = []

    def h(req):
        n.append(1)
        if req.url.path.endswith("/rejeita"):
            return httpx.Response(422, json={"erro": [{"codigo": "E0001", "descricao": "campo inválido"}]})
        return httpx.Response(502, text="bad gateway") if len(n) < 2 else httpx.Response(201, json={"ok": True})

    pausas: list[float] = []
    rest = transporte.ClienteRest(httpx.Client(transport=httpx.MockTransport(h)), "https://adn.test/api/",
                                  dormir=pausas.append)
    status, corpo, tent = rest.post_json("/rejeita", {"dpsXmlGZipB64": "xx"})
    assert status == 422 and "E0001" in corpo and tent == 1
    n.clear()
    status, corpo, tent = rest.post_json("/nfse", {"dpsXmlGZipB64": "xx"})
    assert status == 201 and tent == 2 and pausas == [2.0]


# --------------------------------------------------------------------------- cadeias ICP-Brasil (TLS da SEFAZ)
def test_cadeias_icp_embutidas_conferem_com_o_sha256_registrado():
    import hashlib
    import ssl

    from cryptography.hazmat.primitives.serialization import Encoding

    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import confianca

    esperado = {"ICP-Brasil_Raiz_v10.pem": "6e0bff069a26994c15de2c4888cc54af84882e5495b7fbf66be9ccffec7489f6",
                "SERPRO_SSLv1.pem": "08fc942d5176e568acbef9c595f36a20de6acf9ea30c6f5fcedd48216ed5b070"}
    for nome, sha in esperado.items():
        cert = x509.load_pem_x509_certificate((confianca.PASTA / nome).read_bytes())
        assert hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest() == sha
        assert sha in (confianca.PASTA / "LEIAME.md").read_text(encoding="utf-8")
    raiz = x509.load_pem_x509_certificate((confianca.PASTA / "ICP-Brasil_Raiz_v10.pem").read_bytes())
    assert raiz.subject == raiz.issuer                                       # raiz autoassinada
    ctx = confianca.aplicar(ssl.create_default_context())
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname      # a verificação do servidor segue ligada
