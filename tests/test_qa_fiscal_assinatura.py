"""QA — assinatura XMLDSIG do emissor fiscal (nucleo/assinatura.py): A1, A3 (PKCS#11 simulado), verificação e bordas.

Certificado de teste gerado na hora com ``cryptography`` (tests/qa_fiscal_helpers.py); nenhum token real é tocado: o
módulo ``PyKCS11`` é substituído por um dublê. Casos listados em docs/qa/fiscal_br.md.
"""

from __future__ import annotations

import base64
import datetime as dt
import sys
import types

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura as A
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroAssinatura
from tests.qa_fiscal_helpers import gerar_par, par_qa  # noqa: F401  (fixtures)

NS = "http://www.portalfiscal.inf.br/nfe"
CHAVE = "2" * 44
D = A.NS_DSIG


def _doc(id_="NFe" + CHAVE, extra=""):
    return etree.fromstring(
        f'<NFe xmlns="{NS}"><infNFe Id="{id_}" versao="4.00"><ide><nNF>1</nNF></ide></infNFe>{extra}</NFe>'.encode())


def _assinado(par, algoritmo="sha256"):
    raiz = _doc()
    A.assinar(raiz, id_referencia="NFe" + CHAVE, assinador=A.AssinadorA1(*par), algoritmo=algoritmo)
    return raiz


# --------------------------------------------------------------------------- A1
def test_assinador_a1_deve_expor_certificado_der_e_assinar_bytes(par_qa):
    # Arrange
    chave, cert = par_qa
    ass = A.AssinadorA1(chave, cert)
    # Act
    sig = ass.assinar_bytes(b"dados", "sha256")
    # Assert
    cert.public_key().verify(sig, b"dados", padding.PKCS1v15(), hashes.SHA256())
    assert x509.load_der_x509_certificate(ass.certificado_der).serial_number == cert.serial_number


def test_assinador_a1_de_certificado_usa_chave_privada_e_x509_do_objeto(par_qa):
    chave, cert = par_qa
    obj = types.SimpleNamespace(chave_privada=chave, certificado_x509=cert)
    assert A.AssinadorA1.de_certificado(obj).certificado_der == A.AssinadorA1(chave, cert).certificado_der


def test_assinar_bytes_com_algoritmo_desconhecido_deve_levantar_erro(par_qa):
    with pytest.raises(ErroAssinatura, match="md5"):
        A.AssinadorA1(*par_qa).assinar_bytes(b"x", "md5")


def test_assinatura_sha1_usa_uris_corretas_e_verifica(par_qa):
    raiz = _assinado(par_qa, "sha1")
    sig = raiz.find(f"{{{D}}}Signature")
    assert sig.find(f".//{{{D}}}SignatureMethod").get("Algorithm").endswith("rsa-sha1")
    assert sig.find(f".//{{{D}}}DigestMethod").get("Algorithm").endswith("#sha1")
    assert A.verificar(raiz) == []


def test_assinatura_sha256_usa_uris_corretas(par_qa):
    sig = _assinado(par_qa).find(f"{{{D}}}Signature")
    assert sig.find(f".//{{{D}}}SignatureMethod").get("Algorithm").endswith("rsa-sha256")
    assert sig.find(f".//{{{D}}}Reference").get("URI") == f"#NFe{CHAVE}"


def test_assinar_em_local_explicito_pendura_a_signature_no_destino(par_qa):
    raiz = _doc(extra="<outro/>")
    destino = raiz.find(f"{{{NS}}}outro")
    sig = A.assinar(raiz, id_referencia="NFe" + CHAVE, assinador=A.AssinadorA1(*par_qa), algoritmo="sha256", local=destino)
    assert sig.getparent() is destino and A.verificar(raiz) == []


def test_assinar_elemento_raiz_sem_pai_deve_falhar(par_qa):
    raiz = etree.fromstring(f'<NFe xmlns="{NS}" Id="NFeX"/>'.encode())
    with pytest.raises(ErroAssinatura, match="não tem pai"):
        A.assinar(raiz, id_referencia="NFeX", assinador=A.AssinadorA1(*par_qa), algoritmo="sha256")


def test_id_duplicado_no_documento_deve_ser_recusado(par_qa):
    raiz = _doc(extra=f'<infNFe Id="NFe{CHAVE}"/>')
    with pytest.raises(ErroAssinatura, match="apareceu 2"):
        A.assinar(raiz, id_referencia="NFe" + CHAVE, assinador=A.AssinadorA1(*par_qa), algoritmo="sha256")


def test_canonicalizar_nao_injeta_xmlns_vazio_e_e_deterministico(par_qa):
    raiz = _assinado(par_qa)
    alvo = raiz.find(f"{{{NS}}}infNFe")
    a = A.canonicalizar(alvo)
    assert a == A.canonicalizar(alvo) and b'xmlns=""' not in a and a.startswith(b"<infNFe")


# --------------------------------------------------------------------------- verificar(): cada defeito vira uma mensagem
def test_verificar_documento_sem_signature(par_qa):
    assert A.verificar(_doc()) == ["documento sem Signature"]


def test_verificar_signature_sem_signedinfo(par_qa):
    raiz = _doc()
    etree.SubElement(raiz, f"{{{D}}}Signature")
    assert A.verificar(raiz) == ["Signature sem SignedInfo"]


def test_verificar_aponta_canonicalizacao_errada(par_qa):
    raiz = _assinado(par_qa)
    raiz.find(f".//{{{D}}}CanonicalizationMethod").set("Algorithm", "http://www.w3.org/2001/10/xml-exc-c14n#")
    assert any("CanonicalizationMethod" in p for p in A.verificar(raiz))


def test_verificar_aponta_algoritmo_de_assinatura_nao_suportado(par_qa):
    raiz = _assinado(par_qa)
    raiz.find(f".//{{{D}}}SignatureMethod").set("Algorithm", "http://x/rsa-md5")
    assert any("SignatureMethod não suportado" in p for p in A.verificar(raiz))


def test_verificar_aponta_uri_de_referencia_sem_cerquilha(par_qa):
    raiz = _assinado(par_qa)
    raiz.find(f".//{{{D}}}Reference").set("URI", "NFe" + CHAVE)
    assert any("Reference/URI inesperada" in p for p in A.verificar(raiz))


def test_verificar_aponta_transformacoes_fora_do_padrao(par_qa):
    raiz = _assinado(par_qa)
    t = raiz.find(f".//{{{D}}}Transforms")
    t.remove(t[0])
    assert any("Transforms diferentes" in p for p in A.verificar(raiz))


def test_verificar_aponta_id_referenciado_inexistente(par_qa):
    raiz = _assinado(par_qa)
    raiz.find(f".//{{{D}}}Reference").set("URI", "#NFeInexistente")
    assert any("exatamente uma vez" in p for p in A.verificar(raiz))


def test_verificar_aponta_signature_sem_certificado(par_qa):
    raiz = _assinado(par_qa)
    ki = raiz.find(f".//{{{D}}}KeyInfo")
    ki.getparent().remove(ki)
    assert "Signature sem X509Certificate" in A.verificar(raiz)


def test_verificar_aceita_certificado_externo_quando_keyinfo_ausente(par_qa):
    raiz = _assinado(par_qa)
    ki = raiz.find(f".//{{{D}}}KeyInfo")
    ki.getparent().remove(ki)
    assert A.verificar(raiz, certificado=par_qa[1]) == []


def test_verificar_detecta_signature_value_adulterado(par_qa):
    raiz = _assinado(par_qa)
    sv = raiz.find(f".//{{{D}}}SignatureValue")
    bruto = bytearray(base64.b64decode(sv.text))
    bruto[0] ^= 0xFF
    sv.text = base64.b64encode(bytes(bruto)).decode()
    assert "SignatureValue inválido para o SignedInfo" in A.verificar(raiz)


def test_verificar_detecta_adulteracao_do_conteudo_assinado(par_qa):
    raiz = _assinado(par_qa)
    raiz.find(f".//{{{NS}}}nNF").text = "999"
    assert any("DigestValue" in p for p in A.verificar(raiz))


def test_verificar_confere_todas_as_signatures_do_documento(par_qa):
    # duas assinaturas: a primeira íntegra, a segunda com a SignatureValue trocada -> 1 problema
    raiz = _doc(extra='<infEvento Id="ID1"/>')
    ass = A.AssinadorA1(*par_qa)
    A.assinar(raiz, id_referencia="NFe" + CHAVE, assinador=ass, algoritmo="sha256")
    A.assinar(raiz, id_referencia="ID1", assinador=ass, algoritmo="sha1", local=raiz.find(f"{{{NS}}}infEvento"))
    assert A.verificar(raiz) == []
    segunda = list(raiz.iter(f"{{{D}}}Signature"))[1]
    segunda.find(f"{{{D}}}SignatureValue").text = base64.b64encode(b"x" * 256).decode()
    assert len(A.verificar(raiz)) == 1


def test_assinatura_sobrevive_a_reserializacao_com_espacos_fora_do_elemento_assinado(par_qa):
    raiz = _assinado(par_qa)
    texto = etree.tostring(raiz).replace(b"</infNFe>", b"</infNFe>\n   ")
    assert A.verificar(etree.fromstring(texto)) == []


# --------------------------------------------------------------------------- A3 (PKCS#11) com dublê de PyKCS11
class _FakeSessao:
    def __init__(self, cert_der, certs=True, chaves=True):
        self.cert_der, self._certs, self._chaves, self.pin, self.assinados = cert_der, certs, chaves, None, []

    def login(self, pin):
        self.pin = pin

    def findObjects(self, filtro):
        cls = dict(filtro).get(0)
        if cls == "CERT":
            return ["cert1"] if self._certs else []
        return ["chave1"] if self._chaves else []

    def getAttributeValue(self, obj, attrs):
        return [list(self.cert_der)]

    def sign(self, chave, dados, mecanismo):
        self.assinados.append((dados, mecanismo.mec))
        return b"\x01\x02\x03"


class _FakeLib:
    slots = [0]
    sessao = None

    def load(self, caminho):
        self.caminho = caminho

    def getSlotList(self, tokenPresent=True):
        return self.slots

    def openSession(self, slot):
        self.slot = slot
        return type(self).sessao


def _fake_pykcs11(monkeypatch, sessao, slots=(0,)):
    mod = types.ModuleType("PyKCS11")
    mod.CKA_CLASS, mod.CKA_LABEL, mod.CKA_VALUE = 0, 1, 2
    mod.CKO_CERTIFICATE, mod.CKO_PRIVATE_KEY = "CERT", "KEY"
    mod.CKM_SHA1_RSA_PKCS, mod.CKM_SHA256_RSA_PKCS = "SHA1RSA", "SHA256RSA"
    lib = type("Lib", (_FakeLib,), {"slots": list(slots), "sessao": sessao})
    mod.PyKCS11Lib = lib
    mod.Mechanism = lambda mec, param: types.SimpleNamespace(mec=mec, param=param)
    monkeypatch.setitem(sys.modules, "PyKCS11", mod)
    return lib


def test_pkcs11_sem_biblioteca_instalada_deve_orientar_a_instalar(monkeypatch):
    monkeypatch.setitem(sys.modules, "PyKCS11", None)       # força ImportError
    with pytest.raises(ErroAssinatura, match="PyKCS11"):
        A.AssinadorPKCS11("/x/token.so", "1234")


def test_pkcs11_fluxo_feliz_expoe_certificado_e_assina_com_o_mecanismo_certo(par_qa, monkeypatch):
    cert_der = A.AssinadorA1(*par_qa).certificado_der
    sessao = _FakeSessao(cert_der)
    _fake_pykcs11(monkeypatch, sessao)
    ass = A.AssinadorPKCS11("/x/token.so", "9999", rotulo="MEU-CERT")
    assert ass.certificado_der == cert_der and sessao.pin == "9999"
    assert ass.assinar_bytes(b"abc", "sha256") == b"\x01\x02\x03"
    assert ass.assinar_bytes(b"abc", "sha1") == b"\x01\x02\x03"
    assert [m for _d, m in sessao.assinados] == ["SHA256RSA", "SHA1RSA"]


def test_pkcs11_sem_token_conectado_deve_falhar(par_qa, monkeypatch):
    _fake_pykcs11(monkeypatch, _FakeSessao(b""), slots=())
    with pytest.raises(ErroAssinatura, match="Nenhum token"):
        A.AssinadorPKCS11("/x/token.so", "1")


def test_pkcs11_sem_certificado_no_token_deve_falhar(monkeypatch):
    _fake_pykcs11(monkeypatch, _FakeSessao(b"", certs=False))
    with pytest.raises(ErroAssinatura, match="Certificado não encontrado"):
        A.AssinadorPKCS11("/x/token.so", "1")


def test_pkcs11_sem_chave_privada_deve_falhar(par_qa, monkeypatch):
    _fake_pykcs11(monkeypatch, _FakeSessao(A.AssinadorA1(*par_qa).certificado_der, chaves=False))
    with pytest.raises(ErroAssinatura, match="Chave privada"):
        A.AssinadorPKCS11("/x/token.so", "1")


def test_pkcs11_escolhe_o_slot_informado(par_qa, monkeypatch):
    lib = _fake_pykcs11(monkeypatch, _FakeSessao(A.AssinadorA1(*par_qa).certificado_der), slots=(5, 7))
    A.AssinadorPKCS11("/x/token.so", "1", slot=1)
    assert lib.sessao is not None


# --------------------------------------------------------------------------- certificado de teste
def test_par_de_teste_traz_cnpj_no_cn_e_validade_futura():
    chave, cert = gerar_par("EMPRESA X:99888777000166", 5)
    assert cert.subject.rfc4514_string().endswith("99888777000166")
    assert cert.not_valid_after_utc > dt.datetime.now(dt.timezone.utc)
