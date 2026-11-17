"""Notas recebidas (DF-e): lista de NF-e e CT-e baixadas da SEFAZ e a ficha completa de cada documento.

A manifestação do destinatário fica dentro da ficha da nota. É um ato em nome da empresa, com efeito
fiscal, e confirmar/desconhecer/"não realizada" não se desfazem: a tela pede confirmação e diz isso.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .. import db
from ..addons.mooduo_dfe import impressao, leitura, servico as S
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


SITUACAO_RESUMO = {"1": ("Autorizada", "ok"), "2": ("Denegada", "err"), "3": ("Cancelada", "err")}


def _situacao_lista(d) -> tuple[str, str]:
    """Situação fiscal para a lista, sem abrir o XML: resumo traz cSitNFe; nota completa é, por definição, autorizada."""
    if d.tipo in ("nfe", "cte"):
        return SITUACAO_RESUMO.get(d.situacao or "1", ("Autorizada", "ok"))
    if d.tipo == "resumo_nfe":
        return SITUACAO_RESUMO.get(d.situacao or "", ("", ""))
    return ("", "")


@router.get("/dfe", response_class=HTMLResponse)
def lista(request: Request, aba: str = "nfe", q: str = "", offset: int = 0):
    ctx = load_context(request)
    aba = aba if aba in ABAS or aba == "erros" else "nfe"
    q = q.strip()
    with env_of(ctx) as env:
        ponteiros = list(env["dfe.ponteiro"].search(Filter.TRUE))
        total_erros = env["dfe.erro"].search_count(Filter.eq("resolvido", False))
        if aba == "erros":
            linhas = list(env["dfe.erro"].search(Filter.eq("resolvido", False), limit=PAGINA, offset=offset))
            total, soma = total_erros, None
        else:
            dom = Filter.in_("tipo", ABAS[aba][1])
            if q:
                dom = Filter.and_(dom, Filter.or_(Filter.ilike("chave", q), Filter.ilike("nome_emitente", q),
                                                  Filter.ilike("numero", q), Filter.ilike("cnpj_emitente", q)))
            total = env["dfe.documento"].search_count(dom)
            linhas = list(env["dfe.documento"].search(dom, limit=PAGINA, offset=offset))
            soma = sum((r.valor or 0 for r in env["dfe.documento"].search(dom, limit=100000)), 0)  # total do filtro
    nomes = {c["id"]: c["nome"] for c in ctx["companies"]}
    situacoes = {d.id: _situacao_lista(d) for d in linhas} if aba != "erros" else {}
    return render(request, "dfe.html", ctx, aba=aba, abas=ABAS, linhas=linhas, total=total,
                  soma=soma, situacoes=situacoes, q=q, offset=offset, pagina=PAGINA, ponteiros=ponteiros, nomes=nomes,
                  rotulo_tipo=ROTULO_TIPO,
                  tipos_manifestacao=TIPOS, plural=plural)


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
        toast(request, "error", "Esta empresa ainda não tem certificado digital. Envie o arquivo .pfx na aba "
                                "Certificado digital do cadastro da empresa.")
    elif any(r.erros for r in resumos):
        toast(request, "error", " · ".join(str(r) for r in resumos))
    else:
        novos = sum(r.novos for r in resumos)
        toast(request, "success", f"{plural(novos, 'documento novo', 'documentos novos')}. "
              + " · ".join(str(r.ignorada) for r in resumos if r.ignorada))
    return RedirectResponse("/dfe", status_code=303)


def _manifestar_um(ctx: dict, rid: uuid.UUID, tipo: str, justificativa: str | None):
    """Manifesta a nota ``rid``. Devolve ``(aceita, cstat, motivo, xml_completo_baixado)``."""
    with env_of(ctx) as env:
        cert = S.carregar_certificado(env)
    cid = ctx["company_id"]

    def abrir():
        return db.pooled_env(user_id=ctx["user"]["id"], company_id=cid, company_ids=[cid])

    with cert.sessao() as sessao:
        aceita, cstat, motivo = S.manifestar_documento(abrir, sessao, cert, rid, tipo, justificativa)
        baixou = 0
        if aceita:   # o XML completo costuma estar disponível logo após a ciência: pede por chave sem esperar o NSU
            with abrir() as env:
                chave = env["dfe.documento"].browse([rid]).chave
            baixou = S.buscar_chave(abrir, sessao, "nfe", chave)
    return aceita, cstat, motivo, baixou


@router.post("/dfe/{rid}/manifestar")
def manifestar(request: Request, rid: uuid.UUID, tipo: str = Form("ciencia"), justificativa: str = Form("")):
    ctx = load_context(request)
    destino = RedirectResponse(f"/dfe/{rid}", status_code=303)
    if tipo not in TIPOS:
        toast(request, "error", "Escolha o tipo de manifestação.")
        return destino
    try:
        aceita, cstat, motivo, baixou = _manifestar_um(ctx, rid, tipo, (justificativa.strip() or None) if tipo == "nao_realizada" else None)
    except (ErroCertificado, ErroManifestacao) as erro:
        toast(request, "error", str(erro))
        return destino
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return destino
    rotulo = TIPOS[tipo]["rotulo"]
    if not aceita:
        toast(request, "error", f"A SEFAZ não aceitou a {rotulo} (cStat {cstat}): {motivo}")
    elif baixou:
        toast(request, "success", f"{rotulo} registrada. O XML completo e o DANFE já estão na nota.")
    else:
        toast(request, "success", f"{rotulo} registrada. O XML completo chega na próxima busca na SEFAZ.")
    return destino


SITUACAO_POR_CSTAT = {"100": ("Autorizada", "ok"), "150": ("Autorizada", "ok"), "101": ("Cancelada", "err"),
                      "151": ("Cancelada", "err"), "155": ("Cancelada", "err"), "110": ("Denegada", "err"),
                      "301": ("Denegada", "err"), "302": ("Denegada", "err")}
TONS = {"Autorizada": "ok", "Cancelada": "err", "Denegada": "err"}


def _historico(doc, erros) -> list[dict]:
    """Linha do tempo da nota (como o histórico do Odoo): baixa, PDF, manifestação e erros."""
    h = []
    if doc.baixado_em:
        h.append({"title": "Documento baixado da SEFAZ", "when": doc.baixado_em, "action": "criado",
                  "changes": [{"label": "NSU", "old": "—", "new": doc.nsu}]})
    if doc.pdf_em:
        h.append({"title": "PDF do DANFE anexado" if doc.servico == "nfe" else "PDF do DACTE anexado",
                  "when": doc.pdf_em, "action": "alterado", "changes": []})
    if doc.manifestado_em and doc.manifestacao in TIPOS:
        h.append({"title": f"Manifestação: {TIPOS[doc.manifestacao]['rotulo']}", "when": doc.manifestado_em,
                  "action": "alterado", "changes": [{"label": "Manifestação", "old": "Ainda não manifestada",
                                                      "new": TIPOS[doc.manifestacao]["rotulo"]}]})
    for e in erros:
        h.append({"title": f"Erro ({e.etapa})", "when": e.momento, "action": "arquivado", "changes": [],
                  "texto": e.mensagem})
    return sorted(h, key=lambda m: m["when"].timestamp() if m["when"] else 0, reverse=True)


@router.get("/dfe/{rid}", response_class=HTMLResponse)
def ficha(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        doc = env["dfe.documento"].browse([rid])
        if not doc:
            toast(request, "error", "Documento não encontrado.")
            return RedirectResponse("/dfe", status_code=303)
        outros = [o for o in env["dfe.documento"].search(Filter.eq("chave", doc.chave), limit=20)
                  if o.id != doc.id] if doc.chave else []
        completo = doc.tipo in ("nfe", "cte")
        dados = leitura.ler(doc.xml) if completo else {}
        resumo = leitura.ler_resumo(doc.xml) if doc.tipo == "resumo_nfe" else {}
        manifestacao = next((x.manifestacao for x in [doc, *outros] if x.manifestacao), None)
        nota_completa = doc if completo else next((o for o in outros if o.tipo in ("nfe", "cte")), None)
        reg = {k: getattr(doc, k) for k in ("id", "tipo", "servico", "chave", "nsu", "numero", "serie", "nome_emitente",
                                            "cnpj_emitente", "valor", "data_documento", "situacao", "baixado_em",
                                            "manifestado_em", "company_id", "pdf_em")}
        reg["tem_pdf"] = bool(doc.pdf)
        reg["xml_kb"] = max(1, len(doc.xml.encode("utf-8")) // 1024)
        reg["completa_id"] = nota_completa.id if nota_completa and nota_completa.id != doc.id else None
        reg["manifestacao"] = manifestacao
        erros = list(env["dfe.erro"].search(Filter.and_(Filter.eq("chave", doc.chave), Filter.eq("etapa", "manifestacao")),
                                            limit=10)) if doc.chave else []
        log = _historico(doc, erros)
        aba = next((k for k, (_r, t) in ABAS.items() if doc.tipo in t), "nfe")
        ids = env["dfe.documento"].search(Filter.in_("tipo", ABAS[aba][1]), limit=1000).ids
        empresa = env.company.cnpj
    i = ids.index(rid) if rid in ids else None
    nav = ({"index": i + 1, "total": len(ids), "prev": ids[i - 1], "next": ids[(i + 1) % len(ids)]}
           if i is not None else None)
    cstat = (dados.get("protocolo") or {}).get("cstat", "")
    situacao_fiscal, tom = SITUACAO_POR_CSTAT.get(cstat) or ((resumo.get("situacao") or "", TONS.get(resumo.get("situacao"), "")))
    pode_manifestar = reg["servico"] == "nfe" and reg["tipo"] in ("nfe", "resumo_nfe")
    etapa = ("completa" if (reg["tipo"] == "nfe" or reg["completa_id"]) else
             "manifestada" if manifestacao else "resumo")
    return render(request, "dfe_form.html", ctx, d=reg, dados=dados, resumo=resumo, rotulo_tipo=ROTULO_TIPO,
                  abas=ABAS, aba=aba, tipos_manifestacao=TIPOS, irreversiveis=IRREVERSIVEIS, log=log, nav=nav,
                  situacao_fiscal=situacao_fiscal, tom=tom, pode_manifestar=pode_manifestar, etapa=etapa,
                  imprimivel=reg["tipo"] in impressao.IMPRIMIVEIS, empresa_cnpj=empresa,
                  nomes={c["id"]: c["nome"] for c in ctx["companies"]})


@router.get("/dfe/{rid}/pdf")
def pdf(request: Request, rid: uuid.UUID, baixar: int = 0):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            conteudo, nome = S.pdf_do_documento(env, rid)
    except impressao.ErroImpressao as erro:
        return Response(f"Não foi possível gerar o PDF: {erro}", status_code=422, media_type="text/plain; charset=utf-8")
    modo = "attachment" if baixar else "inline"
    return Response(conteudo, media_type="application/pdf", headers={"Content-Disposition": f'{modo}; filename="{nome}"'})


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
