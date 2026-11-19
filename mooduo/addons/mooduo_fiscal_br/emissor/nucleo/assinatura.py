"""XMLDSIG *enveloped* (transformações ``enveloped-signature`` + C14N inclusivo 1.0) para NF-e, NFC-e,
CT-e, MDF-e e a DPS da NFS-e Nacional, e a verificação correspondente.

* O elemento assinado é referenciado por ``URI="#<Id>"``; a ``Signature`` vira irmã dele (ou filha de ``local``,
  conforme o leiaute).
* O algoritmo (SHA-1 ou SHA-256) NÃO é decidido aqui: vem da matriz de versões (``algoritmo_assinatura``),
  porque cada MOC fixa o seu. O ``mooduo_dfe`` usa SHA-1 na manifestação por exigência do MOC da NF-e.
* A chave pode ser um A1 (PKCS#12 em memória) ou um A3 (token/HSM via PKCS#11): ambos implementam
  :class:`Assinador`.
"""

from __future__ import annotations

import base64
from typing import Protocol

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from .erros import ErroAssinatura

NS_DSIG = "http://www.w3.org/2000/09/xmldsig#"
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"

ALGORITMOS = {
    "sha1": (hashes.SHA1, "http://www.w3.org/2000/09/xmldsig#rsa-sha1", "http://www.w3.org/2000/09/xmldsig#sha1"),
    "sha256": (hashes.SHA256, "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256",
               "http://www.w3.org/2001/04/xmlenc#sha256"),
}


class Assinador(Protocol):
    """Quem sabe assinar bytes com a chave do emitente."""

    certificado_der: bytes

    def assinar_bytes(self, dados: bytes, algoritmo: str) -> bytes: ...


def _hash(algoritmo: str):
    try:
        return ALGORITMOS[algoritmo][0]
    except KeyError:
        raise ErroAssinatura(f"algoritmo de assinatura desconhecido: {algoritmo!r} (use sha1 ou sha256)") from None


class AssinadorA1:
    """Chave privada em memória (certificado A1, já aberto por ``mooduo_dfe.sefaz.certificado.Certificado``)."""

    def __init__(self, chave_privada, certificado_x509: x509.Certificate):
        self._chave = chave_privada
        self.certificado_der = certificado_x509.public_bytes(serialization.Encoding.DER)

    @classmethod
    def de_certificado(cls, certificado) -> "AssinadorA1":
        return cls(certificado.chave_privada, certificado.certificado_x509)

    def assinar_bytes(self, dados: bytes, algoritmo: str) -> bytes:
        return self._chave.sign(dados, padding.PKCS1v15(), _hash(algoritmo)())


class AssinadorPKCS11:
    """Certificado A3 (token/cartão/HSM) via PKCS#11. Precisa da biblioteca ``PyKCS11`` e do driver do fabricante
    (``.dll``/``.so``): dependências opcionais, que o projeto não instala por padrão. O PIN vem do chamador e
    nunca é logado. **Não foi exercitado contra um token real**: validar com o dispositivo do cliente."""

    def __init__(self, biblioteca: str, pin: str, *, slot: int | None = None, rotulo: str | None = None):
        try:
            import PyKCS11  # noqa: PLC0415
        except ImportError as erro:
            raise ErroAssinatura("Certificado A3 exige a biblioteca opcional PyKCS11 (pip install PyKCS11) e o "
                                 "driver PKCS#11 do token.") from erro
        self._p11 = PyKCS11
        self._lib = PyKCS11.PyKCS11Lib()
        self._lib.load(biblioteca)
        slots = self._lib.getSlotList(tokenPresent=True)
        if not slots:
            raise ErroAssinatura("Nenhum token A3 conectado.")
        self._sessao = self._lib.openSession(slots[slot or 0])
        self._sessao.login(pin)
        filtro = [(PyKCS11.CKA_CLASS, PyKCS11.CKO_CERTIFICATE)]
        if rotulo:
            filtro.append((PyKCS11.CKA_LABEL, rotulo))
        achados = self._sessao.findObjects(filtro)
        if not achados:
            raise ErroAssinatura("Certificado não encontrado no token.")
        self.certificado_der = bytes(self._sessao.getAttributeValue(achados[0], [PyKCS11.CKA_VALUE])[0])
        chaves = self._sessao.findObjects([(PyKCS11.CKA_CLASS, PyKCS11.CKO_PRIVATE_KEY)])
        if not chaves:
            raise ErroAssinatura("Chave privada não encontrada no token.")
        self._chave = chaves[0]

    def assinar_bytes(self, dados: bytes, algoritmo: str) -> bytes:
        mec = {"sha1": self._p11.CKM_SHA1_RSA_PKCS, "sha256": self._p11.CKM_SHA256_RSA_PKCS}[algoritmo]
        return bytes(self._sessao.sign(self._chave, dados, self._p11.Mechanism(mec, None)))


def canonicalizar(elemento) -> bytes:
    """C14N inclusivo 1.0 de uma subárvore, no contexto de namespaces do documento.

    Reparsear a subárvore evita o ``xmlns=""`` fantasma que o lxml injeta ao canonicalizar um filho solto
    (mesmo cuidado já tomado em ``mooduo_dfe.sefaz.manifestacao``)."""
    return etree.tostring(etree.fromstring(etree.tostring(elemento)), method="c14n", exclusive=False,
                          with_comments=False)


def _achar_por_id(raiz, valor: str):
    achados = raiz.xpath("//*[@Id=$v or @ID=$v or @id=$v]", v=valor)
    if len(achados) != 1:
        raise ErroAssinatura(f"o Id {valor!r} deveria aparecer exatamente uma vez no documento "
                             f"(apareceu {len(achados)})")
    return achados[0]


def assinar(raiz, *, id_referencia: str, assinador: Assinador, algoritmo: str, local=None):
    """Assina o elemento cujo ``Id`` é ``id_referencia`` e acrescenta a ``<Signature>`` em ``local``
    (padrão: o pai do elemento assinado, depois dele). Devolve a ``Signature``."""
    _hash(algoritmo)
    _, uri_sig, uri_dig = ALGORITMOS[algoritmo]
    alvo = _achar_por_id(raiz, id_referencia)
    destino = local if local is not None else alvo.getparent()
    if destino is None:
        raise ErroAssinatura("o elemento assinado não tem pai onde pendurar a Signature")
    if destino.find(f"{{{NS_DSIG}}}Signature") is not None:
        raise ErroAssinatura("o documento já está assinado")
    h = hashes.Hash(_hash(algoritmo)())
    h.update(canonicalizar(alvo))
    digest = base64.b64encode(h.finalize()).decode()

    sig = etree.Element(f"{{{NS_DSIG}}}Signature", nsmap={None: NS_DSIG})
    info = etree.SubElement(sig, f"{{{NS_DSIG}}}SignedInfo")
    etree.SubElement(info, f"{{{NS_DSIG}}}CanonicalizationMethod").set("Algorithm", C14N)
    etree.SubElement(info, f"{{{NS_DSIG}}}SignatureMethod").set("Algorithm", uri_sig)
    ref = etree.SubElement(info, f"{{{NS_DSIG}}}Reference")
    ref.set("URI", f"#{id_referencia}")
    trans = etree.SubElement(ref, f"{{{NS_DSIG}}}Transforms")
    etree.SubElement(trans, f"{{{NS_DSIG}}}Transform").set("Algorithm", ENVELOPED)
    etree.SubElement(trans, f"{{{NS_DSIG}}}Transform").set("Algorithm", C14N)
    etree.SubElement(ref, f"{{{NS_DSIG}}}DigestMethod").set("Algorithm", uri_dig)
    etree.SubElement(ref, f"{{{NS_DSIG}}}DigestValue").text = digest

    # A Signature entra no documento ANTES de canonicalizar o SignedInfo, para herdar o contexto de namespaces
    # que o verificador vai enxergar.
    destino.append(sig)
    valor = assinador.assinar_bytes(canonicalizar(info), algoritmo)
    etree.SubElement(sig, f"{{{NS_DSIG}}}SignatureValue").text = base64.b64encode(valor).decode()
    ki = etree.SubElement(sig, f"{{{NS_DSIG}}}KeyInfo")
    x = etree.SubElement(ki, f"{{{NS_DSIG}}}X509Data")
    etree.SubElement(x, f"{{{NS_DSIG}}}X509Certificate").text = base64.b64encode(assinador.certificado_der).decode()
    return sig


def verificar(raiz, *, certificado: x509.Certificate | None = None) -> list[str]:
    """Confere todas as ``Signature`` do documento. Devolve a lista de problemas (vazia = assinatura íntegra).

    Valida: método de canonicalização e transformações exigidos, digest do elemento referenciado e a
    assinatura do ``SignedInfo`` com a chave do certificado (o do ``KeyInfo``, ou ``certificado`` se dado)."""
    sigs = list(raiz.iter(f"{{{NS_DSIG}}}Signature"))
    if not sigs:
        return ["documento sem Signature"]
    problemas: list[str] = []
    ns = {"d": NS_DSIG}
    for sig in sigs:
        info = sig.find("d:SignedInfo", ns)
        if info is None:
            problemas.append("Signature sem SignedInfo")
            continue
        if info.find("d:CanonicalizationMethod", ns).get("Algorithm") != C14N:
            problemas.append("CanonicalizationMethod diferente de C14N 1.0 inclusivo")
        alg_sig = info.find("d:SignatureMethod", ns).get("Algorithm")
        algoritmo = next((k for k, v in ALGORITMOS.items() if v[1] == alg_sig), None)
        if algoritmo is None:
            problemas.append(f"SignatureMethod não suportado: {alg_sig}")
            continue
        ref = info.find("d:Reference", ns)
        uri = ref.get("URI", "")
        if not uri.startswith("#"):
            problemas.append(f"Reference/URI inesperada: {uri!r}")
            continue
        transf = [t.get("Algorithm") for t in ref.findall("d:Transforms/d:Transform", ns)]
        if transf != [ENVELOPED, C14N]:
            problemas.append(f"Transforms diferentes de [enveloped-signature, C14N]: {transf}")
        try:
            alvo = _achar_por_id(raiz, uri[1:])
        except ErroAssinatura as erro:
            problemas.append(str(erro))
            continue
        copia = etree.fromstring(etree.tostring(alvo))
        for s in list(copia.iter(f"{{{NS_DSIG}}}Signature")):   # transformação enveloped-signature
            s.getparent().remove(s)
        h = hashes.Hash(_hash(algoritmo)())
        h.update(etree.tostring(copia, method="c14n", exclusive=False, with_comments=False))
        if (ref.findtext("d:DigestValue", namespaces=ns) or "").strip() != base64.b64encode(h.finalize()).decode():
            problemas.append("DigestValue não confere com o conteúdo assinado (documento alterado após assinar)")
        cert = certificado
        if cert is None:
            b64 = sig.findtext("d:KeyInfo/d:X509Data/d:X509Certificate", namespaces=ns)
            if not b64:
                problemas.append("Signature sem X509Certificate")
                continue
            cert = x509.load_der_x509_certificate(base64.b64decode(b64))
        try:
            cert.public_key().verify(base64.b64decode(sig.findtext("d:SignatureValue", namespaces=ns).strip()),
                                     canonicalizar(info), padding.PKCS1v15(), _hash(algoritmo)())
        except Exception:  # noqa: BLE001
            problemas.append("SignatureValue inválido para o SignedInfo")
    return problemas
