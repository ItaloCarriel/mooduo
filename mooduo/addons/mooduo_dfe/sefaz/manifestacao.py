"""Manifestação do destinatário (eventos 2102xx) no RecepcaoEvento do Ambiente Nacional.

A SEFAZ só entrega o RESUMO das notas emitidas contra a empresa; o XML completo (procNFe)
é liberado depois que ela se manifesta. Manifestar é um ato **em nome da empresa, com
efeito fiscal e prazo legal, e não se desfaz** (confirmar, desconhecer e "não realizada"
são definitivos). Por isso a ciência automática vem desligada.

A assinatura usa SHA-1/RSA porque é o que o MOC da NF-e exige; não é escolha de segurança
daqui: evento assinado com SHA-256 é rejeitado ("Assinatura difere do padrão do documento").
"""

from __future__ import annotations

import base64
import datetime as dt
import logging

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from . import resposta as leitura

log = logging.getLogger("mooduo.dfe")

NS_NFE = "http://www.portalfiscal.inf.br/nfe"
NS_DSIG = "http://www.w3.org/2000/09/xmldsig#"
NS_WSDL_EVENTO = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeRecepcaoEvento4"
ACAO_EVENTO = f"{NS_WSDL_EVENTO}/nfeRecepcaoEventoNF"
ORGAO_AMBIENTE_NACIONAL = "91"

TIPOS = {
    "ciencia": {"tp_evento": "210210", "descricao": "Ciencia da Operacao", "justifica": False,
                "rotulo": "Ciência da Operação"},
    "confirmar": {"tp_evento": "210200", "descricao": "Confirmacao da Operacao", "justifica": False,
                  "rotulo": "Confirmação da Operação"},
    "desconhecer": {"tp_evento": "210220", "descricao": "Desconhecimento da Operacao", "justifica": False,
                    "rotulo": "Desconhecimento da Operação"},
    "nao_realizada": {"tp_evento": "210240", "descricao": "Operacao nao Realizada", "justifica": True,
                      "rotulo": "Operação não Realizada"},
}
IRREVERSIVEIS = ("confirmar", "desconhecer", "nao_realizada")
EVENTO_REGISTRADO = {135, 136}
EVENTO_DUPLICADO = 573   # já manifestado antes: para nós é sucesso


class ErroManifestacao(Exception):
    """Falha ao manifestar. ``detalhe`` guarda a resposta completa do servidor."""

    def __init__(self, mensagem, detalhe: str = ""):
        super().__init__(mensagem)
        self.detalhe = detalhe or str(mensagem)


def _canonicalizar(elemento) -> bytes:
    """C14N inclusivo de uma subárvore.

    ``etree.tostring(sub, method="c14n")`` direto numa subárvore injeta um ``xmlns=""`` fantasma
    e o digest sai sobre bytes diferentes dos do documento (cStat 297). Reparseando, a subárvore
    vira a raiz do próprio documento e o C14N sai certo.
    """
    return etree.tostring(etree.fromstring(etree.tostring(elemento)), method="c14n", exclusive=False,
                          with_comments=False)


def _motivo_da_falha(corpo: bytes) -> str:
    try:
        arvore = etree.fromstring(leitura.limpar(corpo))
    except Exception:  # noqa: BLE001
        return (corpo or b"")[:300].decode("utf-8", "replace")
    for nome in ("Text", "faultstring"):
        for e in arvore.xpath(f"//*[local-name()='{nome}']"):
            if e.text and e.text.strip():
                return e.text.strip()
    return etree.tostring(arvore)[:300].decode("utf-8", "replace")


def _agora_com_fuso() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def assinar(evento, chave_privada, certificado) -> None:
    """Assina o ``infEvento`` e pendura a ``Signature`` dentro do ``evento``."""
    inf = evento.find(f"{{{NS_NFE}}}infEvento")
    if inf is None or not inf.get("Id"):
        raise ErroManifestacao("evento sem infEvento/Id: nada para assinar")
    h = hashes.Hash(hashes.SHA1())  # noqa: S303 — exigido pelo MOC
    h.update(_canonicalizar(inf))
    digest = base64.b64encode(h.finalize()).decode()

    sig = etree.SubElement(evento, f"{{{NS_DSIG}}}Signature", nsmap={None: NS_DSIG})
    info = etree.SubElement(sig, f"{{{NS_DSIG}}}SignedInfo")
    etree.SubElement(info, f"{{{NS_DSIG}}}CanonicalizationMethod").set(
        "Algorithm", "http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
    etree.SubElement(info, f"{{{NS_DSIG}}}SignatureMethod").set(
        "Algorithm", "http://www.w3.org/2000/09/xmldsig#rsa-sha1")
    ref = etree.SubElement(info, f"{{{NS_DSIG}}}Reference")
    ref.set("URI", f"#{inf.get('Id')}")
    trans = etree.SubElement(ref, f"{{{NS_DSIG}}}Transforms")
    etree.SubElement(trans, f"{{{NS_DSIG}}}Transform").set(
        "Algorithm", "http://www.w3.org/2000/09/xmldsig#enveloped-signature")
    etree.SubElement(trans, f"{{{NS_DSIG}}}Transform").set(
        "Algorithm", "http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
    etree.SubElement(ref, f"{{{NS_DSIG}}}DigestMethod").set("Algorithm", "http://www.w3.org/2000/09/xmldsig#sha1")
    etree.SubElement(ref, f"{{{NS_DSIG}}}DigestValue").text = digest
    valor = chave_privada.sign(_canonicalizar(info), padding.PKCS1v15(), hashes.SHA1())  # noqa: S303
    etree.SubElement(sig, f"{{{NS_DSIG}}}SignatureValue").text = base64.b64encode(valor).decode()
    ki = etree.SubElement(sig, f"{{{NS_DSIG}}}KeyInfo")
    x509 = etree.SubElement(ki, f"{{{NS_DSIG}}}X509Data")
    etree.SubElement(x509, f"{{{NS_DSIG}}}X509Certificate").text = base64.b64encode(
        certificado.public_bytes(serialization.Encoding.DER)).decode()


def montar_evento(ambiente: int, cnpj: str, chave: str, n_seq: int = 1, justificativa: str | None = None,
                  tipo: str = "ciencia"):
    """``<evento>`` de manifestação do destinatário, ainda por assinar."""
    d = TIPOS.get(tipo)
    if d is None:
        raise ErroManifestacao(f"tipo de manifestação desconhecido: {tipo}")
    just = (justificativa or "").strip()
    if d["justifica"] and not just:
        raise ErroManifestacao(f"{d['rotulo']} exige justificativa (15 a 255 caracteres)")
    if just and not 15 <= len(just) <= 255:
        raise ErroManifestacao("a justificativa precisa ter de 15 a 255 caracteres")
    seq = str(n_seq)
    evento = etree.Element(f"{{{NS_NFE}}}evento", nsmap={None: NS_NFE})
    evento.set("versao", "1.00")
    inf = etree.SubElement(evento, f"{{{NS_NFE}}}infEvento")
    inf.set("Id", f"ID{d['tp_evento']}{chave}{seq.zfill(2)}")

    def campo(nome, valor):
        etree.SubElement(inf, f"{{{NS_NFE}}}{nome}").text = str(valor)

    campo("cOrgao", ORGAO_AMBIENTE_NACIONAL)
    campo("tpAmb", ambiente)
    campo("CNPJ", cnpj)
    campo("chNFe", chave)
    campo("dhEvento", _agora_com_fuso())
    campo("tpEvento", d["tp_evento"])
    campo("nSeqEvento", seq)
    campo("verEvento", "1.00")
    det = etree.SubElement(inf, f"{{{NS_NFE}}}detEvento")
    det.set("versao", "1.00")
    etree.SubElement(det, f"{{{NS_NFE}}}descEvento").text = d["descricao"]
    if d["justifica"]:
        etree.SubElement(det, f"{{{NS_NFE}}}xJust").text = just
    return evento


def montar_envelope(ambiente, cnpj, chave, certificado, tipo="ciencia", justificativa=None, id_lote=None) -> str:
    """SOAP completo, com o evento assinado."""
    evento = montar_evento(ambiente, cnpj, chave, justificativa=justificativa, tipo=tipo)
    assinar(evento, certificado.chave_privada, certificado.certificado_x509)
    env = etree.Element(f"{{{NS_NFE}}}envEvento", nsmap={None: NS_NFE})
    env.set("versao", "1.00")
    etree.SubElement(env, f"{{{NS_NFE}}}idLote").text = str(id_lote or dt.datetime.now().strftime("%Y%m%d%H%M%S"))
    env.append(evento)
    # document/literal SEM wrapper com o nome da operação: o WSDL deste serviço só declara nfeDadosMsg.
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<soap12:Envelope xmlns:soap12="http://www.w3.org/2003/05/soap-envelope"><soap12:Body>'
            f'<nfeDadosMsg xmlns="{NS_WSDL_EVENTO}">{etree.tostring(env, encoding="unicode")}</nfeDadosMsg>'
            '</soap12:Body></soap12:Envelope>')


def manifestar(sessao: httpx.Client, url: str, ambiente: int, cnpj: str, chave: str, certificado,
               tipo: str = "ciencia", justificativa: str | None = None, id_lote=None, timeout: float = 60):
    """Envia a manifestação. Devolve ``(aceita, cstat, motivo)``."""
    corpo = montar_envelope(ambiente, cnpj, chave, certificado, tipo, justificativa, id_lote)
    cab = {"Content-Type": f'application/soap+xml; charset=utf-8; action="{ACAO_EVENTO}"',
           "Accept": "application/soap+xml, text/xml"}
    try:
        r = sessao.post(url, content=corpo.encode("utf-8"), headers=cab, timeout=timeout)
    except httpx.HTTPError as erro:
        raise ErroManifestacao(f"falha de rede ao manifestar: {erro}") from erro
    if r.status_code != 200:
        raise ErroManifestacao(f"HTTP {r.status_code} ao manifestar: {_motivo_da_falha(r.content)}", r.text)
    arvore = etree.fromstring(leitura.limpar(r.content))
    # O cStat do lote (128) não diz se o evento passou; vale o cStat de dentro do retEvento.
    ret = arvore.xpath(".//*[local-name()='retEvento']")
    alvo = ret[0] if ret else arvore
    cstat = int(leitura.texto(alvo, "cStat", "0") or 0)
    motivo = leitura.texto(alvo, "xMotivo")
    aceita = cstat in EVENTO_REGISTRADO or cstat == EVENTO_DUPLICADO
    log.info("manifestação %s (%s) chave=%s cStat=%s %s", "aceita" if aceita else "recusada", tipo, chave, cstat, motivo)
    return aceita, cstat, motivo
