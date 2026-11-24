"""Junta o que já está no nó para o mês: emitido, entrada e DF-e. A mesma chave entra uma vez."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from mooduo.orm import Filter

from mooduo.addons.mooduo_fiscal_br.repositorio import data_de_xml

from .documento import Documento, ler_cte, ler_nfe, ler_nfse

SITUACOES = ("autorizada", "cancelada", "denegada")
_DIA = timedelta(days=1)


def _quando(valor) -> date | None:
    if valor is None or valor == "":
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor)[:10]
    if len(texto) == 10 and texto[4] == "-":
        return date.fromisoformat(texto)
    return None


def preencher_datas(env) -> int:
    """Grava data_documento nos emitidos que ainda estão sem ela, lendo o XML. O XML não é reescrito."""
    n = 0
    for rec in env["fiscal.emitido"].search(Filter.is_null("data_documento"), limit=5000):
        data = data_de_xml(rec.xml_autorizado or rec.xml_assinado)
        if data:
            rec.write({"data_documento": data})
            n += 1
    return n


def _no_mes(docs: list[Documento], ini: date, fim: date) -> list[Documento]:
    return [d for d in docs if d is not None and ini <= d.data <= fim]


def coletar(env, ini: date, fim: date) -> tuple[list[Documento], list[str]]:
    preencher_datas(env)
    avisos: list[str] = []
    por_chave: dict[str, Documento] = {}
    borda_ini = datetime.combine(ini - _DIA, time.min)
    borda_fim = datetime.combine(fim + _DIA, time.max)

    for rec in env["fiscal.emitido"].search(Filter.and_(
            Filter.in_("documento", ["nfe", "nfce", "cte", "nfse_nacional"]),
            Filter.in_("situacao", list(SITUACOES))), limit=5000):
        dia = _quando(rec.data_documento)
        if dia is None or not (ini <= dia <= fim):
            continue
        xml = rec.xml_autorizado or rec.xml_assinado or ""
        mov = rec.origem_id if rec.origem_modelo == "fin.movimento" else None
        if rec.documento in ("nfe", "nfce"):
            doc = ler_nfe(xml, situacao=rec.situacao, ind_emit="0", movimento_id=mov)
        elif rec.documento == "cte":
            doc = ler_cte(xml, situacao=rec.situacao, ind_emit="0", movimento_id=mov)
        else:
            doc = ler_nfse(xml, situacao=rec.situacao, movimento_id=mov)
        if doc is None:
            avisos.append(f"{rec.chave}: XML do emitido não pôde ser lido e ficou de fora.")
            continue
        if not doc.chave:
            doc.chave = rec.chave
        if rec.situacao == "cancelada" and rec.documento == "nfce":
            avisos.append(f"NFC-e cancelada {doc.chave}.")
        por_chave[doc.chave] = doc

    if "entrada.nota" in env:
        for nota in env["entrada.nota"].search(Filter.and_(
                Filter.ge("emissao", borda_ini), Filter.le("emissao", borda_fim)), limit=5000):
            if nota.estado == "rascunho" or nota.chave in por_chave or not nota.xml:
                continue
            if not (ini <= (_quando(nota.emissao) or date.min) <= fim):
                continue
            doc = ler_nfe(nota.xml, situacao="autorizada", ind_emit="1", movimento_id=nota.movimento_id)
            if doc is None:
                avisos.append(f"Entrada {nota.chave}: XML não pôde ser lido.")
                continue
            doc.chave = doc.chave or nota.chave
            por_chave[doc.chave] = doc

    if "dfe.documento" in env:
        for rec in env["dfe.documento"].search(Filter.and_(
                Filter.in_("tipo", ["nfe", "cte"]),
                Filter.ge("data_documento", borda_ini), Filter.le("data_documento", borda_fim)), limit=5000):
            if rec.chave in por_chave:
                continue
            xml = rec.xml or ""
            if rec.tipo.startswith("resumo") or "<resNFe" in xml or "<resCTe" in xml:
                avisos.append(f"{rec.chave}: só há resumo, sem o XML completo.")
                continue
            if not (ini <= (_quando(rec.data_documento) or date.min) <= fim):
                continue
            doc = ler_cte(xml, situacao="autorizada", ind_emit="1") if rec.tipo == "cte" else ler_nfe(
                xml, situacao="autorizada", ind_emit="1")
            if doc is None:
                avisos.append(f"DF-e {rec.chave}: XML não pôde ser lido.")
                continue
            doc.chave = doc.chave or rec.chave
            por_chave[doc.chave] = doc

    docs = sorted(por_chave.values(), key=lambda d: (d.data, d.modelo, d.numero or "", d.chave))
    return docs, avisos
