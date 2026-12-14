"""Repositório do emissor sobre o banco (implementa ``emissor.nfe.transmitter.Repositorio``).

Idempotência: ``fiscal_emitido`` é único por (empresa, documento, chave). ``gravar`` atualiza o registro da
chave; o XML autorizado, uma vez gravado, nunca é sobrescrito por um valor vazio.
"""

from __future__ import annotations

import datetime as dt

from mooduo import clock
from mooduo.orm import Filter

CAMPOS_XML = ("xml_assinado", "xml_autorizado")
CAMPOS_CANCELAMENTO = ("data_cancelamento", "data_cancelamento_origem")
FUSO_ABRASF = "America/Porto_Velho"     # WebISS (Vilhena) devolve DataHora sem fuso; o município é de Rondônia

# Onde o autorizador grava o instante do registro do evento, por documento (spec do Fiscal §4). O dhEvento do
# pedido é o relógio do emitente e NUNCA vale.
_CAMINHO_SEFAZ = ("//*[local-name()='retEvento' or local-name()='retEventoCTe' or local-name()='retEventoMDFe']"
                  "/*[local-name()='infEvento']/*[local-name()='dhRegEvento']")
_CAMINHO_NFSE = "//*[local-name()='infEvento']/*[local-name()='dhProc']"
_CAMINHO_ABRASF = ("//*[local-name()='RetCancelamento']/*[local-name()='NfseCancelamento']"
                   "/*[local-name()='Confirmacao']/*[local-name()='DataHora']")
CAMINHOS_INSTANTE = {"nfe": (_CAMINHO_SEFAZ,), "nfce": (_CAMINHO_SEFAZ,), "cte": (_CAMINHO_SEFAZ,),
                     "mdfe": (_CAMINHO_SEFAZ,), "nfse_nacional": (_CAMINHO_NFSE,),
                     "nfse_municipal": (_CAMINHO_ABRASF, _CAMINHO_NFSE)}


class InstanteSemFuso(ValueError):
    """O autorizador devolveu data e hora sem o TZD: nunca se supõe UTC (nem o fuso do servidor)."""


class XmlIlegivel(ValueError):
    """O XML do evento não pôde ser lido."""


def instante_cancelamento(documento: str, xml) -> dt.datetime | None:
    """Instante oficial do cancelamento no XML de retorno do autorizador, em UTC, ou ``None`` se o XML não o traz
    (só o pedido guardado, por exemplo).

    NF-e/NFC-e/CT-e/MDF-e: ``retEvento/infEvento/dhRegEvento``. NFS-e: ``evento/infEvento/dhProc``. ABRASF (WebISS):
    ``Confirmacao/DataHora``, a única sem fuso obrigatório (vale o de Rondônia). Sem TZD levanta
    :class:`InstanteSemFuso`; XML quebrado levanta :class:`XmlIlegivel`."""
    from zoneinfo import ZoneInfo

    from lxml import etree

    if not xml:
        return None
    bruto = xml.encode("utf-8") if isinstance(xml, str) else bytes(xml)
    try:
        raiz = etree.fromstring(bruto, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError as erro:
        raise XmlIlegivel(f"XML do evento ilegível: {erro}") from None
    for caminho in CAMINHOS_INSTANTE.get(documento, ()):
        achados = raiz.xpath(caminho)
        if not achados:
            continue
        texto = (achados[0].text or "").strip()
        try:
            valor = dt.datetime.fromisoformat(texto)
        except ValueError:
            raise XmlIlegivel(f"data e hora do evento inválida: {texto!r}") from None
        if valor.tzinfo is None:
            if caminho is not _CAMINHO_ABRASF:
                raise InstanteSemFuso(f"o autorizador devolveu {texto!r} sem fuso (TZD): a data não foi gravada")
            valor = valor.replace(tzinfo=ZoneInfo(FUSO_ABRASF))
        return valor.astimezone(dt.timezone.utc)
    return None


def _texto(v):
    return v.decode("utf-8") if isinstance(v, (bytes, bytearray)) else v


def data_de_xml(texto: str | None):
    """Data de emissão (AAAA-MM-DD) lida do XML já armazenado. Não regrava o XML."""
    if not texto:
        return None
    import re

    achado = re.search(r"<(?:\w+:)?(?:dhEmi|dEmi|dhEmissao|dCompet)>([^<]+)", texto)
    if not achado:
        return None
    s = achado.group(1).strip()[:10]
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s
    return None


class RepositorioBanco:
    def __init__(self, env, documento: str = "nfe", origem: tuple[str, str] | None = None):
        self.env = env
        self.documento = documento
        self.origem = origem            # (modelo, id) do registro que originou o documento, ex.: venda.pedido

    def _achar(self, chave: str):
        return self.env["fiscal.emitido"].search(
            Filter.and_(Filter.eq("documento", self.documento), Filter.eq("chave", chave)), limit=1)

    def buscar(self, chave: str) -> dict | None:
        rec = self._achar(chave)
        if not rec:
            return None
        r = dict(rec._records[0])
        for k in CAMPOS_XML:
            if r.get(k):
                r[k] = r[k].encode("utf-8")
        return r

    def gravar(self, chave: str, **campos) -> None:
        vals = {k: _texto(v) for k, v in campos.items()}
        vals["atualizado_em"] = clock.now()
        if self.origem:
            vals["origem_modelo"], vals["origem_id"] = self.origem
        rec = self._achar(chave)
        atual = dict(rec._records[0]) if rec else {}
        if not vals.get("data_documento") and not atual.get("data_documento"):
            bruto = vals.get("xml_autorizado") or vals.get("xml_assinado") or atual.get("xml_autorizado") or atual.get("xml_assinado")
            data = data_de_xml(bruto)
            if data:
                vals["data_documento"] = data
        if rec:
            for k in CAMPOS_XML:                      # nunca apaga o XML já guardado
                if not vals.get(k):
                    vals.pop(k, None)
            if atual.get("data_cancelamento"):        # a data do cancelamento, uma vez gravada, não muda (I4)
                for k in CAMPOS_CANCELAMENTO:
                    vals.pop(k, None)
            protegida = atual.get("situacao") in ("autorizada", "cancelada")
            if atual.get("situacao") == "contingencia" and vals.get("situacao") == "assinada":
                vals.pop("situacao", None)            # a contingência espera autorização, não volta a rascunho assinado
            elif protegida and vals.get("situacao") in ("assinada", "rejeitada", "contingencia"):
                vals.pop("situacao", None)            # não rebaixa um documento já autorizado
            rec.write(vals)
        else:
            self.env["fiscal.emitido"].create({"documento": self.documento, "chave": chave, "criado_em": clock.now(),
                                               **vals})

    def registrar_tentativa(self, chave: str, etapa: str, **campos) -> None:
        self.env["fiscal.tentativa"].create({
            "documento": self.documento, "chave": chave, "etapa": etapa, "momento": clock.now(),
            "cstat": campos.get("cstat"), "motivo": campos.get("motivo"), "http": campos.get("http")})

    def registrar_evento(self, chave: str, tp_evento: str, *, n_seq: int = 1, cstat=None, motivo=None, protocolo=None,
                         xml=None) -> None:
        self.env["fiscal.evento"].create({
            "documento": self.documento, "chave": chave, "tp_evento": tp_evento, "n_seq": n_seq, "cstat": cstat,
            "motivo": motivo, "protocolo": protocolo, "xml": _texto(xml), "momento": clock.now()})
