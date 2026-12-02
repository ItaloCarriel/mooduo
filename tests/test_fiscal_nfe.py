"""Emissor fiscal, fase 2: NF-e 4.00 com IBS/CBS — montagem validada no XSD OFICIAL (PL_010h), assinatura,
envio contra uma SEFAZ simulada (HTTP falso), idempotência e rejeição.

A SEFAZ aqui é um dublê: prova o nosso lado do protocolo, NÃO a aceitação real (isso só a homologação oficial prova)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as V
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroSchema
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap

NS = B.NS
HOJE = dt.date(2026, 11, 19)
FUSO = dt.timezone(dt.timedelta(hours=-4))


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados (scripts/fiscal_baixar_artefatos.py --instalar-todos)")


@pytest.fixture(scope="module")
def assinador():
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA TESTE:12345678000195")])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=30)).sign(chave, hashes.SHA256()))
    return assinatura.AssinadorA1(chave, cert)


def nota(**kw) -> B.NotaFiscal:
    end = B.Endereco("RUA TESTE", "100", "CENTRO", "1100205", "PORTO VELHO", "RO", "76800000")
    emit = B.Emitente("12345678000195", "EMPRESA TESTE LTDA", end, ie="00000000000000", crt=3)
    dest = B.Destinatario("98765432000198", "CLIENTE LTDA", end, ind_ie=1, ie="00000000000001")
    ib = B.calcular_ibscbs(D("100"), D("0.1"), D("0"), D("0.9"), cst="000", c_class_trib="000001")
    it = B.Item("P1", "PRODUTO", "84713012", "5102", "UN", D("2"), D("50"),
                icms={"cst": "00", "base": D("100"), "aliquota": D("17.5"), "valor": D("17.50")},
                pis={"cst": "01", "base": D("100"), "aliquota": D("1.65"), "valor": D("1.65")},
                cofins={"cst": "01", "base": D("100"), "aliquota": D("7.6"), "valor": D("7.60")}, ibscbs=ib)
    args = dict(emitente=emit, itens=[it], pagamentos=[B.Pagamento("01", D("100"))], numero=1, destinatario=dest,
                emissao=dt.datetime(2026, 11, 19, 10, 0, tzinfo=FUSO), codigo_numerico=12345678)
    args.update(kw)
    return B.NotaFiscal(**args)


# --------------------------------------------------------------------------- chave de acesso
def test_chave_e_digito_verificador():
    c = B.chave_acesso("RO", dt.datetime(2026, 11, 19, 10, tzinfo=FUSO), "12345678000195", 55, 1, 1, 1, 12345678)
    assert c == "11261112345678000195550010000000011123456783" and len(c) == 44
    assert B.digito_verificador(c[:43]) == int(c[43])
    # CNPJ alfanumérico (NT 2026.004): letras valem ord(c)-48
    assert 0 <= B.digito_verificador("11261112ABCDEF00019555001000000001112345678") <= 9


# --------------------------------------------------------------------------- montagem + XSD oficial
def test_nfe_com_ibscbs_valida_no_xsd_oficial(assinador):
    nfe, chave = B.montar(nota())
    # sem assinatura o XSD recusa (Signature é obrigatória): prova que a validação é a oficial
    with pytest.raises(ErroSchema, match="Signature"):
        V.validar_nfe(nfe, em=HOJE)
    T.assinar_nfe(nfe, assinador, em=HOJE)
    assert V.validar_nfe(nfe, em=HOJE).id == "PL_010h"
    assert assinatura.verificar(nfe) == []
    assert len(nfe.xpath("//*[local-name()='IBSCBS']")) == 1 and nfe.xpath("//*[local-name()='IBSCBSTot']")
    # IBS/CBS corretos: 100 * 0,1% = 0,10 (UF); 100 * 0,9% = 0,90 (CBS)
    assert nfe.xpath("string(//*[local-name()='vIBSUF'])") == "0.10"
    assert nfe.xpath("string(//*[local-name()='vCBS'])") == "0.90"
    assert nfe.xpath("string(//*[local-name()='vNF'])") == "100.00"


def test_xsd_recusa_valor_invalido(assinador):
    nf = nota()
    nf.itens[0].ncm = "123"          # NCM precisa de 8 dígitos
    nfe, _ = B.montar(nf)
    T.assinar_nfe(nfe, assinador, em=HOJE)
    with pytest.raises(ErroSchema) as e:
        V.validar_nfe(nfe, em=HOJE)
    assert any("NCM" in m for _, m in e.value.erros)


def test_grupos_nao_suportados_falham_explicitamente():
    nf = nota()
    nf.itens[0].icms = {"cst": "10"}
    with pytest.raises(NotImplementedError, match="ICMS CST"):
        B.montar(nf)
    nf = nota()
    nf.itens[0].ibscbs["monofasia"] = {"x": 1}
    with pytest.raises(NotImplementedError, match="monofasia"):
        B.montar(nf)


# --------------------------------------------------------------------------- SEFAZ simulada
def resposta_soap(corpo: str) -> httpx.Response:
    return httpx.Response(200, text=('<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
                                     f'<nfeResultMsg xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/X">{corpo}'
                                     '</nfeResultMsg></soap:Body></soap:Envelope>'))


def prot(chave, cstat=100, motivo="Autorizado o uso da NF-e"):
    return (f'<protNFe xmlns="{NS}" versao="4.00"><infProt><tpAmb>2</tpAmb><verAplic>SVRS202611</verAplic>'
            f'<chNFe>{chave}</chNFe><dhRecbto>2026-11-19T10:00:05-04:00</dhRecbto><nProt>111260000000001</nProt>'
            f'<digVal>AAAAAAAAAAAAAAAAAAAAAAAAAAA=</digVal><cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo></infProt></protNFe>')


def lote(chave, cstat=100, motivo="Autorizado o uso da NF-e"):
    return (f'<retEnviNFe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>SVRS202611</verAplic><cStat>104</cStat>'
            f'<xMotivo>Lote processado</xMotivo><cUF>11</cUF><dhRecbto>2026-11-19T10:00:05-04:00</dhRecbto>'
            f'{prot(chave, cstat, motivo)}</retEnviNFe>')


def sefaz(comportamento):
    chamadas = []

    def h(req):
        arvore = etree.fromstring(req.content)
        if arvore.xpath("//*[local-name()='consSitNFe']"):
            servico, chave = "consulta", arvore.xpath("string(//*[local-name()='chNFe'])")
        else:
            servico, chave = "autorizacao", arvore.xpath("string(//*[local-name()='infNFe']/@Id)")[3:]
        chamadas.append(servico)
        return comportamento(servico, chave)

    soap = ClienteSoap(httpx.Client(transport=httpx.MockTransport(h)), dormir=lambda s: None)
    return soap, chamadas


def test_emite_e_gera_procnfe_valido(assinador):
    soap, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    repo = T.RepositorioMemoria()
    r = T.emitir(nota(), assinador, soap, repo, em=HOJE)
    assert (r.situacao, r.cstat, r.protocolo) == ("autorizada", 100, "111260000000001") and chamadas == ["autorizacao"]
    proc = etree.fromstring(r.xml_autorizado)
    assert etree.QName(proc).localname == "nfeProc" and V.validar_proc(proc, em=HOJE)     # procNFe passa no XSD oficial
    assert repo.docs[r.chave]["situacao"] == "autorizada" and repo.tentativas[0]["cstat"] == 104


def test_idempotencia_nao_reenvia_nota_ja_autorizada(assinador):
    soap, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    repo = T.RepositorioMemoria()
    r1 = T.emitir(nota(), assinador, soap, repo, em=HOJE)
    r2 = T.emitir(nota(), assinador, soap, repo, em=HOJE)           # mesma chave
    assert chamadas == ["autorizacao"] and r2.adotado_da_consulta and r2.protocolo == r1.protocolo


def test_duplicidade_204_adota_o_resultado_pela_consulta(assinador):
    def comp(servico, ch):
        if servico == "autorizacao":
            return resposta_soap(lote(ch, 204, "Duplicidade de NF-e"))
        return resposta_soap(f'<retConsSitNFe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><verAplic>x</verAplic>'
                             f'<cStat>100</cStat><xMotivo>Autorizado</xMotivo><cUF>11</cUF>{prot(ch)}</retConsSitNFe>')

    soap, chamadas = sefaz(comp)
    r = T.emitir(nota(), assinador, soap, T.RepositorioMemoria(), em=HOJE)
    assert chamadas == ["autorizacao", "consulta"] and r.adotado_da_consulta and r.situacao == "autorizada"


def test_rejeicao_registra_codigo_e_motivo_e_nao_repete(assinador):
    soap, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch, 539, "Rejeicao: Duplicidade de NF-e com diferenca na Chave")))
    repo = T.RepositorioMemoria()
    with pytest.raises(ErroRejeicao) as e:
        T.emitir(nota(), assinador, soap, repo, em=HOJE)
    assert e.value.cstat == 539 and "Duplicidade" in e.value.motivo and chamadas == ["autorizacao"]
    assert list(repo.docs.values())[0]["situacao"] == "rejeitada"


def test_falha_de_schema_nao_chega_a_rede(assinador):
    soap, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    nf = nota()
    nf.itens[0].ncm = "1"
    with pytest.raises(ErroSchema):
        T.emitir(nf, assinador, soap, T.RepositorioMemoria(), em=HOJE)
    assert chamadas == []


def test_emite_nfce_com_qrcode_e_valida_proc(assinador):
    soap, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    r = T.emitir(nota(modelo=65, destinatario=None, ind_pres=1), assinador, soap, T.RepositorioMemoria(), em=HOJE,
                 csc="CSC-DE-TESTE", id_token="1", url_qr="https://exemplo.sefaz.test/nfce/qrcode",
                 url_chave="https://exemplo.sefaz.test/nfce/consulta")
    assert r.situacao == "autorizada" and chamadas == ["autorizacao"]
    proc = etree.fromstring(r.xml_autorizado)
    assert proc.xpath("string(//*[local-name()='mod'])") == "65" and proc.xpath("string(//*[local-name()='qrCode'])")
    V.validar_proc(proc, modelo=65, em=HOJE)


def test_nfce_sem_csc_nao_chega_a_rede(assinador):
    soap, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    with pytest.raises(ErroConfiguracao):
        T.emitir(nota(modelo=65, destinatario=None), assinador, soap, T.RepositorioMemoria(), em=HOJE)
    assert chamadas == []


def test_producao_exige_confirmacao_explicita(assinador):
    soap, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
        T.emitir(nota(ambiente=1), assinador, soap, T.RepositorioMemoria(), em=HOJE)
    assert chamadas == []
