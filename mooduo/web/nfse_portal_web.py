"""NFS-e emitida no Portal Nacional: buscar no ADN, ver e ligar a uma fatura (consulta; o Mooduo não emite aqui)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import Filter
from .app import env_of, load_context, render, toast
from .custo_fiscal_emitidos_lab import revisao_fiscal

router = APIRouter(dependencies=[Depends(revisao_fiscal)])


def _linhas(env) -> list[dict]:
    from ..addons.mooduo_fiscal_br.nfse_distribuicao import ler_nfse

    saida = []
    for rec in env["fiscal.emitido"].search(Filter.and_(
            Filter.eq("documento", "nfse_nacional"), Filter.in_("situacao", ["autorizada", "cancelada"])),
            order="criado_em desc", limit=100):
        dados = ler_nfse(rec.xml_autorizado.encode("utf-8")) if rec.xml_autorizado else {}
        mov = env["fin.movimento"].browse([rec.origem_id]) if rec.origem_modelo == "fin.movimento" and rec.origem_id else None
        saida.append({"id": rec.id, "chave": rec.chave, "numero": rec.numero, "situacao": rec.situacao,
                      "ambiente": rec.ambiente, "data": rec.data_documento, "tomador": dados.get("tomador_nome") or "",
                      "valor": dados.get("valor") or "", "fatura": (mov.nome or str(mov.id)[:8]) if mov else "",
                      "fatura_id": mov.id if mov else None, "pendente": mov is None and rec.situacao == "autorizada"})
    return saida


@router.get("/fiscal/nfse-portal", response_class=HTMLResponse)
def nfse_portal(request: Request, vincular: uuid.UUID | None = None):
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_fiscal_br.nfse_distribuicao import candidatas, ultimo_nsu

    ctx = load_context(request)
    unica = len(ctx["company_ids"]) == 1 and ctx["company_id"] is not None
    with env_of(ctx) as env:
        amb = fiscal.ambiente_configurado(env) if unica else None
        return render(request, "nfse_portal.html", ctx, linhas=_linhas(env) if unica else [], unica=unica,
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
