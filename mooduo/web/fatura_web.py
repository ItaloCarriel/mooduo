"""Ações da fatura e dos pedidos: confirmar, faturar, lançar, cancelar e estornar."""

from __future__ import annotations

import uuid
from decimal import Decimal
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..addons.mooduo_fatura.servico import (FaturaErro, cancelar, confirmar_compra, confirmar_venda, estornar_movimento,
                                            faturar_venda, lancar)
from ..addons.mooduo_fatura.servico import aviso_de_credito, confirmar_e_faturar_venda
from ..orm import Filter
from .app import brl, env_of, friendly_error, load_context, render, toast
from .records import CONFIG

router = APIRouter()


def _aberta(rec, campo: str):
    mov = rec.env["fin.movimento"].search(Filter.and_(
        Filter.eq(campo, rec.id), Filter.is_null("estorno_de"), Filter.not_in("estado", ["cancelado"])), limit=1)
    return mov or None


def botoes_venda(rec) -> list[dict]:
    base = f"/vendas/{rec.id}"
    out = []
    if rec.estado == "rascunho":
        out.append({"url": base + "/confirmar-faturar", "label": "Confirmar e faturar", "primary": True,
                    "confirm": "O pedido é confirmado e a fatura de cliente nasce em rascunho.",
                    "confirm_title": "Confirmar e faturar?"})
        out.append({"url": base + "/confirmar", "label": "Só confirmar",
                    "confirm": "O pedido fica confirmado. A fatura nasce no passo seguinte.",
                    "confirm_title": "Confirmar o pedido?"})
    mov = _aberta(rec, "venda_id")
    if rec.estado == "confirmado" and not mov:
        out.append({"url": base + "/faturar", "label": "Gerar fatura", "primary": True})
    if mov:
        out.append({"url": f"/financeiro/movimentos/{mov.id}", "label": "Abrir fatura", "method": "get",
                    "primary": rec.estado != "rascunho"})
    out.append({"url": base + "/pdf", "label": "Imprimir", "method": "get"})
    return out


def botoes_compra(rec) -> list[dict]:
    base = f"/compras/{rec.id}"
    out = []
    if rec.estado == "rascunho":
        out.append({"url": base + "/confirmar", "label": "Confirmar", "primary": True,
                    "confirm": "Confirma o pedido e gera a fatura de fornecedor em rascunho.",
                    "confirm_title": "Confirmar a compra?"})
    mov = _aberta(rec, "compra_id")
    if mov:
        out.append({"url": f"/financeiro/movimentos/{mov.id}", "label": "Abrir fatura", "method": "get",
                    "primary": True})
    out.append({"url": base + "/pdf", "label": "Imprimir", "method": "get"})
    return out


def botoes_movimento(rec) -> list[dict]:
    base = f"/financeiro/movimentos/{rec.id}"
    if rec.estado == "rascunho":
        return [
            {"url": base + "/lancar", "label": "Lançar", "primary": True},
            {"url": base + "/cancelar", "label": "Cancelar",
             "confirm": "O rascunho será cancelado.", "confirm_title": "Cancelar este lançamento?"},
        ]
    if rec.estado == "lancado" and not rec.estornado and not rec.estorno_de:
        return [{"url": base + "/estornar", "label": "Estornar",
                 "confirm": "Será criado um lançamento invertido. O original permanece no histórico.",
                 "confirm_title": "Estornar o lançamento?"}]
    if rec.estorno_de:
        return [{"url": f"/financeiro/movimentos/{rec.estorno_de}", "label": "Ver original", "method": "get"}]
    return []


def _garantir_pagamentos(env):
    from ..addons.mooduo_settings import pagamento

    pagamento.garantir_padroes(env)


CONFIG["venda.pedido"]["antes_form"] = _garantir_pagamentos
CONFIG["compra.pedido"]["antes_form"] = _garantir_pagamentos
def botoes_carrinho(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    base = f"/carrinhos/{rec.id}"
    out = []
    if rec.estado in ("pendente", "parcial"):
        feito = "entregue" if rec.tipo == "entrega" else "recebido"
        out.append({"url": base + "/concluir", "label": "Marcar tudo como " + feito, "primary": True,
                    "confirm": f"Todos os itens ficam {feito}s. Não gera lançamento contábil.", "confirm_title": "Concluir o carrinho?"})
        out.append({"url": base + "/cancelar", "label": "Cancelar", "confirm": "O carrinho sai do controle. Dá para reabrir.",
                    "confirm_title": "Cancelar o carrinho?"})
    elif rec.estado == "cancelado":
        out.append({"url": base + "/reabrir", "label": "Reabrir", "primary": True})
    if rec.venda_id:
        out.append({"url": f"/vendas/{rec.venda_id}", "label": "Abrir o pedido", "method": "get"})
    if rec.compra_id:
        out.append({"url": f"/compras/{rec.compra_id}", "label": "Abrir o pedido", "method": "get"})
    return out


CONFIG["ped.carrinho"]["flow_buttons"] = botoes_carrinho
CONFIG["venda.pedido"]["flow_buttons"] = botoes_venda
CONFIG["compra.pedido"]["flow_buttons"] = botoes_compra
CONFIG["fin.movimento"]["flow_buttons"] = botoes_movimento


def _origem(request, model: str, rid, nome) -> None:
    """Guarda de onde a fatura foi aberta: o módulo e o caminho (Pedidos de venda / PED… / fatura), como no Odoo."""
    cfg = CONFIG[model]
    request.session["app_origem"] = "vendas" if model == "venda.pedido" else "compras"
    request.session["app_origem_path"] = "/financeiro/movimentos"
    request.session["crumb_origem"] = [[cfg["title"], cfg["base"]], [nome or "", f"{cfg['base']}/{rid}"]]


def _acao(request, model: str, rid: uuid.UUID, fn, ok: str, *, destino=None):
    ctx = load_context(request)
    base = CONFIG[model]["base"]
    volta = f"{base}/{rid}"
    try:
        with env_of(ctx) as env:
            rec = env[model].browse([rid])
            if not rec:
                raise FaturaErro("Registro não encontrado nesta empresa.")
            nome_ped = rec.nome
            res = fn(env, rec)
            if destino and res:
                novo = destino(res)
                if novo:
                    volta = novo
                    if novo.startswith("/financeiro/") and model in ("venda.pedido", "compra.pedido"):
                        _origem(request, model, rid, nome_ped)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc))
    else:
        toast(request, "success", ok)
    return RedirectResponse(volta, status_code=303)


@router.post("/vendas/{rid}/confirmar")
def venda_confirmar(request: Request, rid: uuid.UUID):
    return _acao(request, "venda.pedido", rid, confirmar_venda, "Pedido confirmado.")


@router.post("/vendas/{rid}/confirmar-faturar")
def venda_confirmar_faturar(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            ped = env["venda.pedido"].browse([rid])
            if not ped:
                raise FaturaErro("Registro não encontrado nesta empresa.")
            aviso = aviso_de_credito(env, ped)
            mov = confirmar_e_faturar_venda(env, ped)
            nome_ped = ped.nome
            destino = f"/financeiro/movimentos/{mov.id}"
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc))
        return RedirectResponse(f"/vendas/{rid}", status_code=303)
    toast(request, "warning" if aviso else "success",
          "Pedido confirmado e fatura criada em rascunho." + (f" Atenção: {aviso}" if aviso else ""))
    _origem(request, "venda.pedido", rid, nome_ped)
    return RedirectResponse(destino, status_code=303)


def _abrir_faturas(request: Request, modelo: str, campo: str, rid: uuid.UUID):
    """O botão "Faturas" do pedido: uma fatura abre direto; várias abrem a lista filtrada pelo número do pedido."""
    ctx = load_context(request)
    base = CONFIG[modelo]["base"]
    with env_of(ctx) as env:
        ped = env[modelo].browse([rid])
        if not ped:
            return RedirectResponse(base, status_code=303)
        movs = list(env["fin.movimento"].search(Filter.and_(Filter.eq(campo, rid), Filter.not_in("estado", ["cancelado"])), order="data, id"))
        nome = ped.nome
    _origem(request, modelo, rid, nome)
    if len(movs) == 1:
        return RedirectResponse(f"/financeiro/movimentos/{movs[0].id}", status_code=303)
    if not movs:
        toast(request, "info", "Este pedido ainda não tem fatura.")
        return RedirectResponse(f"{base}/{rid}", status_code=303)
    return RedirectResponse(f"/financeiro/movimentos?q={quote(nome or '')}", status_code=303)


@router.post("/financeiro/lancamentos/gerar-comissao")
async def gerar_comissao(request: Request):
    """Itens do diário → comissões escolhidas viram fatura(s): baixa a provisão e passa o saldo para a conta do vendedor/comprador."""
    from ..addons.mooduo_fatura.servico import gerar_fatura_comissao

    ctx = load_context(request)
    form = await request.form()
    ids = [i for i in form.getlist("ids") if i]
    volta = form.get("back") or "/financeiro/lancamentos"
    if not ids:
        toast(request, "warning", "Escolha as comissões na lista.")
        return RedirectResponse(volta, status_code=303)
    try:
        with env_of(ctx) as env:
            faturas = gerar_fatura_comissao(env, [uuid.UUID(i) for i in ids])
            destino = f"/financeiro/movimentos/{faturas[0].id}" if len(faturas) == 1 else "/financeiro/movimentos?f=lancamentos"
            n = len(faturas)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Fatura de comissão criada em rascunho. Lance para baixar a provisão." if n == 1
          else f"{n} faturas de comissão criadas em rascunho (uma por pessoa). Lance cada uma para baixar a provisão.")
    return RedirectResponse(destino, status_code=303)


def _pagamento_ctx(env, rid, **extra):
    from ..addons.mooduo_fatura.servico import acao_da_linha, diarios_de_pagamento, residual_da_linha, _hoje

    ln = env["fin.movimento_linha"].browse([rid])
    if not ln or ln.tipo_linha != "contrapartida":
        return None
    mov = env["fin.movimento"].browse([ln.movimento_id])
    receber = acao_da_linha(mov.tipo) == "receber"
    conta = env["fin.conta"].browse([ln.conta_id]) if ln.conta_id else None
    parceiro = env["core.parceiro"].browse([ln.parceiro_id]) if ln.parceiro_id else None
    valor = residual_da_linha(env, ln, mov)
    data = {"acao_titulo": "Receber" if receber else "Pagar", "receber": receber, "fatura_nome": mov.nome or "Fatura",
            "fatura_url": f"/financeiro/movimentos/{mov.id}", "parceiro_nome": parceiro.display_name if parceiro else "",
            "diarios": diarios_de_pagamento(env), "valor": f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."), "residual": brl(valor)[3:] if brl(valor).startswith("R$ ") else brl(valor),
            "conta_nome": f"{conta.codigo} {conta.nome}" if conta else "", "data": str(_hoje(env)), "diario_sel": "", "error": None}
    data.update(extra)
    return data


@router.get("/financeiro/painel", response_class=HTMLResponse)
def painel_financeiro(request: Request):
    """Tela inicial do Financeiro: contas a pagar e a receber em aberto, com o total de cada uma."""
    from ..addons.mooduo_fatura.servico import contas_em_aberto

    ctx = load_context(request)
    with env_of(ctx) as env:
        n = contas_em_aberto(env)
        dados = {k: {"total": brl(v["total"]), "quantidade": v["quantidade"]} for k, v in n.items()}
    return render(request, "financeiro_painel.html", ctx, pagar=dados["pagar"], receber=dados["receber"])


@router.get("/financeiro/lancamentos/{rid}/pagamento", response_class=HTMLResponse)
def pagamento_form(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        data = _pagamento_ctx(env, rid)
        if data is None:
            toast(request, "error", "Só a linha a pagar ou a receber da fatura tem pagamento.")
            return RedirectResponse("/financeiro/movimentos", status_code=303)
        return render(request, "pagamento_form.html", ctx, **data)


@router.post("/financeiro/lancamentos/{rid}/pagamento")
async def pagamento_salvar(request: Request, rid: uuid.UUID):
    import datetime as dt

    from ..addons.mooduo_fatura.servico import pagar_ou_receber

    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            diario = uuid.UUID(form.get("diario_id") or "")
            dia = dt.date.fromisoformat(form.get("data") or "")
            ln = env["fin.movimento_linha"].browse([rid])
            volta = f"/financeiro/movimentos/{ln.movimento_id}" if ln else "/financeiro/movimentos"
            bruto = (form.get("valor") or "").strip()
            valor = Decimal(bruto.replace(".", "").replace(",", ".")) if bruto else None
            pagar_ou_receber(env, rid, diario, dia, valor)
    except Exception as exc:  # noqa: BLE001
        with env_of(ctx) as env:
            data = _pagamento_ctx(env, rid, error=str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc),
                                  diario_sel=form.get("diario_id") or "", data=form.get("data") or "",
                                  valor=form.get("valor") or "")
            if data is None:
                return RedirectResponse("/financeiro/movimentos", status_code=303)
            return render(request, "pagamento_form.html", ctx, **data)
    toast(request, "success", "Baixa feita: o lançamento de banco foi criado e o saldo da parcela foi atualizado.")
    return RedirectResponse(volta, status_code=303)


@router.post("/carrinhos/{rid}/concluir")
def carrinho_concluir(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fatura.servico import concluir_carrinho

    return _acao(request, "ped.carrinho", rid, lambda env, rec: concluir_carrinho(env, rec), "Carrinho concluído.")


@router.post("/carrinhos/{rid}/cancelar")
def carrinho_cancelar(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fatura.servico import cancelar_carrinho

    return _acao(request, "ped.carrinho", rid, lambda env, rec: cancelar_carrinho(env, rec), "Carrinho cancelado.")


@router.post("/carrinhos/{rid}/reabrir")
def carrinho_reabrir(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fatura.servico import reabrir_carrinho

    return _acao(request, "ped.carrinho", rid, lambda env, rec: reabrir_carrinho(env, rec), "Carrinho reaberto.")


def _abrir_carrinho(request: Request, modelo: str, campo: str, rid: uuid.UUID, app: str):
    ctx = load_context(request)
    base = CONFIG[modelo]["base"]
    with env_of(ctx) as env:
        car = env["ped.carrinho"].search(Filter.eq(campo, rid), limit=1)
        destino = f"/carrinhos/{car.id}?app={app}" if car else f"{base}/{rid}"
    if destino.startswith(base):
        toast(request, "info", "Este pedido ainda não tem carrinho. Ele nasce quando o pedido é confirmado.")
    return RedirectResponse(destino, status_code=303)


@router.get("/vendas/{rid}/carrinho")
def venda_carrinho(request: Request, rid: uuid.UUID):
    return _abrir_carrinho(request, "venda.pedido", "venda_id", rid, "vendas")


@router.get("/compras/{rid}/carrinho")
def compra_carrinho(request: Request, rid: uuid.UUID):
    return _abrir_carrinho(request, "compra.pedido", "compra_id", rid, "compras")


@router.get("/vendas/{rid}/faturas")
def venda_faturas(request: Request, rid: uuid.UUID):
    return _abrir_faturas(request, "venda.pedido", "venda_id", rid)


@router.get("/compras/{rid}/faturas")
def compra_faturas(request: Request, rid: uuid.UUID):
    return _abrir_faturas(request, "compra.pedido", "compra_id", rid)


@router.get("/vendas/{rid}/imprimir", response_class=HTMLResponse)
def venda_imprimir(request: Request, rid: uuid.UUID):
    return _imprimir(request, "venda.pedido", rid)


@router.get("/compras/{rid}/imprimir", response_class=HTMLResponse)
def compra_imprimir(request: Request, rid: uuid.UUID):
    return _imprimir(request, "compra.pedido", rid)


def _imprimir(request, modelo: str, rid):
    ctx = load_context(request)
    cfg = CONFIG[modelo]
    with env_of(ctx) as env:
        ped = env[modelo].browse([rid])
        if not ped:
            toast(request, "error", "Pedido não encontrado nesta empresa.")
            return RedirectResponse(cfg["base"], status_code=303)
        from ..addons.mooduo_settings.relatorio import conteudo_do_relatorio

        doc = conteudo_do_relatorio(env, modelo, ped)
        nome = ped.display_name
    return render(request, "relatorio_pagina.html", ctx, titulo=doc["titulo"], nome=nome,
                  rotulo=cfg["title"], base=cfg["base"], corpo=doc["html"], css_pagina=doc["css"],
                  pdf=f"{cfg['base']}/{rid}/pdf")


def _pdf(request, modelo: str, rid):
    ctx = load_context(request)
    cfg = CONFIG[modelo]
    with env_of(ctx) as env:
        ped = env[modelo].browse([rid])
        if not ped:
            toast(request, "error", "Pedido não encontrado nesta empresa.")
            return RedirectResponse(cfg["base"], status_code=303)
        from ..addons.mooduo_settings.relatorio import pdf_do_relatorio

        conteudo, nome = pdf_do_relatorio(env, modelo, ped)
    # A barra do número (PED/2026/00002) não entra em nome de arquivo no Windows.
    # O arquivo sai PED_2026_00002 - <id>.pdf, com o número inteiro e o id.
    arquivo = nome.replace("\\", "_").replace("/", "_").replace('"', "")
    return Response(conteudo, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{arquivo}\"; filename*=UTF-8''{quote(arquivo)}",
    })


@router.get("/vendas/{rid}/pdf")
def venda_pdf(request: Request, rid: uuid.UUID):
    return _pdf(request, "venda.pedido", rid)


@router.get("/compras/{rid}/pdf")
def compra_pdf(request: Request, rid: uuid.UUID):
    return _pdf(request, "compra.pedido", rid)


@router.post("/vendas/{rid}/faturar")
def venda_faturar(request: Request, rid: uuid.UUID):
    return _acao(request, "venda.pedido", rid, faturar_venda, "Fatura de cliente criada em rascunho.",
                 destino=lambda mov: f"/financeiro/movimentos/{mov.id}")


@router.post("/compras/{rid}/confirmar")
def compra_confirmar(request: Request, rid: uuid.UUID):
    return _acao(request, "compra.pedido", rid, confirmar_compra, "Pedido confirmado. A fatura ficou em rascunho.",
                 destino=lambda mov: f"/financeiro/movimentos/{mov.id}" if mov else None)


@router.post("/financeiro/movimentos/{rid}/lancar")
def movimento_lancar(request: Request, rid: uuid.UUID):
    return _acao(request, "fin.movimento", rid, lancar, "Lançamento confirmado.")


@router.post("/financeiro/movimentos/{rid}/cancelar")
def movimento_cancelar(request: Request, rid: uuid.UUID):
    return _acao(request, "fin.movimento", rid, cancelar, "Rascunho cancelado.")


@router.post("/financeiro/movimentos/{rid}/estornar")
def movimento_estornar(request: Request, rid: uuid.UUID):
    return _acao(request, "fin.movimento", rid, estornar_movimento, "Estorno lançado.",
                 destino=lambda mov: f"/financeiro/movimentos/{mov.id}" if mov else None)
