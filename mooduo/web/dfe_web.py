"""Notas recebidas (DF-e): lista de NF-e e CT-e baixadas da SEFAZ, busca, manifestação e XML.

Manifestar é um ato em nome da empresa, com efeito fiscal, e confirmar/desconhecer/"não realizada"
não se desfazem: a tela pede confirmação e diz isso com todas as letras.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .. import db
from ..addons.mooduo_dfe import servico as S
from ..addons.mooduo_dfe.models import TIPOS_DOCUMENTO
from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
from ..addons.mooduo_dfe.sefaz.manifestacao import IRREVERSIVEIS, TIPOS, ErroManifestacao
from ..orm import Filter
from .app import env_of, friendly_error, load_context, plural, render, toast

router = APIRouter()

ABAS = {
    "nfe": ("NF-e recebidas", ["nfe"]),
    "cte": ("CT-e tomados", ["cte"]),
    "resumos": ("Resumos e eventos", ["resumo_nfe", "evento", "resumo_evento", "resumo_cte", "evento_cte",
                                      "resumo_evento_cte", "desconhecido"]),
}
ROTULO_TIPO = dict(TIPOS_DOCUMENTO)
PAGINA = 100


@router.get("/dfe", response_class=HTMLResponse)
def lista(request: Request, aba: str = "nfe", q: str = "", offset: int = 0):
    ctx = load_context(request)
    aba = aba if aba in ABAS or aba == "erros" else "nfe"
    q = q.strip()
    with env_of(ctx) as env:
        ponteiros = list(env["dfe.ponteiro"].search(Filter.TRUE))
        contagens = {k: env["dfe.documento"].search_count(Filter.in_("tipo", t)) for k, (_r, t) in ABAS.items()}
        contagens["erros"] = env["dfe.erro"].search_count(Filter.eq("resolvido", False))
        if aba == "erros":
            linhas = list(env["dfe.erro"].search(Filter.eq("resolvido", False), limit=PAGINA, offset=offset))
            total, soma = contagens["erros"], None
        else:
            dom = Filter.in_("tipo", ABAS[aba][1])
            if q:
                dom = Filter.and_(dom, Filter.or_(Filter.ilike("chave", q), Filter.ilike("nome_emitente", q),
                                                  Filter.ilike("numero", q), Filter.ilike("cnpj_emitente", q)))
            total = env["dfe.documento"].search_count(dom)
            linhas = list(env["dfe.documento"].search(dom, limit=PAGINA, offset=offset))
            soma = sum((r.valor or 0 for r in env["dfe.documento"].search(dom, limit=100000)), 0)  # total do filtro
        cfg = S.configuracao(env)
    nomes = {c["id"]: c["nome"] for c in ctx["companies"]}
    return render(request, "dfe.html", ctx, aba=aba, abas=ABAS, contagens=contagens, linhas=linhas, total=total,
                  soma=soma, q=q, offset=offset, pagina=PAGINA, ponteiros=ponteiros, nomes=nomes,
                  tem_certificado=bool(cfg["cert_caminho"]), rotulo_tipo=ROTULO_TIPO, tipos_manifestacao=TIPOS,
                  irreversiveis=IRREVERSIVEIS, prazo_dias=S.PRAZO_MANIFESTACAO_DIAS, plural=plural)


@router.post("/dfe/buscar")
def buscar(request: Request):
    ctx = load_context(request)
    try:
        with db.init_pool().connection() as conn:
            resumos = S.executar(conn, empresas={ctx["company_id"]})
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse("/dfe", status_code=303)
    if not resumos:
        toast(request, "error", "Esta empresa ainda não tem certificado digital. Informe o arquivo em "
                                "Configurações › Notas recebidas.")
    elif any(r.erros for r in resumos):
        toast(request, "error", " · ".join(str(r) for r in resumos))
    else:
        novos = sum(r.novos for r in resumos)
        toast(request, "success", f"{plural(novos, 'documento novo', 'documentos novos')}. "
              + " · ".join(str(r.ignorada) for r in resumos if r.ignorada))
    return RedirectResponse("/dfe", status_code=303)


@router.post("/dfe/manifestar")
def manifestar(request: Request, ids: list[str] = Form(default=[]), tipo: str = Form("ciencia"),
               justificativa: str = Form("")):
    ctx = load_context(request)
    if tipo not in TIPOS or not ids:
        toast(request, "error", "Escolha as notas e o tipo de manifestação.")
        return RedirectResponse("/dfe", status_code=303)
    ok = falhas = 0
    ultimo = ""
    try:
        with env_of(ctx) as env:
            cfg, cnpj = S.configuracao(env), env.company.cnpj
        cert = S.carregar_certificado(cfg, cnpj)
        cid = ctx["company_id"]

        def abrir():
            return db.pooled_env(user_id=ctx["user"]["id"], company_id=cid, company_ids=[cid])

        with cert.sessao() as sessao:
            for rid in ids:
                try:
                    aceita, cstat, motivo = S.manifestar_documento(abrir, sessao, cert, uuid.UUID(rid), tipo,
                                                                   justificativa or None)
                except ErroManifestacao as erro:
                    falhas, ultimo = falhas + 1, str(erro)
                    continue
                ok, falhas = ok + bool(aceita), falhas + (not aceita)
                ultimo = "" if aceita else f"cStat {cstat}: {motivo}"
    except ErroCertificado as erro:
        toast(request, "error", str(erro))
        return RedirectResponse("/dfe", status_code=303)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse("/dfe", status_code=303)
    rotulo = TIPOS[tipo]["rotulo"]
    if falhas:
        toast(request, "error", f"{rotulo}: {ok} enviada(s), {falhas} não passou. {ultimo}")
    else:
        toast(request, "success", f"{rotulo} enviada para {plural(ok, 'nota', 'notas')}.")
    return RedirectResponse("/dfe", status_code=303)


@router.get("/dfe/{rid}/xml")
def baixar_xml(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        d = env["dfe.documento"].browse([rid])
        if not d:
            return Response("Documento não encontrado.", status_code=404)
        nome = f"{d.chave or d.nsu}{('-' + d.tp_evento) if d.tp_evento else ''}.xml"
        return Response(d.xml, media_type="application/xml",
                        headers={"Content-Disposition": f'attachment; filename="{nome}"'})
