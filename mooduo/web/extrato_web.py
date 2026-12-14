"""Importação e conciliação do extrato bancário (OFX, QFX e CSV)."""

from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from ..addons.mooduo_fatura.conciliacao import ExtratoErro, conciliar_linha, conciliar_sugestoes, ficha, importar
from ..orm import Filter
from . import lista_busca as LB
from .app import env_of, load_context, render, toast

router = APIRouter()

_LIMITE = 5_000_000


def _uuid(valor: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID((valor or "").strip())
    except ValueError:
        return None


def _extrato(env, eid: str):
    eid_ok = _uuid(eid)
    if eid_ok is None:                       # endereço com texto no lugar do id (ex.: /importar): não existe, não é erro
        raise HTTPException(404)
    rec = env["fin.extrato"].browse([eid_ok])
    if not rec:
        raise HTTPException(404)
    return rec


def _conta_diverge(conta, numero_arquivo: str) -> bool:
    if not numero_arquivo:
        return False
    cadastro = re.sub(r"\D", "", conta.numero_conta or "")
    arquivo = re.sub(r"\D", "", numero_arquivo)
    if not cadastro or not arquivo:
        return False
    return cadastro not in arquivo and arquivo not in cadastro


FILTROS_EXTRATO = {"aberto": "Abertos", "conciliado": "Conciliados"}


@router.get("/financeiro/extratos-bancarios")
def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), offset: int = 0):
    ctx = load_context(request)
    f = [x for x in f if x in FILTROS_EXTRATO]
    dom = Filter.TRUE
    if q.strip():
        dom = Filter.and_(dom, Filter.ilike("nome", q.strip()))
    if len(f) == 1:
        dom = Filter.and_(dom, Filter.eq("estado", "conciliado") if f[0] == "conciliado" else Filter.ne("estado", "conciliado"))
    with env_of(ctx) as env:
        total = env["fin.extrato"].search_count(dom)
        offset = LB.limite_offset(offset, total)
        extratos = list(env["fin.extrato"].search(dom, limit=LB.PAGINA, offset=offset))
        ids = list({e.conta_bancaria_id for e in extratos})
        contas = {c.id: c for c in env["fin.conta_bancaria"].search(Filter.in_("id", ids))} if ids else {}
        linhas = []
        for e in extratos:
            total = env["fin.extrato_bancario"].search_count(Filter.eq("extrato_id", e.id))
            feitas = env["fin.extrato_bancario"].search_count(Filter.and_(
                Filter.eq("extrato_id", e.id), Filter.eq("conciliado", True)))
            linhas.append({"e": e, "conta": contas.get(e.conta_bancaria_id), "total": total, "feitas": feitas})
    return render(request, "extrato_lista.html", ctx, linhas=linhas, q=q, f=f, offset=offset, limit=LB.PAGINA, total=total,
                  facets=LB.facetas(request, q, FILTROS_EXTRATO, f),
                  filter_options=[(k, "situacao", v) for k, v in FILTROS_EXTRATO.items()])


@router.get("/financeiro/extratos-bancarios/novo")
def novo(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        tem_conta = env["fin.conta_bancaria"].search_count(Filter.eq("ativo", True)) > 0
    return render(request, "extrato_importar.html", ctx, tem_conta=tem_conta)


@router.post("/financeiro/extratos-bancarios/novo")
async def importar_arquivo(request: Request):
    ctx = load_context(request)
    form = await request.form()
    conta_id = _uuid(form.get("conta_bancaria_id"))
    arquivo = form.get("arquivo")
    nome = getattr(arquivo, "filename", "") or ""
    conteudo = await arquivo.read() if hasattr(arquivo, "read") else b""
    if not conta_id:
        toast(request, "error", "Escolha a conta bancária.")
        return RedirectResponse("/financeiro/extratos-bancarios/novo", status_code=303)
    if not nome or not conteudo:
        toast(request, "error", "Envie o arquivo do extrato (OFX, QFX ou CSV).")
        return RedirectResponse("/financeiro/extratos-bancarios/novo", status_code=303)
    if len(conteudo) > _LIMITE:
        toast(request, "error", "O arquivo passa de 5 MB.")
        return RedirectResponse("/financeiro/extratos-bancarios/novo", status_code=303)
    try:
        with env_of(ctx) as env:
            extrato, repetidas = importar(env, conta_id, nome, conteudo)
            conta = env["fin.conta_bancaria"].browse([conta_id])
            n = env["fin.extrato_bancario"].search_count(Filter.eq("extrato_id", extrato.id))
            eid = extrato.id
            diverge = _conta_diverge(conta, extrato.conta_arquivo or "")
            numero = extrato.conta_arquivo or ""
    except ExtratoErro as exc:
        toast(request, "error", str(exc))
        return RedirectResponse("/financeiro/extratos-bancarios/novo", status_code=303)
    texto = f"Extrato importado com {n} lançamento." if n == 1 else f"Extrato importado com {n} lançamentos."
    if repetidas:
        texto += f" {repetidas} já estavam nesta conta e ficaram de fora."
    if diverge:
        texto += f" O arquivo é da conta {numero}; confira se escolheu a mesma."
    toast(request, "success", texto)
    return RedirectResponse(f"/financeiro/extratos-bancarios/{eid}", status_code=303)


@router.get("/financeiro/extratos-bancarios/{eid}")
def abrir(request: Request, eid: str):
    ctx = load_context(request)
    with env_of(ctx) as env:
        extrato = _extrato(env, eid)
        conta = env["fin.conta_bancaria"].browse([extrato.conta_bancaria_id])
        itens = ficha(env, extrato)
        diverge = _conta_diverge(conta, extrato.conta_arquivo or "")
    return render(request, "extrato_form.html", ctx, extrato=extrato, conta=conta, itens=itens, diverge=diverge)


@router.post("/financeiro/extratos-bancarios/{eid}/conciliar")
async def conciliar(request: Request, eid: str):
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            extrato = _extrato(env, eid)
            if form.get("modo") == "automatico":
                n = conciliar_sugestoes(env, extrato)
                if n == 0:
                    toast(request, "error", "Nenhuma linha com um único candidato (valor igual e nome ou número da fatura no texto).")
                else:
                    toast(request, "success", "1 linha conciliada." if n == 1 else f"{n} linhas conciliadas.")
            else:
                linha_id = _uuid(form.get("linha_id"))
                parcela_id = _uuid(form.get("parcela_id"))
                if not linha_id or not parcela_id:
                    raise ExtratoErro("Escolha a parcela para conciliar esta linha.")
                conciliar_linha(env, extrato, linha_id, parcela_id)
                toast(request, "success", "Linha conciliada. A parcela foi baixada no diário desta conta.")
    except ExtratoErro as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/financeiro/extratos-bancarios/{eid}", status_code=303)


@router.get("/financeiro/conciliacoes")
def conciliacoes(request: Request, q: str = "", offset: int = 0):
    ctx = load_context(request)
    with env_of(ctx) as env:
        ligacoes = list(env["fin.conciliacao_bancaria"].search(Filter.eq("estado", "confirmada"), limit=5000))
        linhas_id = list({c.extrato_id for c in ligacoes})
        movs_id = list({c.movimento_id for c in ligacoes})
        linhas = {ln.id: ln for ln in env["fin.extrato_bancario"].search(Filter.in_("id", linhas_id))} if linhas_id else {}
        movs = {m.id: m for m in env["fin.movimento"].search(Filter.in_("id", movs_id))} if movs_id else {}
        pids = list({ln.parceiro_id for ln in linhas.values() if ln.parceiro_id})
        pessoas = {p.id: p for p in env["core.parceiro"].search(Filter.in_("id", pids))} if pids else {}
        itens = []
        for c in ligacoes:
            ln = linhas.get(c.extrato_id)
            pag = movs.get(c.movimento_id)
            parceiro = pessoas.get(ln.parceiro_id) if ln and ln.parceiro_id else None
            itens.append({"c": c, "linha": ln, "pagamento": pag, "parceiro": parceiro})
    termos = q.lower().split()
    if termos:
        def _texto(i):
            return " ".join([(i["linha"].descricao or "") if i["linha"] else "", i["parceiro"].nome if i["parceiro"] else "",
                             i["pagamento"].nome if i["pagamento"] else "", i["c"].regra or ""]).lower()
        itens = [i for i in itens if all(t in _texto(i) for t in termos)]
    itens, offset, limit, total = LB.fatiar(itens, offset)
    return render(request, "extrato_conciliacoes.html", ctx, itens=itens, q=q, offset=offset, limit=limit, total=total,
                  facets=LB.facetas(request, q))
