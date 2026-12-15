"""Emissor fiscal, fase 2b: eventos da NF-e (cancelamento, CC-e, inutilização) validados nos XSD oficiais,
QR Code da NFC-e e contingência. SEFAZ simulada."""

from __future__ import annotations

import datetime as dt
import hashlib

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import events as E
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroSchema
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap

from .test_fiscal_nfe import HOJE, nota  # noqa: F401  (reaproveita a nota-modelo)

NS = B.NS
CHAVE = "11261112345678000195550010000000011123456783"


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")


@pytest.fixture(scope="module")
def assinador():
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA TESTE:12345678000195")])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=30)).sign(chave, hashes.SHA256()))
    return assinatura.AssinadorA1(chave, cert)


def soap_de(cstat, servico_tag, extra=""):
    visto = []

    def h(req):
        visto.append(req.content)
        if servico_tag == "retEvento":
            corpo = (f'<retEnvEvento xmlns="{NS}" versao="1.00"><idLote>1</idLote><tpAmb>2</tpAmb><verAplic>x</verAplic>'
                     f'<cOrgao>11</cOrgao><cStat>128</cStat><xMotivo>Lote de Evento Processado</xMotivo>'
                     f'<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><verAplic>x</verAplic><cOrgao>11</cOrgao>'
                     f'<cStat>{cstat}</cStat><xMotivo>{extra or "Evento registrado"}</xMotivo><nProt>911260000000009</nProt>'
                     f'</infEvento></retEvento></retEnvEvento>')
        else:
            corpo = (f'<retInutNFe xmlns="{NS}" versao="4.00"><infInut><tpAmb>2</tpAmb><verAplic>x</verAplic>'
                     f'<cStat>{cstat}</cStat><xMotivo>{extra or "Inutilizacao de numero homologado"}</xMotivo>'
                     f'<cUF>11</cUF></infInut></retInutNFe>')
        return httpx.Response(200, text='<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>'
                                        f'<r>{corpo}</r></s:Body></s:Envelope>')

    return ClienteSoap(httpx.Client(transport=httpx.MockTransport(h)), dormir=lambda s: None), visto


KW = dict(modelo=55, uf="RO", ambiente=2, cnpj="12345678000195", em=HOJE)


def test_cancelamento_valida_no_xsd_e_assina(assinador):
    soap, visto = soap_de(135, "retEvento")
    cstat, motivo, nprot, xml = E.cancelar(soap, assinador, chave=CHAVE, protocolo="111260000000001",
                                           justificativa="Cancelamento por erro de digitacao", confirmado=True, **KW)
    assert (cstat, nprot) == (135, "911260000000009")
    env = etree.fromstring(xml)
    assert assinatura.verificar(env) == [] and env.xpath("string(//*[local-name()='tpEvento'])") == "110111"
    assert len(visto) == 1


def test_cancelamento_exige_confirmacao_e_justificativa(assinador):
    soap, visto = soap_de(135, "retEvento")
    with pytest.raises(ErroConfiguracao, match="irrevers"):
        E.cancelar(soap, assinador, chave=CHAVE, protocolo="1", justificativa="x" * 20, **KW)
    with pytest.raises(ValueError, match="15 a 255"):
        E.cancelar(soap, assinador, chave=CHAVE, protocolo="1", justificativa="curta", confirmado=True, **KW)
    assert visto == []


def test_cancelamento_rejeitado_levanta_com_codigo(assinador):
    soap, _ = soap_de(573, "retEvento", "Rejeicao: Duplicidade de evento")
    with pytest.raises(ErroRejeicao) as e:
        E.cancelar(soap, assinador, chave=CHAVE, protocolo="111260000000001", justificativa="Cancelamento por erro de digitacao",
                   confirmado=True, **KW)
    assert e.value.cstat == 573


def test_cancelamento_por_substituicao_110112_valida_no_xsd_oficial_e_assina(assinador):
    soap, visto = soap_de(135, "retEvento")
    cstat, _motivo, nprot, xml = E.cancelar_por_substituicao(
        soap, assinador, uf="RO", ambiente=2, cnpj="12345678000195", chave=CHAVE, protocolo="111260000000001",
        chave_substituta="11261112345678000195650010000000029123456781",
        justificativa="Cancelamento por substituicao: NFC-e emitida em contingencia offline com novo numero",
        confirmado=True, em=HOJE)
    env = etree.fromstring(xml)
    assert (cstat, nprot) == (135, "911260000000009") and assinatura.verificar(env) == []
    assert env.xpath("string(//*[local-name()='tpEvento'])") == "110112"
    assert env.xpath("string(//*[local-name()='chNFeRef'])") == "11261112345678000195650010000000029123456781"
    assert env.xpath("string(//*[local-name()='descEvento'])") == "Cancelamento por substituicao"
    assert len(visto) == 1
    with pytest.raises(ErroConfiguracao, match="irrevers"):
        E.cancelar_por_substituicao(soap, assinador, uf="RO", ambiente=2, cnpj="12345678000195", chave=CHAVE,
                                    protocolo="1", chave_substituta=CHAVE, justificativa="x" * 20, em=HOJE)

def test_cce_usa_texto_fixo_do_xsd_oficial(assinador):
    soap, visto = soap_de(135, "retEvento")
    E.carta_correcao(soap, assinador, chave=CHAVE, correcao="Correcao do endereco de entrega do destinatario", seq=1, **KW)
    xml = etree.fromstring(visto[0])
    cond = xml.xpath("string(//*[local-name()='xCondUso'])")
    assert cond.startswith("A Carta de Correção") or "Carta de Corre" in cond      # lido do XSD, não digitado
    assert xml.xpath("string(//*[local-name()='tpEvento'])") == "110110"


def test_inutilizacao_valida_e_registra(assinador):
    soap, visto = soap_de(102, "retInutNFe")
    cstat, motivo, _ = E.inutilizar(soap, assinador, serie=1, ini=10, fim=12, ano=2026,
                                    justificativa="Pulo de numeracao por falha no sistema", **KW)
    assert cstat == 102 and etree.fromstring(visto[0]).xpath("//*[local-name()='nNFFin']")
    with pytest.raises(ValueError, match="invertida"):
        E.montar_inutilizacao(2, "RO", 2026, "12345678000195", 55, 1, 12, 10, "justificativa valida aqui")


def test_xsd_recusa_evento_malformado(assinador):
    env, ev, ident = E.montar_cancelamento(2, "12345678000195", CHAVE, "111260000000001", "Cancelamento por erro de digitacao")
    env.find(f".//{{{NS}}}nProt").text = "123"      # nProt precisa de 15 dígitos
    assinatura.assinar(env, id_referencia=ident, assinador=assinador, algoritmo="sha1", local=ev)
    with pytest.raises(ErroSchema):
        xsd.validar(env, "nfe", "evento_cancelamento", em=HOJE)


# --------------------------------------------------------------------------- NFC-e
def test_qrcode_online_e_hash():
    url = "https://exemplo.sefaz.test/nfce/qrcode"
    qr = E.qrcode_nfce(CHAVE, 2, "000001", "CSC-DE-TESTE", url)
    base = f"{CHAVE}|2|2|1"
    esperado = hashlib.sha1((base + "CSC-DE-TESTE").encode()).hexdigest().upper()
    assert qr == f"{url}?p={base}|{esperado}"
    with pytest.raises(ErroConfiguracao):
        E.qrcode_nfce(CHAVE, 2, "", "", url)


def test_nfce_com_qrcode_valida_no_xsd(assinador):
    nf = nota(modelo=65, destinatario=None, ind_pres=1)
    nfe, chave = B.montar(nf)
    qr = E.qrcode_nfce(chave, 2, "1", "CSC-DE-TESTE", "https://exemplo.sefaz.test/nfce/qrcode")
    E.inf_nfe_supl(nfe, qr, "https://exemplo.sefaz.test/nfce/consulta")
    T.assinar_nfe(nfe, assinador, modelo=65, em=HOJE)
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as V

    assert V.validar_nfe(nfe, modelo=65, em=HOJE).documento == "nfce"
    assert nfe.xpath("string(//*[local-name()='tpImp'])") == "4" and nfe.xpath("string(//*[local-name()='mod'])") == "65"


# --------------------------------------------------------------------------- contingência
def test_contingencia_exige_data_e_justificativa(assinador):
    with pytest.raises(ValueError, match="contingência"):
        B.montar(nota(tp_emis=6))
    nf = nota(tp_emis=6, contingencia_em=dt.datetime(2026, 11, 19, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=-4))),
              contingencia_motivo="SEFAZ de origem fora do ar, entrada em SVC-AN")
    nfe, chave = B.montar(nf)
    assert chave[34] == "6" and nfe.xpath("string(//*[local-name()='dhCont'])")
    T.assinar_nfe(nfe, assinador, em=HOJE)
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as V

    assert V.validar_nfe(nfe, em=HOJE)
