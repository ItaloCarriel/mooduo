"""Leitura da resposta do NFeDistribuicaoDFe / CTeDistribuicaoDFe.

Cada documento vem num ``<docZip>`` (gzip + base64). O atributo ``schema`` diz o que
há dentro: nota completa (``procNFe``), resumo (``resNFe``), evento ou resumo de evento.
Enquanto a empresa não manifesta "Ciência da Operação", a SEFAZ entrega só o resumo
das notas em que ela é destinatária (ver ``manifestacao.py``).
"""

from __future__ import annotations

import base64
import datetime as dt
import gzip
import hashlib
import re
from decimal import Decimal, InvalidOperation

from lxml import etree

SEM_DOCUMENTOS = 137        # nenhum documento localizado
COM_DOCUMENTOS = 138        # documento(s) localizado(s)
NSU_ACIMA_DO_MAXIMO = 589   # ultNSU maior que o maxNSU
CONSUMO_INDEVIDO = 656      # consultas demais: CNPJ bloqueado por 1 hora

TIPOS_POR_SCHEMA = {
    "procNFe": "nfe", "resNFe": "resumo_nfe", "procEventoNFe": "evento", "resEvento": "resumo_evento",
    "procCTe": "cte", "resCTe": "resumo_cte", "procEventoCTe": "evento_cte", "resEventoCTe": "resumo_evento_cte",
}
TIPOS_COMPLETOS = ("nfe", "cte")
TIPOS_RESUMO = ("resumo_nfe", "resumo_cte")


class ErroResposta(Exception):
    """Resposta que não é um retDistDFeInt legível."""


def limpar(bruto) -> bytes:
    """Tira a declaração XML de um texto já embutido em outro XML."""
    if isinstance(bruto, str):
        bruto = bruto.encode("utf-8")
    return re.sub(rb"^\s*<\?xml[^>]*\?>", b"", bruto).strip()


def primeiro(no, nome_local: str):
    # A SEFAZ não é consistente nos namespaces entre schemas e versões: procura por local-name.
    achados = no.xpath(f".//*[local-name()='{nome_local}']")
    return achados[0] if achados else None


def texto(no, nome_local: str, omissao: str = "") -> str:
    e = primeiro(no, nome_local)
    return omissao if e is None or e.text is None else e.text.strip()


def _data(valor: str):
    if not valor:
        return None
    t = valor.strip()
    try:
        d = dt.datetime.fromisoformat(t)
    except ValueError:
        d = None
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                d = dt.datetime.strptime(t[:19], fmt)
                break
            except ValueError:
                continue
    if d is not None and d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d


def _decimal(valor: str):
    try:
        return Decimal(valor).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError):
        return None


class Documento:
    """Um docZip já descomprimido e interpretado."""

    def __init__(self, nsu, schema: str, xml: bytes):
        self.nsu = str(nsu).zfill(15)
        self.schema = schema or ""
        self.xml = xml
        self.sha256 = hashlib.sha256(xml).hexdigest()
        self.tipo = TIPOS_POR_SCHEMA.get(self.schema.split("_")[0], "desconhecido")
        arvore = etree.fromstring(xml)
        self.chave = self._chave(arvore)
        self.cnpj_emitente = texto(arvore, "CNPJ") or texto(arvore, "CPF")
        self.nome_emitente = texto(arvore, "xNome")
        self.numero = texto(arvore, "nNF") or texto(arvore, "nCT")
        self.serie = texto(arvore, "serie")
        self.valor = _decimal(texto(arvore, "vNF")) if texto(arvore, "vNF") else _decimal(texto(arvore, "vTPrest"))
        self.tp_evento = texto(arvore, "tpEvento")
        self.n_seq_evento = texto(arvore, "nSeqEvento")
        self.descricao_evento = texto(arvore, "descEvento")
        self.situacao = texto(arvore, "cSitNFe")
        self.data = (_data(texto(arvore, "dhEmi")) or _data(texto(arvore, "dEmi"))
                     or _data(texto(arvore, "dhEvento")) or _data(texto(arvore, "dhRecbto")))

    @staticmethod
    def _chave(arvore) -> str:
        # Na nota completa a chave está no Id de infNFe/infCte ("NFe"+44 dígitos); no resumo e nos eventos, em chNFe/chCTe.
        chave = texto(arvore, "chNFe") or texto(arvore, "chCTe")
        if chave:
            return chave
        for nome in ("infNFe", "infCte", "infCTe", "infEvento"):
            e = primeiro(arvore, nome)
            if e is not None:
                achados = re.findall(r"\d{44}", e.get("Id") or "")
                if achados:
                    return achados[0]
        return ""

    @property
    def emitida_em(self) -> dt.datetime:
        return self.data or dt.datetime.now(dt.timezone.utc)

    def __repr__(self):
        return f"<Documento nsu={self.nsu} tipo={self.tipo} chave={self.chave or '-'}>"


class Retorno:
    """O retDistDFeInt inteiro."""

    def __init__(self, cstat, motivo, ult_nsu, max_nsu, documentos, brutos, ambiente):
        self.cstat, self.motivo = cstat, motivo
        self.ult_nsu, self.max_nsu = ult_nsu, max_nsu
        self.documentos = documentos   # os que deu para interpretar
        self.brutos = brutos           # (nsu, schema, bytes, erro) dos que falharam
        self.ambiente = ambiente

    @property
    def ha_mais(self) -> bool:
        try:
            return int(self.ult_nsu or 0) < int(self.max_nsu or 0)
        except ValueError:
            return False


def analisar(conteudo) -> Retorno:
    """SOAP cru → ``Retorno``. Levanta ``ErroResposta`` se não for interpretável."""
    try:
        envelope = etree.fromstring(limpar(conteudo))
    except etree.XMLSyntaxError as erro:
        raise ErroResposta(f"resposta não é XML válido: {erro}") from erro
    ret = primeiro(envelope, "retDistDFeInt")
    if ret is None:
        motivo = (texto(envelope, "Text") or texto(envelope, "faultstring")
                  or etree.tostring(envelope)[:400].decode("utf-8", "replace"))
        raise ErroResposta(f"resposta sem retDistDFeInt: {motivo}")
    documentos, brutos = [], []
    for dz in ret.xpath(".//*[local-name()='docZip']"):
        nsu, schema, conteudo_bruto = dz.get("NSU") or "0", dz.get("schema") or "", b""
        try:
            conteudo_bruto = gzip.decompress(base64.b64decode(dz.text or ""))
            documentos.append(Documento(nsu, schema, conteudo_bruto))
        except Exception as erro:  # noqa: BLE001
            # Um docZip estragado não pode travar o lote: o NSU avança e este fica registrado para reprocessar.
            brutos.append((nsu, schema, conteudo_bruto or (dz.text or "").encode(), str(erro)))
    return Retorno(int(texto(ret, "cStat", "0") or 0), texto(ret, "xMotivo"), texto(ret, "ultNSU", "0"),
                   texto(ret, "maxNSU", "0"), documentos, brutos, texto(ret, "tpAmb"))
