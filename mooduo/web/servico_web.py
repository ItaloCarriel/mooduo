"""Ações da ordem de serviço: enviar, receber, estornar, checklist, comissão e listas."""

from __future__ import annotations

import html
import uuid
from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_service.servico import (
    RAMOS_ATENDIMENTO, OsErro, abrir_checklist, aviso, cancelar, destinos, enviar, estornar, lancar_comissao, mudar_situacao, pedir_aprovacao, periodo, reabrir, receber,
    termos_do_ramo,
)
from ..views import ramo_do_env
from ..addons.mooduo_settings.relatorio import _brl, layout_efetivo, pagina
from ..orm import Filter
from .records import CONFIG

router = APIRouter()


def _web():
    """Import tardio: app.py inclui este router no fim do módulo."""
    from .app import env_of, friendly_error, load_context, toast

    return env_of, friendly_error, load_context, toast


def papel_do_env(env):
    """(papel, tecnico_id) de quem está logado, na empresa ativa."""
    from ..addons.mooduo_service.acesso import papel_do_usuario

    linha = env.conn.execute("SELECT is_admin FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
    return papel_do_usuario(env.conn, env.user_id, env.company_id, bool(linha and linha[0]))


def bloqueio(request, ctx, modelo: str):
    """Quem não é gerente não entra em tudo: o atendente fica sem os acessos, e o técnico só vê as OS dele."""
    from fastapi.responses import RedirectResponse as _R

    from ..addons.mooduo_service.acesso import tecnico_pode
    from .app import env_of, toast

    with env_of(ctx) as env:
        papel, tecnico_id = papel_do_env(env)
        if papel == "gerente":
            return None
        negado = None
        if papel == "atendente":
            if modelo == "svc.papel":
                negado = "Só o gerente cuida dos acessos aos serviços."
        else:                                                     # técnico
            rid = request.path_params.get("rid")
            if modelo != "svc.ordem":
                negado = "O técnico acessa só as ordens de serviço dele."
            elif request.method != "GET":
                negado = "O técnico age na OS pelos botões (situação, horas, fotos e assinatura), sem editar a ficha."
            elif rid is not None and not tecnico_pode(env, tecnico_id, rid):
                negado = "Esta OS não é sua."
    if negado:
        toast(request, "error", negado)
        return _R("/servicos", status_code=303)
    return None


def _garantir(env):
    from ..addons.mooduo_service.servico import garantir_situacoes, garantir_tipos
    from ..addons.mooduo_settings import pagamento

    pagamento.garantir_padroes(env)
    garantir_situacoes(env)
    garantir_tipos(env)


def botoes(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    papel, _t = papel_do_env(rec.env)
    out = _botoes_todos(rec)
    if papel == "tecnico":                                         # só o que é do trabalho dele
        ok = ("/situacao/", "/apontamento/", "/anexos", "/imprimir")
        out = [b for b in out if any(k in b["url"] for k in ok)]
    return out



# Situação curta (petshop_agendado → agendado). Usada só para decidir o que aparece no topo da ficha.
_PREFIXOS_SIT = ("petshop_", "oficina_", "assistencia_", "consulta_")
_SIT_INICIO = frozenset({"", "aberta", "agendado", "agendada", "orcamento"})
_SIT_CHECKLIST = frozenset({
    "chegou", "atendimento", "em_consulta", "execucao", "peca", "reparo",
    "diagnostico", "aprovada", "recebido",
})
_SIT_PRONTA = frozenset({"pronto", "pronta", "concluida"})
_SIT_APONTAMENTO = frozenset({
    "execucao", "reparo", "peca", "atendimento", "em_consulta", "diagnostico",
})
_SIT_MEIO = _SIT_CHECKLIST | frozenset({"aguardando", "recusada"})


def situacao_curta(rec) -> str:
    """O código curto da situação atual, sem o prefixo do tipo de atendimento."""
    if not rec or not rec.situacao_id:
        return ""
    sit = rec.env["svc.situacao"].browse([rec.situacao_id])
    codigo = (sit.codigo or "") if sit else ""
    for prefixo in _PREFIXOS_SIT:
        if codigo.startswith(prefixo):
            return codigo[len(prefixo):]
    return codigo


def _tem_valor(rec) -> bool:
    try:
        return (rec.total or 0) > 0
    except Exception:  # noqa: BLE001 — total ainda não calculado
        return False


def _mostra_receber(rec) -> bool:
    """Receber só com a OS aberta, valor a receber e na conclusão do fluxo (ou num fluxo sem etapas)."""
    if rec.estado != "aberta" or not _tem_valor(rec):
        return False
    curto = situacao_curta(rec)
    if curto in _SIT_PRONTA:
        return True
    if curto in _SIT_INICIO or curto in _SIT_MEIO:
        return curto in {"", "aberta"}
    return True


def _botoes_todos(rec) -> list[dict]:
    """Botões do topo da ficha, só os pertinentes ao estado e à situação.

    Lançar comissão, Receber no caixa, Mensagens, Anexos e assinatura e Crédito saem da ficha
    (pedido do Italo); as rotas e a lógica dessas ações continuam no sistema.
    """
    base = f"/servicos/{rec.id}"
    out: list[dict] = []
    curto = situacao_curta(rec)
    if rec.estado == "aberta":
        if _mostra_receber(rec):
            from ..addons.mooduo_service.servico import falta_para_receber

            falta = falta_para_receber(rec.env, rec)
            if falta:
                # o tipo exige aprovação/assinatura/foto/checklist que a OS ainda não tem: sem o botão Receber, um aviso
                # que leva à aba onde se resolve (o POST continua recusando, com a mesma mensagem)
                aba = f"?tab={falta['aba']}" if falta.get("aba") else ""
                out.append({"url": f"{base}{aba}", "label": f"Receber: {falta['curto']}", "method": "get"})
            else:
                out.append({"url": base + "/receber", "label": "Receber", "primary": True,
                            "confirm": "Gera a fatura de cliente e lança o recebimento. Peça e mão de obra vão para contas separadas.",
                            "confirm_title": "Receber esta OS?"})
        tipo = rec.env["svc.tipo"].browse([rec.tipo_id]) if rec.tipo_id else None
        if tipo and tipo.exige_aprovacao and curto in (_SIT_INICIO | {"aguardando"}):
            out.append({"url": base + "/aprovacao", "label": "Pedir aprovação"})
        elif not rec.orcamento_enviado and curto in _SIT_INICIO:
            out.append({"url": base + "/enviar", "label": "Enviar OS"})
        if tipo and tipo.usa_apontamento and curto in _SIT_APONTAMENTO:
            from ..addons.mooduo_service.execucao import em_andamento

            if em_andamento(rec.env, rec.id):
                out.append({"url": base + "/apontamento/parar", "label": "Parar apontamento"})
            else:
                out.append({"url": base + "/apontamento/iniciar", "label": "Iniciar apontamento"})
        dest = list(destinos(rec.env, rec.situacao_id))
        ja_tem_principal = any(b.get("primary") for b in out)
        for i, destino in enumerate(dest):
            item = {"url": f"{base}/situacao/{destino.id}", "label": f"→ {destino.nome}"}
            if not ja_tem_principal and i == 0:
                item["primary"] = True
            out.append(item)
        if curto in _SIT_CHECKLIST:
            out.append({"url": base + "/checklist", "label": "Abrir checklist"})
        from mooduo.addons.mooduo_settings.justificativa import pede_justificativa

        pede_os = pede_justificativa(rec.env, "servicos.exigir_justificativa")
        out.append({"url": base + "/cancelar", "label": "Cancelar", "justificativa": pede_os,
                    "confirm": "A OS sai das abertas. Dá para reabrir depois.",
                    "confirm_title": "Cancelar esta OS?"})
    elif rec.estado == "fechada":
        if rec.movimento_id and rec.tem_servico:
            from .fiscal_nfse_web import botoes_nfse

            # com NFS-e autorizada vira "Ver NFS-e" (e "Cancelar NFS-e"); rejeitada, "Tentar de novo a NFS-e"
            out.extend(botoes_nfse(rec.env, rec.movimento_id, {
                "url": f"/fiscal/fatura/{rec.movimento_id}/emitir-nfse", "label": "Emitir NFS-e",
                "confirm": "Emite a NFS-e Nacional dos serviços desta OS. A empresa precisa estar habilitada na aba "
                           "Fiscal, com certificado válido. Em Produção a nota vale de verdade.",
                "confirm_title": "Emitir a NFS-e?"}))
        from mooduo.addons.mooduo_settings.justificativa import pede_justificativa

        pede_est = pede_justificativa(rec.env, "servicos.exigir_justificativa", "financeiro.exigir_justificativa")
        out.append({"url": base + "/estornar", "label": "Estornar", "primary": True, "justificativa": pede_est,
                    "confirm": "Estorna a fatura, devolve o estoque e reabre a OS.",
                    "confirm_title": "Estornar o recebimento?"})
    elif rec.estado == "cancelada":
        out.append({"url": base + "/reabrir", "label": "Reabrir", "primary": True})
    if rec.movimento_id:
        out.append({"url": f"/financeiro/movimentos/{rec.movimento_id}", "label": "Abrir fatura", "method": "get"})
    out.append({"url": base + "/imprimir", "label": "Imprimir", "method": "get"})
    from ..addons.mooduo_service.servico import ramo as _ramo_atual
    ramo_atual = _ramo_atual(rec.env)
    if ramo_atual in RAMOS_ATENDIMENTO:
        out = _botao_pagamento(rec, out)
    return _textos_dos_botoes(out, ramo_atual)


def _botao_pagamento(rec, out: list[dict]) -> list[dict]:
    """Salão e barbearia: «Receber pagamento» abre a tela de pagamento da comanda (forma, caixa e baixa de uma vez).
    No lugar do «Receber» que só lançava a fatura; com saldo em aberto numa comanda já faturada, ele volta ao topo."""
    from ..addons.mooduo_service import balcao as BL

    if not BL.pode_receber(rec.env, rec):
        return out
    rotulo = "Finalizar e cobrar" if rec.estado == "aberta" else "Receber pagamento"
    novo = {"url": f"/servicos/{rec.id}/pagamento", "label": rotulo, "primary": True, "method": "get"}
    achou = False
    saida = []
    for b in out:
        if b["url"].endswith("/receber"):
            saida.append(novo)
            achou = True
        else:
            saida.append(b)
    if not achou:
        if rec.estado != "fechada":
            return out                    # aberta, mas o tipo ainda exige aprovação/assinatura: o aviso já está no topo
        saida = [novo] + [dict(b, primary=False) if b.get("primary") else b for b in saida]
    return saida


# Só o texto muda no pet shop; a matriz de visibilidade (estado e situação) fica exatamente como em _botoes_todos.
_PET_BOTOES = (
    ("Peça e mão de obra", "Produtos e serviços"),
    ("desta OS", "deste atendimento"),
    ("Desta OS", "Deste atendimento"),
)


def _textos_dos_botoes(botoes: list[dict], ramo: str) -> list[dict]:
    """No pet shop: 'Enviar OS' → 'Enviar atendimento', 'Receber esta OS?' → 'Receber este atendimento?', etc."""
    if ramo not in ("petshop", *RAMOS_ATENDIMENTO):
        return botoes
    out = []
    for b in botoes:
        nb = dict(b)
        for k in ("label", "confirm", "confirm_title"):
            if not nb.get(k):
                continue
            t = nb[k]
            for de, para in _PET_BOTOES:
                t = t.replace(de, para)
            nb[k] = termos_do_ramo(t, ramo)
        out.append(nb)
    return out


def _receber_no_caixa(rec) -> bool:
    """Quando o atalho "Receber no caixa" faria sentido (PDV no ar; OS aberta ou recebida com parcela em aberto).

    A ficha da OS não mostra mais esse botão; a rota /pdv/controle/os/{id} e a lógica de recebimento continuam.
    """
    env = rec.env
    if "fin.caixa" not in env or "fin.parcela" not in env:
        return False
    try:
        from . import app as A

        ativos = A._modulos_ativos
    except Exception:  # noqa: BLE001
        ativos = None
    if ativos is not None and "mooduo_pos_retail" not in ativos:
        return False
    if rec.estado == "aberta":
        return True
    if rec.estado == "fechada" and rec.movimento_id:
        return bool(env["fin.parcela"].search_count(Filter.and_(Filter.eq("movimento_id", rec.movimento_id),
                                                                Filter.eq("situacao", "aberta"))))
    return False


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
def _dominio_ordens(request, env):
    """Período da consulta e, para o técnico, só as OS dele."""
    from ..addons.mooduo_service.acesso import ordens_do_tecnico

    dom = periodo(request, env)
    papel, tecnico_id = papel_do_env(env)
    return Filter.and_(dom, ordens_do_tecnico(env, tecnico_id)) if papel == "tecnico" else dom


CONFIG["svc.ordem"]["extra_domain"] = _dominio_ordens


def _ligar_bloqueio():
    from functools import partial

    for modelo in [m for m in CONFIG if m.startswith("svc.")]:
        CONFIG[modelo]["bloqueio"] = partial(bloqueio, modelo=modelo)


_ligar_bloqueio()


def _acao(request, rid, fn, ok: str, *, destino=None, tecnico_ok: bool = False):
    from ..addons.mooduo_service.acesso import tecnico_pode

    env_of, friendly_error, load_context, toast = _web()
    ctx = load_context(request)
    volta = f"/servicos/{rid}"
    ramo_atual = ""
    try:
        with env_of(ctx) as env:
            ramo_atual = ramo_do_env(env)
            rec = env["svc.ordem"].browse([rid])
            if not rec:
                raise OsErro("OS não encontrada nesta empresa.")
            papel, tecnico_id = papel_do_env(env)
            if papel == "tecnico" and (not tecnico_ok or not tecnico_pode(env, tecnico_id, rid)):
                raise OsErro("Esta ação é do atendente ou do gerente.")
            res = fn(env, rec)
            if destino and res:
                novo = destino(res)
                if novo:
                    volta = novo
            aviso_txt = aviso(env, env["svc.ordem"].browse([rid])) if fn is receber else None
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", termos_do_ramo(str(exc) if isinstance(exc, OsErro) else friendly_error(exc), ramo_atual))
        return RedirectResponse(volta, status_code=303)
    ok = ok() if callable(ok) else ok
    toast(request, "warning" if aviso_txt else "success",
          termos_do_ramo(ok + (f" Atenção: {aviso_txt}" if aviso_txt else ""), ramo_atual))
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
        from ..addons.mooduo_service.envio import base_publica

        caixa["link"] = f"{base_publica(env, str(request.base_url)).rstrip('/')}/aprovar/{ap.company_id}/{ap.token}"
        return env["svc.ordem"].browse([ordem.id])

    return _acao(request, rid, pedir, lambda: f"Link de aprovação para enviar ao cliente: {caixa['link']}")


@router.post("/servicos/{rid}/situacao/{sid}")
def os_situacao(request: Request, rid: uuid.UUID, sid: uuid.UUID):
    return _acao(request, rid, lambda env, ordem: mudar_situacao(env, ordem, sid), "Situação atualizada.",
                 tecnico_ok=True)


@router.post("/servicos/{rid}/checklist")
def os_checklist(request: Request, rid: uuid.UUID):
    return _acao(request, rid, abrir_checklist, "Checklist incluído.")


@router.post("/servicos/{rid}/comissao")
def os_comissao(request: Request, rid: uuid.UUID):
    return _acao(request, rid, lancar_comissao, "Comissão do funcionário lançada nos itens.")


@router.post("/servicos/{rid}/cancelar")
async def os_cancelar(request: Request, rid: uuid.UUID):
    form = await request.form()
    texto = str(form.get("justificativa") or "")
    return _acao(request, rid, lambda env, rec: cancelar(env, rec, justificativa=texto), "OS cancelada.")


@router.post("/servicos/{rid}/estornar")
async def os_estornar(request: Request, rid: uuid.UUID):
    form = await request.form()
    texto = str(form.get("justificativa") or "")
    return _acao(request, rid, lambda env, rec: estornar(env, rec, justificativa=texto),
                 "Fatura estornada. A OS voltou a aberta.")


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
            toast(request, "error", termos_do_ramo("OS não encontrada nesta empresa.", ramo_do_env(env)))
            return RedirectResponse("/servicos", status_code=303)
        from ..addons.mooduo_settings.relatorio import conteudo_do_relatorio
        from .records import cfg_do_ramo

        cfg = cfg_do_ramo(env, cfg, "svc.ordem")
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
        if papel_do_env(env)[0] == "tecnico":                    # crédito do cliente é do atendente e do gerente
            toast(request, "error", "O crédito do cliente é do atendente ou do gerente.")
            return RedirectResponse("/servicos", status_code=303)
        rec = env["svc.ordem"].browse([rid])
        if not rec:
            toast(request, "error", "OS não encontrada nesta empresa.")
            return RedirectResponse("/servicos", status_code=303)
        ramo_atual = ramo_do_env(env)
        pet = ramo_atual in ("petshop", *RAMOS_ATENDIMENTO)          # "atendimento", não "OS"
        corpo = (
            f"<div class='page'><h2>Crédito · {html.escape(rec.nome or '')}</h2>"
            f"<p><strong>{'Tutor' if ramo_atual == 'petshop' else 'Cliente'}</strong> {html.escape(rec.cliente_nome or '')}</p>"
            f"<p><strong>Limite</strong> {_brl(rec.credito_limite)}"
            f" <span class='r-muted'>· Restante {_brl(rec.credito_restante)}</span></p>"
            f"<p><strong>Situação</strong> {html.escape(rec.situacao_credito or '—')}</p>"
            f"<p><strong>Total {'do atendimento' if pet else 'da OS'}</strong> {_brl(rec.total)}</p>"
            f"<p><strong>Recado para o caixa</strong> {html.escape(rec.recado_caixa or '—')}</p></div>"
        )
        lay = layout_efetivo(env, rec.company_id)
        return HTMLResponse(pagina(lay, corpo, "Crédito do atendimento" if pet else "Crédito da OS"))


def _consulta(env, request):
    from ..views import ramo_do_env, resolve
    from .renderer import SearchSpec
    from ..orm import registry

    root, _p, _e = resolve(env.conn, "svc.ordem", "search", ramo=ramo_do_env(env))
    spec = SearchSpec(root, registry.get("svc.ordem"))
    dom = spec.filter_domain(env, request.query_params.getlist("f"))
    text = spec.text_domain(request.query_params.get("q") or "")
    if text is not None:
        dom = Filter.and_(dom, text)
    dom = Filter.and_(dom, periodo(request, env))
    return list(env["svc.ordem"].search(dom, order="data_entrada desc, nome", limit=500))


def _tabela(recs, pet: bool = False, ramo: str = "") -> str:
    """Tabela das listas gerais. No pet shop: pet no lugar de equipamento, sem placa. No salão: sem equipamento nem placa."""
    from .app import fmt_dt

    linhas = []
    for r in recs:
        linhas.append(
            "<tr>"
            f"<td>{html.escape(r.nome or '')}</td>"
            f"<td>{html.escape(r.cliente_nome or '')}</td>"
            + ("" if ramo in RAMOS_ATENDIMENTO else f"<td>{html.escape(r.equipamento or '')}</td>")
            + ("" if pet else f"<td>{html.escape(r.placa or '')}</td>") +
            f"<td>{html.escape(fmt_dt(r.data_entrada) if r.data_entrada else '')}</td>"
            f"<td class='num'>{_brl(r.total)}</td>"
            "</tr>")
    if not linhas:
        return "<p>Nenhum atendimento neste filtro.</p>" if pet else "<p>Nenhuma OS neste filtro.</p>"
    if ramo in RAMOS_ATENDIMENTO:
        return ("<table class='r-grid'><thead><tr><th>Atendimento</th><th>Cliente</th>"
                "<th>Entrada</th><th class='num'>Total</th></tr></thead><tbody>" + "".join(linhas) + "</tbody></table>")
    if pet:
        return ("<table class='r-grid'><thead><tr><th>Atendimento</th><th>Tutor</th><th>Pet</th>"
                "<th>Entrada</th><th class='num'>Total</th></tr></thead><tbody>" + "".join(linhas) + "</tbody></table>")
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
        if papel_do_env(env)[0] == "tecnico":                    # as listas gerais são do atendente e do gerente
            _toast(request, "error", "As listas gerais são do atendente ou do gerente.")
            return RedirectResponse("/servicos", status_code=303)
        recs = _consulta(env, request)
        ramo_atual = ramo_do_env(env)
        pet = ramo_atual in ("petshop", *RAMOS_ATENDIMENTO)          # "atendimento", não "OS"
        if pet:
            titulos["funcionario"] = "Lista por profissional"
        sem_prof = "Sem profissional" if pet else "Sem funcionário"
        if modo == "simples":
            corpo = f"<div class='page'><h2>{titulos[modo]}</h2>{_tabela(recs, pet, ramo_atual)}</div>"
        else:
            grupos: dict[str, list] = {}
            for r in recs:
                if modo == "funcionario" and r.funcionario_id:
                    chave = env["core.parceiro"].browse([r.funcionario_id]).display_name or sem_prof
                elif modo == "funcionario":
                    chave = sem_prof
                else:
                    chave = r.cliente_nome or ("Sem tutor" if ramo_atual == "petshop" else "Sem cliente")
                grupos.setdefault(chave, []).append(r)
            blocos = []
            for chave, itens in grupos.items():
                soma = sum((r.total or 0 for r in itens), Decimal("0"))
                blocos.append(f"<h3>{html.escape(chave)} <span class='r-muted'>{_brl(soma)}</span></h3>{_tabela(itens, pet, ramo_atual)}")
            vazio = "<p>Nenhum atendimento neste filtro.</p>" if pet else "<p>Nenhuma OS neste filtro.</p>"
            corpo = f"<div class='page'><h2>{titulos[modo]}</h2>{''.join(blocos) or vazio}</div>"
        lay = layout_efetivo(env, env.company_id)
        return HTMLResponse(pagina(lay, corpo, titulos[modo]))


def _ligar_ramo_atendimento() -> None:
    """Salão e barbearia (Configurações › Serviços › Tipo de atendimento padrão): textos da tela, como no pet shop.

    "Atendimento" no lugar de "ordem de serviço", "serviço" no lugar de "tipo de atendimento", "cadeira" no lugar de
    "recurso". As telas (campos, colunas, filtros) vêm de ``mooduo_service/views/atendimento_ramo_views.xml``."""
    from .records import RAMO_CFG

    cfg = {
        "svc.ordem": {"title": "Atendimentos", "one": "atendimento", "plural": "atendimentos", "female": False,
                      "new_title": "Novo atendimento", "new_label": "Novo atendimento",
                      "empty_title": "Nenhum atendimento ainda.",
                      "empty_text": "Abra o atendimento da cliente (ou gere pela agenda), lance os serviços e os produtos e receba pela fatura de cliente.",
                      "list_links": [("Lista simples", "/servicos/listas/simples"),
                                     ("Lista agrupada", "/servicos/listas/cliente"),
                                     ("Lista por profissional", "/servicos/listas/funcionario")]},
        "svc.tipo": {"title": "Serviços", "one": "serviço", "plural": "serviços", "female": False,
                     "new_title": "Novo serviço", "new_label": "Cadastrar serviço",
                     "empty_text": "Cada serviço (corte, escova, coloração…) define a duração na agenda, o fluxo e a comissão."},
        "svc.recurso": {"title": "Cadeiras e salas", "one": "cadeira ou sala", "plural": "cadeiras e salas", "female": True,
                        "new_label": "Cadastrar cadeira ou sala",
                        "empty_text": "Cadeira, lavatório, sala… cada uma vira uma coluna da agenda."},
        "svc.papel": {"empty_text": "Escolha o papel de cada usuário: atendente, profissional (só os atendimentos dele) ou gerente."},
    }
    for ramo in RAMOS_ATENDIMENTO:
        RAMO_CFG[ramo] = {modelo: dict(valores) for modelo, valores in cfg.items()}


_ligar_ramo_atendimento()


def _ligar_conversa() -> None:
    """As rotas da conversa da O.S. (módulo Mensagens) entram por este roteador enquanto ``ROTAS_SOB_DEMANDA`` não as lista (M1b).
    As rotas respondem 404 sozinhas quando o módulo não está instalado."""
    from .conversa_web import router as conversa_router

    router.include_router(conversa_router)


_ligar_conversa()
