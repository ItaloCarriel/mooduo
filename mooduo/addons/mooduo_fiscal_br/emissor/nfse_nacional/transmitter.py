"""Emissão, consulta e cancelamento da NFS-e Nacional (API REST Sefin Nacional, mTLS).

Fluxo de :func:`emitir` (síncrono):

    montar a DPS → assinar (XMLDSIG enveloped) → validar no XSD oficial → (já existe NFS-e para este Id de DPS?
    consulta ``/dps/{id}``) → compactar (GZip) + Base64 → ``POST /nfse {"dpsXmlGZipB64": ...}`` → 201: descompactar a
    NFS-e, validar no XSD e guardar; 4xx: ``ErroRejeicao`` com código e descrição devolvidos pelo ADN.

Caminhos e campos vêm do manual oficial do Emissor Público API e do swagger (confirmar com o swagger oficial, que
exige certificado). Produção só com URL conferida em ``config/autorizadores.yaml`` e ``permitir_producao=True``.
"""

from __future__ import annotations

import base64
import datetime as dt
import gzip
import json
import logging
from dataclasses import dataclass

from lxml import etree

from ..nucleo import assinatura, roteamento, xsd
from ..nucleo.erros import ErroConfiguracao, ErroFiscal, ErroRejeicao, ErroTransporte
from ..nucleo.matriz import pacote_vigente
from ..nucleo.transporte import ClienteRest
from . import builder

log = logging.getLogger("mooduo.fiscal")
NS = builder.NS
DOC = "nfse_nacional"


def compactar(xml: bytes) -> str:
    """XML -> GZip -> Base64 (o que vai em ``dpsXmlGZipB64``)."""
    return base64.b64encode(gzip.compress(xml)).decode("ascii")


def descompactar(b64: str) -> bytes:
    return gzip.decompress(base64.b64decode(b64))


@dataclass
class Resultado:
    id_dps: str
    chave_acesso: str
    situacao: str                 # autorizada
    xml_nfse: bytes
    adotado_da_consulta: bool = False
    tentativas_http: int = 1


def cliente_rest(sessao, ambiente: int, **kw) -> ClienteRest:
    return ClienteRest(sessao, roteamento.base_rest(DOC, ambiente).url, **kw)


def assinar_dps(dps_el, assinador: assinatura.Assinador, *, em: dt.date | None = None) -> None:
    p = pacote_vigente(DOC, em)
    inf = dps_el.find(f"{{{NS}}}infDPS")
    assinatura.assinar(dps_el, id_referencia=inf.get("Id"), assinador=assinador, algoritmo=p.algoritmo_assinatura)


def _erros(corpo: str) -> tuple[str, str, str]:
    """(código, descrição, detalhe) do primeiro erro do ADN; aceita ``erros`` (lista) ou ``erro`` (objeto)."""
    try:
        j = json.loads(corpo)
    except ValueError:
        return "HTTP", (corpo or "")[:300], corpo or ""
    lista = j.get("erros") or ([j["erro"]] if isinstance(j.get("erro"), dict) else []) or []
    if lista and isinstance(lista[0], dict):
        e = lista[0]
        return (str(e.get("codigo") or e.get("Codigo") or "?"), str(e.get("descricao") or e.get("Descricao") or ""),
                json.dumps(lista, ensure_ascii=False))
    return "?", str(j)[:300], corpo


def consultar_dps(rest: ClienteRest, id_dps: str) -> str | None:
    """Chave de acesso da NFS-e já emitida para este Id de DPS, ou ``None`` se não há."""
    try:
        status, corpo, _ = rest.get(f"/dps/{id_dps}")
    except ErroTransporte as erro:
        if erro.status == 404:
            return None
        raise
    return json.loads(corpo).get("chaveAcesso") if status == 200 else None


def consultar_nfse(rest: ClienteRest, chave: str) -> bytes:
    status, corpo, _ = rest.get(f"/nfse/{chave}")
    return descompactar(json.loads(corpo)["nfseXmlGZipB64"])


class NfseDivergente(ErroFiscal):
    """Já existe na Sefin uma NFS-e com o mesmo Id de DPS, mas com outro valor ou outro tomador: não é desta fatura."""
    codigo = "nfse_divergente"


def conferir_adotada(dps: builder.DPS, xml_nfse: bytes) -> list[str]:
    """Compara a NFS-e já existente (DPS embutida em ``infNFSe``) com a DPS que íamos enviar: valor e tomador.

    Devolve as divergências; lista vazia = é a mesma nota e pode ser adotada."""
    try:
        raiz = etree.fromstring(xml_nfse)
    except etree.XMLSyntaxError:
        return ["o XML devolvido pela consulta não pôde ser lido"]
    inf = raiz.find(f".//{{{NS}}}DPS/{{{NS}}}infDPS")
    if inf is None:
        return ["a NFS-e devolvida pela consulta não traz a DPS para conferir"]
    out = []
    v = inf.findtext(f"{{{NS}}}valores/{{{NS}}}vServPrest/{{{NS}}}vServ")
    esperado = builder.dinheiro(dps.servico.valor)
    try:
        igual = v is not None and builder.dinheiro(v) == esperado
    except ArithmeticError:
        igual = False
    if not igual:
        out.append(f"o valor do serviço é {v or 'vazio'} e o desta fatura é {esperado}")
    toma = inf.find(f"{{{NS}}}toma")
    doc_nota = ""
    if toma is not None:
        doc_nota = (toma.findtext(f"{{{NS}}}CNPJ") or toma.findtext(f"{{{NS}}}CPF") or "").strip()
    doc_aqui = dps.tomador.documento if dps.tomador else ""
    if doc_nota != doc_aqui:
        out.append(f"o tomador é {doc_nota or 'não identificado'} e o desta fatura é {doc_aqui or 'não identificado'}")
    return out


def emitir(dps: builder.DPS, assinador: assinatura.Assinador, rest: ClienteRest, repo, *,
           permitir_producao: bool = False, em: dt.date | None = None) -> Resultado:
    if dps.ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("emissão em PRODUÇÃO bloqueada: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    el, id_dps = builder.montar(dps)
    anterior = repo.buscar(id_dps)
    if anterior and anterior.get("situacao") == "autorizada":
        return Resultado(id_dps, anterior.get("chave_acesso", ""), "autorizada", anterior.get("xml_autorizado", b""),
                         adotado_da_consulta=True)
    assinar_dps(el, assinador, em=em)
    xsd.validar(el, DOC, "dps", em=em)                                  # sem rede se o XSD recusar
    xml = etree.tostring(el, xml_declaration=False, encoding="UTF-8")
    repo.gravar(id_dps, situacao="assinada", xml_assinado=xml, ambiente=dps.ambiente, numero=dps.numero,
                serie=dps.serie)

    try:
        chave = consultar_dps(rest, id_dps)                             # idempotência: já existe NFS-e para este Id?
    except ErroTransporte as erro:                                      # servidor recusou antes de olhar a nota (ex.: 403)
        repo.registrar_tentativa(id_dps, "consulta", cstat=None, motivo=f"HTTP {erro.status or '?'}: {str(erro)[:300]}", http=1)
        raise
    adotado = chave is not None
    tentativas = 1
    if chave:
        xml_nfse = consultar_nfse(rest, chave)
        divergencias = conferir_adotada(dps, xml_nfse)
        if divergencias:                                                # outra nota com o mesmo Id: não adota
            motivo = ("Já existe na NFS-e Nacional uma nota com este número de DPS "
                      f"({dps.serie}/{dps.numero}, chave {chave}), mas " + "; ".join(divergencias)
                      + ". A nota não foi adotada. Confira no Portal Nacional antes de emitir de novo.")
            repo.registrar_tentativa(id_dps, "consulta", cstat=None, motivo=motivo[:500], http=1)
            repo.gravar(id_dps, situacao="rejeitada", motivo=motivo[:500])
            raise NfseDivergente(motivo)
    else:
        status, corpo, tentativas = rest.post_json("/nfse", {"dpsXmlGZipB64": compactar(xml)})
        if status != 201:
            codigo, descricao, detalhe = _erros(corpo)
            repo.registrar_tentativa(id_dps, "emissao", cstat=None, motivo=f"{codigo}: {descricao}"[:500], http=tentativas)
            repo.gravar(id_dps, situacao="rejeitada", motivo=f"{codigo}: {descricao}"[:500])
            raise ErroRejeicao(codigo, descricao, detalhe)
        j = json.loads(corpo)
        chave = j["chaveAcesso"]
        xml_nfse = descompactar(j["nfseXmlGZipB64"])
    repo.registrar_tentativa(id_dps, "emissao", motivo="NFS-e gerada", http=tentativas)
    xsd.validar(etree.fromstring(xml_nfse), DOC, "nfse", em=em)           # o que voltou também passa no XSD oficial
    repo.gravar(id_dps, situacao="autorizada", chave_acesso=chave, xml_autorizado=xml_nfse, motivo="NFS-e gerada")
    return Resultado(id_dps, chave, "autorizada", xml_nfse, adotado, tentativas)


# --------------------------------------------------------------------------- cancelamento (evento 101101)
def _xdesc_cancelamento(pasta) -> str:
    X = "{http://www.w3.org/2001/XMLSchema}"
    for f in sorted(pasta.glob("tiposEventos_*.xsd")):
        for e in etree.parse(str(f)).iter(X + "complexType"):
            if e.get("name") == "TE101101":
                v = [x.get("value") for x in e.iter(X + "enumeration")]
                if v:
                    return v[0]
    raise ErroConfiguracao("não achei o texto de xDesc do evento 101101 no XSD oficial")


def montar_cancelamento(ambiente: int, cnpj: str, chave: str, cod_motivo: str, motivo: str, *, em=None):
    if cod_motivo not in ("1", "2", "9"):
        raise ValueError("cMotivo do cancelamento: 1, 2 ou 9")
    motivo = motivo.strip()
    if not 15 <= len(motivo) <= 255:
        raise ValueError("o motivo do cancelamento precisa ter de 15 a 255 caracteres")
    p = pacote_vigente(DOC, em)
    ped = etree.Element(f"{{{NS}}}pedRegEvento", nsmap={None: NS}, versao="1.01")
    ident = f"PRE{chave}101101"
    inf = builder._el(ped, "infPedReg", Id=ident)
    builder._el(inf, "tpAmb", ambiente)
    builder._el(inf, "verAplic", "mooduo-1.0")
    builder._el(inf, "dhEvento", dt.datetime.now().astimezone().replace(microsecond=0).isoformat())
    builder._el(inf, "CNPJAutor" if len(cnpj) == 14 else "CPFAutor", cnpj)
    builder._el(inf, "chNFSe", chave)
    e = builder._el(inf, "e101101")
    builder._el(e, "xDesc", _xdesc_cancelamento(p.pasta))
    builder._el(e, "cMotivo", cod_motivo)
    builder._el(e, "xMotivo", motivo)
    return ped, ident


def cancelar(assinador, rest: ClienteRest, *, ambiente: int, cnpj: str, chave: str, cod_motivo: str, motivo: str,
             confirmado: bool = False, em=None) -> bytes:
    """Cancela a NFS-e (evento 101101). Irreversível: exige ``confirmado=True``."""
    if not confirmado:
        raise ErroConfiguracao("cancelamento é irreversível: passe confirmado=True após a decisão do responsável.")
    ped, ident = montar_cancelamento(ambiente, cnpj, chave, cod_motivo, motivo, em=em)
    p = pacote_vigente(DOC, em)
    assinatura.assinar(ped, id_referencia=ident, assinador=assinador, algoritmo=p.algoritmo_assinatura)
    xsd.validar(ped, DOC, "evento", em=em)
    xml = etree.tostring(ped)
    status, corpo, _ = rest.post_json(f"/nfse/{chave}/eventos", {"pedidoRegistroEventoXmlGZipB64": compactar(xml)})
    if status != 201:
        codigo, descricao, detalhe = _erros(corpo)
        raise ErroRejeicao(codigo, descricao, detalhe)
    return descompactar(json.loads(corpo)["eventoXmlGZipB64"])
