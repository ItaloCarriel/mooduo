"""NFS-e emitida no Portal Nacional: buscar no ADN, ver e ligar a uma fatura (consulta; o Mooduo não emite aqui)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import Filter
from . import lista_busca as LB
from .app import env_of, load_context, render, toast

router = APIRouter()


FILTROS_NFSE = {"sem_fatura": "Sem fatura", "autorizada": "Autorizadas", "cancelada": "Canceladas"}
OPCOES_NFSE = [("sem_fatura", "fatura", "Sem fatura"), ("autorizada", "situacao", "Autorizadas"),
               ("cancelada", "situacao", "Canceladas")]


def _dominio(q: str = "", f: list[str] | None = None):
    """Busca da lista: número (só dígitos) ou chave; filtros de situação e "sem fatura" (autorizada sem fatura ligada)."""
    f = [x for x in (f or []) if x in FILTROS_NFSE]
    situacoes = [s for s in ("autorizada", "cancelada") if s in f] or ["autorizada", "cancelada"]
    conds = [Filter.eq("documento", "nfse_nacional")]
    if "sem_fatura" in f:
        situacoes = [s for s in situacoes if s == "autorizada"]
        conds.append(Filter.or_(Filter.is_null("origem_id"), Filter.is_null("origem_modelo"),
                                Filter.ne("origem_modelo", "fin.movimento")))
    conds.append(Filter.in_("situacao", situacoes or ["-"]))
    q = (q or "").strip()
    if q:
        texto = Filter.or_(Filter.ilike("chave", q), Filter.ilike("chave_acesso", q))
        conds.append(Filter.or_(Filter.eq("numero", int(q)), texto) if q.isdigit() and len(q) < 10 else texto)
    return Filter.and_(*conds)


def _linhas(env, q: str = "", f: list[str] | None = None, offset: int = 0,
            limite: int = LB.PAGINA) -> tuple[list[dict], int, int]:
    """Uma página da lista (80 por vez, do banco): (linhas, offset, total)."""
    from ..addons.mooduo_fiscal_br.nfse_distribuicao import ler_nfse

    dominio = _dominio(q, f)
    total = env["fiscal.emitido"].search_count(dominio)
    offset = LB.limite_offset(offset, total, limite)
    saida = []
    for rec in env["fiscal.emitido"].search(dominio, order="criado_em desc", limit=limite, offset=offset):
        dados = ler_nfse(rec.xml_autorizado.encode("utf-8")) if rec.xml_autorizado else {}
        mov = env["fin.movimento"].browse([rec.origem_id]) if rec.origem_modelo == "fin.movimento" and rec.origem_id else None
        saida.append({"id": rec.id, "chave": rec.chave, "numero": rec.numero, "situacao": rec.situacao,
                      "ambiente": rec.ambiente, "data": rec.data_documento, "tomador": dados.get("tomador_nome") or "",
                      "valor": dados.get("valor") or "", "fatura": (mov.nome or str(mov.id)[:8]) if mov else "",
                      "fatura_id": mov.id if mov else None, "pendente": mov is None and rec.situacao == "autorizada"})
    return saida, offset, total


@router.get("/fiscal/nfse-portal", response_class=HTMLResponse)
def nfse_portal(request: Request, vincular: uuid.UUID | None = None, q: str = "",
                f: list[str] = Query(default=[]), offset: int = 0):
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_fiscal_br.nfse_distribuicao import candidatas, ultimo_nsu

    ctx = load_context(request)
    unica = len(ctx["company_ids"]) == 1 and ctx["company_id"] is not None
    f = [x for x in f if x in FILTROS_NFSE]
    with env_of(ctx) as env:
        amb = fiscal.ambiente_configurado(env) if unica else None
        linhas, offset, total = _linhas(env, q, f, offset) if unica else ([], 0, 0)
        return render(request, "nfse_portal.html", ctx, linhas=linhas, unica=unica, q=q, selected=f,
                      offset=offset, limit=LB.PAGINA, total=total, filter_options=OPCOES_NFSE,
                      facets=LB.facetas(request, q, FILTROS_NFSE, f),
                      ambiente=amb, nsu=ultimo_nsu(env, amb) if amb else 0,
                      escolha=vincular, candidatas=candidatas(env, vincular) if vincular else [])


@router.post("/fiscal/nfse-portal/buscar")
def nfse_portal_buscar(request: Request):
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
    from ..addons.mooduo_fiscal_br.nfse_distribuicao import NfseDistribuicaoErro, importar

    ctx = load_context(request)
    if len(ctx["company_ids"]) != 1 or ctx["company_id"] is None:
        toast(request, "warning", "Escolha uma empresa: a busca é feita com o certificado de uma empresa só.")
        return RedirectResponse("/fiscal/nfse-portal", status_code=303)
    try:
        with env_of(ctx) as env:
            r = importar(env)
    except (NfseDistribuicaoErro, ErroFiscal, ErroCertificado) as exc:
        toast(request, "error", f"Não foi possível buscar no Portal: {getattr(exc, 'motivo', None) or exc}")
        return RedirectResponse("/fiscal/nfse-portal", status_code=303)
    partes = [f"{r.importadas} nova(s)", f"{r.ja_existiam} já estavam", f"{r.canceladas} cancelamento(s)"]
    if r.como_tomador:
        partes.append(f"{r.como_tomador} em que a empresa é tomadora (ignoradas)")
    aviso = (" " + " ".join(r.avisos)) if r.avisos else ""
    toast(request, "success" if (r.importadas or r.canceladas) else "info",
          "Busca no Portal: " + ", ".join(partes) + f". Último NSU: {r.ultimo_nsu}." + aviso)
    return RedirectResponse("/fiscal/nfse-portal", status_code=303)


@router.post("/fiscal/nfse-portal/{rid}/vincular")
def nfse_portal_vincular(request: Request, rid: uuid.UUID, fatura_id: uuid.UUID = Form(...)):
    from ..addons.mooduo_fiscal_br.nfse_distribuicao import NfseDistribuicaoErro, vincular

    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            vincular(env, rid, fatura_id)
    except NfseDistribuicaoErro as exc:
        toast(request, "error", str(exc))
        return RedirectResponse(f"/fiscal/nfse-portal?vincular={rid}", status_code=303)
    toast(request, "success", "NFS-e ligada à fatura.")
    return RedirectResponse("/fiscal/nfse-portal", status_code=303)
