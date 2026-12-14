"""Data do cancelamento dos documentos fiscais (etapa 6a do plano contábil; spec do Fiscal ``spec-data-cancelamento``).

Regras:

- ``data_cancelamento`` é o INSTANTE oficial (``dhRegEvento``/``dhProc``), gravado no mesmo ``write`` que põe
  ``situacao = 'cancelada'``, com a origem: ``retorno`` (lido do XML do autorizador), ``estimada`` (relógio do sistema
  quando o evento existe mas o retorno não traz a data: duplicidade 573/580, retorno sem ``dhRegEvento``) ou ``local``
  (contingência baixada sem evento fiscal).
- Uma vez gravada, não muda (nem um segundo evento, nem o ADN depois, nem o ``gravar``).
- O ``protocolo`` do documento continua o da AUTORIZAÇÃO; o nProt do evento fica em ``fiscal_evento.protocolo``.
- A data contábil é ``clock.local(data_cancelamento, env da empresa do documento).date()``, nunca ``[:10]``.
- ``110112`` só é cancelamento na NFC-e (substituição); no MDF-e é encerramento e nunca preenche a data.
"""

from __future__ import annotations

import datetime as dt

from mooduo import clock
from mooduo.orm import Filter

# Eventos que cancelam, por documento (spec §6). Filtro SEMPRE por documento: 110112 do MDF-e é encerramento.
EVENTOS_CANCELAMENTO = {
    "nfe": ("110111",),
    "nfce": ("110111", "110112"),
    "cte": ("110111",),
    "mdfe": ("110111",),
    "nfse_nacional": ("101101", "105102", "105104", "CANCELAMENTO"),
    "nfse_municipal": ("abrasf_cancelamento", "101101"),
}
CSTAT_CANCELAMENTO = {135, 155}          # 135 homologado; 155 homologado fora do prazo (o 151 é só a consulta)
CSTAT_FORA_DO_PRAZO = {151, 155}


class AntesDaEmissao(ValueError):
    """O instante do cancelamento é anterior ao da emissão (I3): dado incoerente, nada é gravado."""


def instante_emissao(xml: str | None) -> dt.datetime | None:
    """``dhEmi``/``dhProc`` do XML autorizado, com fuso; ``None`` se não houver (ou vier sem TZD)."""
    import re

    if not xml:
        return None
    # dhEmi primeiro: o dhProc do protocolo (CT-e/MDF-e) é o recebimento pelo autorizador, não a emissão
    achado = (re.search(r"<(?:\w+:)?dhEmi>([^<]+)<", xml) or re.search(r"<(?:\w+:)?dhProc>([^<]+)<", xml))
    if not achado:
        return None
    try:
        valor = dt.datetime.fromisoformat(achado.group(1).strip())
    except ValueError:
        return None
    return valor if valor.tzinfo is not None else None


def campos(doc, instante: dt.datetime | None, origem: str) -> dict:
    """Os campos de data do cancelamento a juntar no ``write`` que marca a nota como cancelada.

    Vazio se o documento já tem a data (I4). ``instante`` sem fuso é recusado, e anterior à emissão também (I3)."""
    if getattr(doc, "data_cancelamento", None):
        return {}
    quando = instante or clock.now()
    if quando.tzinfo is None:
        raise ValueError("instante do cancelamento sem fuso")
    emissao = instante_emissao(getattr(doc, "xml_autorizado", None))
    if instante is not None and emissao is not None and quando < emissao:
        raise AntesDaEmissao(f"cancelamento em {quando.isoformat()} antes da emissão em {emissao.isoformat()}")
    return {"data_cancelamento": quando.astimezone(dt.timezone.utc), "data_cancelamento_origem": origem}


def _env_do_doc(env, doc):
    cid = getattr(doc, "company_id", None)
    if cid and cid != env.company_id:
        return env.with_company(cid)
    return env


def data_local(env, doc) -> dt.date | None:
    """Data do cancelamento no fuso da empresa do documento (a data contábil do estorno). ``None`` sem a data."""
    valor = getattr(doc, "data_cancelamento", None)
    if not valor:
        return None
    if isinstance(valor, str):
        valor = dt.datetime.fromisoformat(valor)
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=dt.timezone.utc)
    return clock.local(valor, _env_do_doc(env, doc)).date()


def competencia_posterior(env, doc) -> bool:
    """Cancelada num mês posterior ao da emissão (no fuso da empresa). Derivado, sem coluna (spec §5)."""
    local = data_local(env, doc)
    emissao = getattr(doc, "data_documento", None)
    if local is None or not emissao:
        return False
    if isinstance(emissao, str):
        emissao = dt.date.fromisoformat(emissao[:10])
    return (local.year, local.month) > (emissao.year, emissao.month)


def fora_do_prazo(env, doc) -> bool:
    """O evento de cancelamento voltou com cStat 155 (homologado fora do prazo) — fato do autorizador."""
    if "fiscal.evento" not in env or not getattr(doc, "chave", None):
        return False
    tipos = EVENTOS_CANCELAMENTO.get(doc.documento or "", ())
    chaves = [c for c in (doc.chave, getattr(doc, "chave_acesso", None)) if c]
    evs = _env_do_doc(env, doc)["fiscal.evento"].search(Filter.and_(
        Filter.eq("documento", doc.documento), Filter.in_("chave", chaves), Filter.in_("tp_evento", list(tipos))),
        limit=20)
    return any(int(e.cstat or 0) in CSTAT_FORA_DO_PRAZO for e in evs)
