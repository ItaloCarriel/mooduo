"""Identidade imutável anterior à futura transmissão de brinde.

Função pura, sem chave privada, alocação de número ou acesso ao autorizador.
O certificado esperado deve vir do contexto fiscal protegido da empresa,
nunca do navegador. A correspondência prova identidade dos bytes, não
validade ICP-Brasil ou autorização de emissão.
"""
from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime

from cryptography import x509

from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C


def identidade(uso, xml_assinado: bytes, *, certificado_der: bytes, ambiente, emitente,
               destinatario, destino, agora):
    """Produz os metadados de uma intenção, não transmite nem persiste."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder, validator
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    if uso["estado"] != "reservado" or ambiente not in (1, 2) or not isinstance(xml_assinado, bytes):
        raise ValueError("Intenção exige reserva ativa, ambiente e bytes assinados.")
    pontos = {b.get("ponto") for b in uso["snapshot"]["brindes"]}
    if len(pontos) != 1 or not next(iter(pontos)):
        raise ValueError("Depósito reservado não identificado.")
    raiz = C._xml(xml_assinado, "NFe")
    inf = C._um(raiz, "infNFe")
    ide = C._um(inf, "ide")
    chave = (inf.get("Id") or "")[3:]
    if (inf.get("Id") != "NFe" + chave or not re.fullmatch(r"[0-9]{44}", chave)
            or C._texto(ide, "tpAmb") != str(ambiente) or C._texto(ide, "mod") != "55"
            or C._texto(ide, "tpEmis") != "1"):
        raise ValueError("Identidade, modelo ou ambiente fiscal divergente.")
    emissao = datetime.fromisoformat(C._texto(ide, "dhEmi"))
    serie, numero, cnf = (int(C._texto(ide, k)) for k in ("serie", "nNF", "cNF"))
    if (emissao.utcoffset() is None or agora.utcoffset() is None
            or not uso["reservado_em"].replace(microsecond=0) <= emissao <= agora
            or (serie, numero, cnf) == (999, 1, 12345678)
            or builder.chave_acesso(emitente.endereco.uf, emissao, emitente.cnpj, 55, serie, numero, 1, cnf) != chave):
        raise ValueError("Data, numeração ou chave inválida ou de prévia.")
    sig = raiz.findall(C.DS + "Signature")
    refs = sig[0].findall(f"{C.DS}SignedInfo/{C.DS}Reference") if len(sig) == 1 else []
    certs = sig[0].findall(f"{C.DS}KeyInfo/{C.DS}X509Data/{C.DS}X509Certificate") if len(sig) == 1 else []
    if len(refs) != 1 or refs[0].get("URI") != "#NFe" + chave or len(certs) != 1:
        raise ValueError("Assinatura ou referência fiscal não exclusiva.")
    try:
        cert_embutido = base64.b64decode("".join((certs[0].text or "").split()), validate=True)
        certificado = x509.load_der_x509_certificate(certificado_der)
    except (ValueError, TypeError) as exc:
        raise ValueError("Certificado fiscal ilegível.") from exc
    try:
        pacote = validator.validar_nfe(raiz, em=agora)
    except ErroFiscal as exc:
        raise ValueError("XML assinado não passou na validação fiscal local.") from exc
    _, algoritmo_sig, algoritmo_digest = assinatura.ALGORITMOS[pacote.algoritmo_assinatura]
    if (cert_embutido != certificado_der
            or sig[0].find(f"{C.DS}SignedInfo/{C.DS}SignatureMethod").get("Algorithm") != algoritmo_sig
            or refs[0].find(C.DS + "DigestMethod").get("Algorithm") != algoritmo_digest
            or assinatura.verificar(raiz, certificado=certificado)):
        raise ValueError("Assinatura não corresponde ao certificado esperado ou pacote vigente.")
    C._conferir_conteudo(uso, inf, ide, chave, ambiente=ambiente, emitente=emitente,
                         destinatario=destinatario, destino=destino, emissao=emissao)
    return {
        "company_id": str(uso["company_id"]), "uso_id": str(uso["id"]), "ponto_id": next(iter(pontos)),
        "ambiente": ambiente, "emitente_cnpj": emitente.cnpj, "serie": serie, "numero": numero,
        "chave": chave, "emissao": emissao, "pacote_xsd": pacote.id, "snapshot_sha256": C._vinculo(uso),
        "xml_sha256": hashlib.sha256(xml_assinado).hexdigest(),
        "certificado_sha256": hashlib.sha256(certificado_der).hexdigest(),
    }
