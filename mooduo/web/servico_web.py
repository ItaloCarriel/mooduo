"""Ações da ordem de serviço: enviar, receber, estornar, checklist, comissão e listas."""

from __future__ import annotations

import html
import uuid
from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_service.servico import (
    OsErro, abrir_checklist, aviso, cancelar, destinos, enviar, estornar, lancar_comissao, mudar_situacao, pedir_aprovacao, periodo, reabrir, receber,
)
from ..addons.mooduo_settings.relatorio import _brl, layout_efetivo, pagina
from ..orm import Filter
from .records import CONFIG

router = APIRouter()


def _web():
    """Import tardio: app.py inclui este router no fim do módulo."""
    from .app import env_of, friendly_error, load_context, toast

    return env_of, friendly_error, load_context, toast


def _garantir(env):
    from ..addons.mooduo_service.servico import garantir_situacoes, garantir_tipos
    from ..addons.mooduo_settings import pagamento

    pagamento.garantir_padroes(env)
    garantir_situacoes(env)
    garantir_tipos(env)


def botoes(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    base = f"/servicos/{rec.id}"
    out = []
    if rec.estado == "aberta":
        out.append({"url": base + "/receber", "label": "Receber", "primary": True,
                    "confirm": "Gera a fatura de cliente e lança o recebimento. Peça e mão de obra vão para contas separadas.",
                    "confirm_title": "Receber esta OS?"})
        tipo = rec.env["svc.tipo"].browse([rec.tipo_id]) if rec.tipo_id else None
        if tipo and tipo.exige_aprovacao:
            out.append({"url": base + "/aprovacao", "label": "Pedir aprovação"})
        elif not rec.orcamento_enviado:
            out.append({"url": base + "/enviar", "label": "Enviar OS"})
        if tipo and tipo.usa_apontamento:
            from ..addons.mooduo_service.execucao import em_andamento

            if em_andamento(rec.env, rec.id):
                out.append({"url": base + "/apontamento/parar", "label": "Parar apontamento"})
            else:
                out.append({"url": base + "/apontamento/iniciar", "label": "Iniciar apontamento"})
        for destino in destinos(rec.env, rec.situacao_id):
            out.append({"url": f"{base}/situacao/{destino.id}", "label": f"→ {destino.nome}"})
        out.append({"url": base + "/checklist", "label": "Abrir checklist"})
        out.append({"url": base + "/comissao", "label": "Lançar comissão"})
        out.append({"url": base + "/cancelar", "label": "Cancelar",
                    "confirm": "A OS sai das abertas. Dá para reabrir depois.",
                    "confirm_title": "Cancelar esta OS?"})
    elif rec.estado == "fechada":
        out.append({"url": base + "/estornar", "label": "Estornar", "primary": True,
                    "confirm": "Estorna a fatura, devolve o estoque e reabre a OS.",
                    "confirm_title": "Estornar o recebimento?"})
    elif rec.estado == "cancelada":
        out.append({"url": base + "/reabrir", "label": "Reabrir", "primary": True})
    if rec.movimento_id:
        out.append({"url": f"/financeiro/movimentos/{rec.movimento_id}", "label": "Abrir fatura", "method": "get",
                    "primary": rec.estado == "fechada"})
    out.append({"url": base + "/anexos", "label": "Anexos e assinatura", "method": "get"})
    out.append({"url": base + "/imprimir", "label": "Imprimir", "method": "get"})
    out.append({"url": base + "/credito", "label": "Crédito", "method": "get"})
    return out


CONFIG["svc.ordem"]["flow_buttons"] = botoes


def _valores_do_ramo(env, rec):
    """O ramo da empresa entra nos valores da tela para as abas e campos que dependem dele."""
    from ..addons.mooduo_service.servico import ramo

    flags = {"tipo_multi": False, "tipo_apont": False}
    tipo = None
    if rec is not None and getattr(rec, "tipo_id", None):
        tipo = env["svc.tipo"].browse([rec.tipo_id])
    elif rec is None:
        from ..addons.mooduo_service.servico import tipo_do_ramo

        tipo = tipo_do_ramo(env)
    if tipo:
        flags = {"tipo_multi": bool(tipo.multi_tecnico), "tipo_apont": bool(tipo.usa_apontamento)}
    return {"ramo": ramo(env), **flags}


CONFIG["svc.ordem"]["row_extra"] = _valores_do_ramo
CONFIG["svc.ordem"]["antes_form"] = _garantir
CONFIG["svc.ordem"]["antes_lista"] = _garantir
CONFIG["svc.ordem"]["extra_domain"] = periodo


def _acao(request, rid, fn, ok: str, *, destino=None):
    env_of, friendly_error, load_context, toast = _web()
    ctx = load_context(request)
    volta = f"/servicos/{rid}"
    try:
        with env_of(ctx) as env:
            rec = env["svc.ordem"].browse([rid])
            if not rec:
                raise OsErro("OS não encontrada nesta empresa.")
            res = fn(env, rec)
            if destino and res:
                novo = destino(res)
                if novo:
                    volta = novo
            aviso_txt = aviso(env, env["svc.ordem"].browse([rid])) if fn is receber else None
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, OsErro) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    ok = ok() if callable(ok) else ok
    toast(request, "warning" if aviso_txt else "success", ok + (f" Atenção: {aviso_txt}" if aviso_txt else ""))
    return RedirectResponse(volta, status_code=303)


@router.post("/servicos/{rid}/receber")
def os_receber(request: Request, rid: uuid.UUID):
    return _acao(request, rid, receber, "Recebimento lançado na fatura de cliente.",
                 destino=lambda mov: f"/financeiro/movimentos/{mov.id}")


@router.post("/servicos/{rid}/enviar")
def os_enviar(request: Request, rid: uuid.UUID):
    return _acao(request, rid, enviar, "Orçamento enviado. A OS segue aberta.")


@router.post("/servicos/{rid}/aprovacao")
def os_aprovacao(request: Request, rid: uuid.UUID):
    caixa = {}

    def pedir(env, ordem):
        ap = pedir_aprovacao(env, ordem)
        caixa["link"] = f"{str(request.base_url).rstrip('/')}/aprovar/{ap.company_id}/{ap.token}"
        return env["svc.ordem"].browse([ordem.id])

    return _acao(request, rid, pedir, lambda: f"Link de aprovação para enviar ao cliente: {caixa['link']}")


@router.post("/servicos/{rid}/situacao/{sid}")
def os_situacao(request: Request, rid: uuid.UUID, sid: uuid.UUID):
    return _acao(request, rid, lambda env, ordem: mudar_situacao(env, ordem, sid), "Situação atualizada.")


@router.post("/servicos/{rid}/checklist")
def os_checklist(request: Request, rid: uuid.UUID):
    return _acao(request, rid, abrir_checklist, "Checklist incluído.")


@router.post("/servicos/{rid}/comissao")
def os_comissao(request: Request, rid: uuid.UUID):
    return _acao(request, rid, lancar_comissao, "Comissão do funcionário lançada nos itens.")


@router.post("/servicos/{rid}/cancelar")
def os_cancelar(request: Request, rid: uuid.UUID):
    return _acao(request, rid, cancelar, "OS cancelada.")


@router.post("/servicos/{rid}/estornar")
def os_estornar(request: Request, rid: uuid.UUID):
    return _acao(request, rid, estornar, "Fatura estornada. A OS voltou a aberta.")


@router.post("/servicos/{rid}/reabrir")
def os_reabrir(request: Request, rid: uuid.UUID):
    return _acao(request, rid, reabrir, "OS reaberta.")


@router.get("/servicos/{rid}/imprimir", response_class=HTMLResponse)
def os_imprimir(request: Request, rid: uuid.UUID):
    """Mesma página de impressão dos pedidos: barra com Voltar / Imprimir / Baixar PDF e a folha do relatório."""
    env_of, _friendly, load_context, toast = _web()
    from .app import render

    ctx = load_context(request)
    cfg = CONFIG["svc.ordem"]
    with env_of(ctx) as env:
        rec = env["svc.ordem"].browse([rid])
        if not rec:
            toast(request, "error", "OS não encontrada nesta empresa.")
            return RedirectResponse("/servicos", status_code=303)
        from ..addons.mooduo_settings.relatorio import conteudo_do_relatorio

        doc = conteudo_do_relatorio(env, "svc.ordem", rec)
        nome = rec.display_name
    return render(request, "relatorio_pagina.html", ctx, titulo=doc["titulo"], nome=nome,
                  rotulo=cfg["title"], base=cfg["base"], corpo=doc["html"], css_pagina=doc["css"],
                  pdf=f"{cfg['base']}/{rid}/pdf")


@router.get("/servicos/{rid}/pdf")
def os_pdf(request: Request, rid: uuid.UUID):
    from urllib.parse import quote

    from fastapi.responses import Response

    env_of, _friendly, load_context, toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["svc.ordem"].browse([rid])
        if not rec:
            toast(request, "error", "OS não encontrada nesta empresa.")
            return RedirectResponse("/servicos", status_code=303)
        from ..addons.mooduo_settings.relatorio import pdf_do_relatorio

        conteudo, nome = pdf_do_relatorio(env, "svc.ordem", rec)
    arquivo = nome.replace("\\", "_").replace("/", "_").replace('"', "")
    return Response(conteudo, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{arquivo}\"; filename*=UTF-8''{quote(arquivo)}",
    })


@router.get("/servicos/{rid}/credito", response_class=HTMLResponse)
def os_credito(request: Request, rid: uuid.UUID):
    env_of, _friendly, load_context, toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["svc.ordem"].browse([rid])
        if not rec:
            toast(request, "error", "OS não encontrada nesta empresa.")
            return RedirectResponse("/servicos", status_code=303)
        corpo = (
            f"<div class='page'><h2>Crédito · {html.escape(rec.nome or '')}</h2>"
            f"<p><strong>Cliente</strong> {html.escape(rec.cliente_nome or '')}</p>"
            f"<p><strong>Limite</strong> {_brl(rec.credito_limite)}"
            f" <span class='r-muted'>· Restante {_brl(rec.credito_restante)}</span></p>"
            f"<p><strong>Situação</strong> {html.escape(rec.situacao_credito or '—')}</p>"
            f"<p><strong>Total da OS</strong> {_brl(rec.total)}</p>"
            f"<p><strong>Recado para o caixa</strong> {html.escape(rec.recado_caixa or '—')}</p></div>"
        )
        lay = layout_efetivo(env, rec.company_id)
        return HTMLResponse(pagina(lay, corpo, "Crédito da OS"))


def _consulta(env, request):
    from ..views import resolve
    from .renderer import SearchSpec
    from ..orm import registry

    root, _p, _e = resolve(env.conn, "svc.ordem", "search")
    spec = SearchSpec(root, registry.get("svc.ordem"))
    dom = spec.filter_domain(env, request.query_params.getlist("f"))
    text = spec.text_domain(request.query_params.get("q") or "")
    if text is not None:
        dom = Filter.and_(dom, text)
    dom = Filter.and_(dom, periodo(request, env))
    return list(env["svc.ordem"].search(dom, order="data_entrada desc, nome", limit=500))


def _tabela(recs) -> str:
    linhas = []
    for r in recs:
        linhas.append(
            "<tr>"
            f"<td>{html.escape(r.nome or '')}</td>"
            f"<td>{html.escape(r.cliente_nome or '')}</td>"
            f"<td>{html.escape(r.equipamento or '')}</td>"
            f"<td>{html.escape(r.placa or '')}</td>"
            f"<td>{html.escape(str(r.data_entrada or ''))}</td>"
            f"<td class='num'>{_brl(r.total)}</td>"
            "</tr>")
    if not linhas:
        return "<p>Nenhuma OS neste filtro.</p>"
    return ("<table class='r-grid'><thead><tr><th>OS</th><th>Cliente</th><th>Equipamento</th>"
            "<th>Placa</th><th>Entrada</th><th class='num'>Total</th></tr></thead><tbody>"
            + "".join(linhas) + "</tbody></table>")


@router.get("/servicos/listas/{modo}", response_class=HTMLResponse)
def os_lista(request: Request, modo: str):
    if modo not in ("simples", "cliente", "funcionario"):
        return RedirectResponse("/servicos", status_code=303)
    env_of, _friendly, load_context, _toast = _web()
    ctx = load_context(request)
    titulos = {"simples": "Lista simples", "cliente": "Lista agrupada", "funcionario": "Lista por funcionário"}
    with env_of(ctx) as env:
        recs = _consulta(env, request)
        if modo == "simples":
            corpo = f"<div class='page'><h2>{titulos[modo]}</h2>{_tabela(recs)}</div>"
        else:
            grupos: dict[str, list] = {}
            for r in recs:
                if modo == "funcionario" and r.funcionario_id:
                    chave = env["core.parceiro"].browse([r.funcionario_id]).display_name or "Sem funcionário"
                elif modo == "funcionario":
                    chave = "Sem funcionário"
                else:
                    chave = r.cliente_nome or "Sem cliente"
                grupos.setdefault(chave, []).append(r)
            blocos = []
            for chave, itens in grupos.items():
                soma = sum((r.total or 0 for r in itens), Decimal("0"))
                blocos.append(f"<h3>{html.escape(chave)} <span class='r-muted'>{_brl(soma)}</span></h3>{_tabela(itens)}")
            corpo = f"<div class='page'><h2>{titulos[modo]}</h2>{''.join(blocos) or '<p>Nenhuma OS neste filtro.</p>'}</div>"
        lay = layout_efetivo(env, env.company_id)
        return HTMLResponse(pagina(lay, corpo, titulos[modo]))
