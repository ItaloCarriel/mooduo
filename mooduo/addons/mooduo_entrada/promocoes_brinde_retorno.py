"""Diagnóstico em memória de retornos EXCLUSIVAMENTE sintéticos.

Não é transporte, writer fiscal ou prova de autenticidade. Não há rota,
rede, persistência de protocolo, retry, autorização ou consumo. A futura
captura mTLS exigirá identidade de origem independente deste laboratório.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from lxml import etree

from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T

_MAX_RESPOSTA = 16 * 1024 * 1024


def conferir_claim(uso, xml, intencao, tentativa, *, certificado_der, **contexto):
    """Reconstitui compromissos sem devolver envelope ou endereço do destino."""
    dados = I.identidade(uso, xml, certificado_der=certificado_der, **contexto)
    # A intenção mantém a identidade do documento, mesmo se uma consulta
    # posterior usar outro lote (consulta, por definição, não tem lote).
    campos = ("company_id", "uso_id", "ponto_id", "ambiente", "emitente_cnpj", "serie", "numero",
              "chave", "emissao", "pacote_xsd", "snapshot_sha256", "xml_sha256", "certificado_sha256")
    if dados["ambiente"] != 2 or any((intencao[k] != dados[k] if k == "emissao" else str(intencao[k]) != str(dados[k]))
                                         for k in campos):
        raise ValueError("Identidade preparada divergente.")
    if (str(tentativa["company_id"]) != dados["company_id"] or str(tentativa["uso_id"]) != dados["uso_id"]
            or tentativa["xml_sha256"] != dados["xml_sha256"]):
        raise ValueError("Tentativa pertence a outro documento ou reserva.")
    UUID(str(tentativa["id"]))
    operacao = tentativa["operacao"]
    evento = {"autorizacao": "envio_iniciado", "consulta": "retorno_desconhecido"}.get(operacao)
    if not evento or tentativa["evento"] != evento:
        raise ValueError("Evento da tentativa incompatível.")
    prova = T._envelope(dados, xml, operacao=operacao, lote=tentativa["lote"], agora=contexto["agora"])
    if any(tentativa[k] != v for k, v in prova.items()):
        raise ValueError("Compromisso de requisição, destino ou pacote divergente.")
    if not dados["emissao"] <= tentativa["criado_em"] <= contexto["agora"]:
        raise ValueError("Data da tentativa incompatível.")
    return dados


def _raiz_resposta(bruto, operacao):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as F
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import NS_SOAP12

    if not isinstance(bruto, bytes) or not 0 < len(bruto) <= _MAX_RESPOSTA:
        raise ValueError("Resposta ausente ou acima do limite.")
    soap = "{" + NS_SOAP12 + "}"
    raiz = etree.fromstring(bruto, parser=etree.XMLParser(resolve_entities=False, no_network=True,
                                                        load_dtd=False, recover=False))
    if raiz.getroottree().docinfo.doctype or raiz.tag != soap + "Envelope":
        raise ValueError("Envelope SOAP inválido.")
    bodies = raiz.findall(soap + "Body")
    if len(bodies) != 1 or len(bodies[0]) != 1:
        raise ValueError("Corpo SOAP não exclusivo.")
    wsdl = "{" + F.WSDL + F.SERVICOS[operacao] + "}"
    wrapper = bodies[0][0]
    if wrapper.tag != wsdl + "nfeResultMsg" or len(wrapper) != 1:
        raise ValueError("Resposta não pertence ao serviço esperado.")
    ret = wrapper[0]
    nome = "retEnviNFe" if operacao == "autorizacao" else "retConsSitNFe"
    if ret.tag != C.NFE + nome:
        raise ValueError("Tipo de retorno incompatível.")
    return ret, nome


def _validar_retorno(ret, nome, dados, agora):
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz, xsd

    # Usar os próprios arquivos oficiais de retorno, não um esquema inventado.
    p = matriz.pacote_vigente("nfe", agora)
    if p.id != dados["pacote_xsd"]:
        raise ValueError("Pacote de retorno divergente.")
    pasta = Path(xsd._pasta_normalizada(str(p.pasta))) if p.normalizar_regex else p.pasta
    if not xsd._schema(str(pasta / (nome + "_v4.00.xsd"))).validate(ret):
        raise ValueError("Retorno não atende ao XSD oficial.")
    if C._texto(ret, "tpAmb") != "2":
        raise ValueError("Ambiente do retorno divergente.")


def diagnosticar_retorno_sintetico(uso, xml, intencao, tentativa, *, certificado_der, bruto,
                                  status_http, recebido_em, **contexto):
    """Classifica um fixture; até um retorno coerente é apenas diagnóstico.

    Não aceita função de rede, URL, credencial, protocolo separado ou
    opção que mude a origem sintética. Retorna somente hashes e códigos.
    """
    if status_http is not None and (type(status_http) is not int or not 100 <= status_http <= 599):
        raise ValueError("Status HTTP inválido.")
    dados = conferir_claim(uso, xml, intencao, tentativa, certificado_der=certificado_der, **contexto)
    if not tentativa["criado_em"] <= recebido_em <= contexto["agora"]:
        raise ValueError("Horário de captura incompatível.")
    classificacao = _classificar(xml, dados, tentativa, bruto, status_http, recebido_em)
    # Não partilhar protocolo ou seu compromisso com o laboratório.
    classificacao.pop("protocolo_sha256", None)
    classificacao.pop("protocolo_em", None)
    classificacao["estado"] = {"protocolo_coerente": "protocolo_coerente_sintetico",
                                "nao_localizada": "nao_localizada_sintetica"}.get(
                                    classificacao["estado"], classificacao["estado"])
    return {
        "tentativa_id": str(tentativa["id"]), "uso_id": dados["uso_id"], "operacao": tentativa["operacao"],
        "ambiente": 2, "origem": "fixture_sintetica", "evidencia_autenticada": False, "permite_consumir": False,
        "http": status_http, "recebido_em": recebido_em.isoformat(),
        "xml_sha256": dados["xml_sha256"], "requisicao_sha256": tentativa["requisicao_sha256"],
        "destino_sha256": tentativa["destino_sha256"], **classificacao,
    }


def _classificar(xml, dados, tentativa, bruto, status_http, recebido_em):
    """Classificação pura, sem afirmação de origem, autorização ou consumo."""
    resultado = {"estado": "retorno_desconhecido", "resposta_sha256": None}
    if isinstance(bruto, bytes) and 0 < len(bruto) <= _MAX_RESPOSTA:
        resultado["resposta_sha256"] = hashlib.sha256(bruto).hexdigest()
    if status_http != 200 or resultado["resposta_sha256"] is None:
        return resultado
    try:
        op = tentativa["operacao"]
        ret, nome = _raiz_resposta(bruto, op)
        _validar_retorno(ret, nome, dados, recebido_em)
        cstat = int(C._texto(ret, "cStat"))
        if op == "consulta" and C._texto(ret, "chNFe") != dados["chave"]:
            raise ValueError("Chave consultada divergente.")
        dh = datetime.fromisoformat(C._texto(ret, "dhRecbto"))
        if not dados["emissao"] <= dh <= recebido_em:
            raise ValueError("Data do retorno incompatível.")
        resultado["cstat"] = cstat
        # Qualquer evento retornado necessita conciliação independente;
        # não adotar uma nota potencialmente cancelada.
        if ret.findall(C.NFE + "retCancNFe") or ret.findall(C.NFE + "procEventoNFe"):
            resultado["estado"] = "eventos_requerem_conciliacao"
            return resultado
        prots = ret.findall(C.NFE + "protNFe")
        if not prots:
            resultado["estado"] = ("nao_localizada" if op == "consulta" and cstat == 217
                                   else "sem_protocolo_conclusivo")
            return resultado
        prot = C._um(C._um(ret, "protNFe"), "infProt")
        if C._texto(prot, "tpAmb") != "2" or C._texto(prot, "chNFe") != dados["chave"]:
            raise ValueError("Protocolo de outro documento ou ambiente.")
        pcstat = int(C._texto(prot, "cStat"))
        resultado["cstat_protocolo"] = pcstat
        if pcstat not in (100, 150):
            resultado["estado"] = "protocolo_nao_autorizador"
            return resultado
        nfe = C._xml(xml, "NFe")
        digest = nfe.findtext(f"{C.DS}Signature/{C.DS}SignedInfo/{C.DS}Reference/{C.DS}DigestValue")
        if (cstat != (104 if op == "autorizacao" else pcstat) or not digest
                or C._texto(prot, "digVal") != digest or not C._texto(prot, "nProt").isdigit()
                or not dados["emissao"] <= datetime.fromisoformat(C._texto(prot, "dhRecbto")) <= recebido_em):
            raise ValueError("Protocolo incoerente com documento, status ou captura.")
        # Compare o protocolo inteiro (incluindo campos opcionais e
        # assinatura quando presente), sem aceitar número isolado. C14N
        # exclusivo elimina namespaces herdados do envelope.
        prot_bytes = etree.tostring(C._um(ret, "protNFe"), method="c14n", exclusive=True)
        resultado["protocolo_sha256"] = hashlib.sha256(prot_bytes).hexdigest()
        resultado["protocolo_em"] = datetime.fromisoformat(C._texto(prot, "dhRecbto")).astimezone(timezone.utc)
        resultado["estado"] = "protocolo_coerente"
    except (ValueError, TypeError, etree.LxmlError):
        # Não incluir dados, XML, conteúdo de fault ou motivo arbitrário em logs.
        resultado["estado"] = "resposta_incoerente"
    return resultado
