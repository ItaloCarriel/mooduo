"""Devolução de Venda (em Vendas) e Devolução de Compra (em Compras).

A devolução nasce do pedido ou da fatura, com itens e quantidades (até o faturado; na compra, até o recebido). Ela mexe no
estoque, lança a contabilidade, ajusta o financeiro e deixa pronta a nota fiscal de devolução. Nada disso é feito no Estoque.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_fatura import devolucao as DV
from ..addons.mooduo_fatura.servico import FaturaErro
from ..orm import Filter

router = APIRouter()

MODOS = {
    "venda": {"slug": "devolucao-venda", "titulo": "Devolução de Venda", "app": "vendas", "lista": "Devoluções de venda",
              "pedido": "venda.pedido", "pedido_base": "/vendas", "tipo_fatura": "venda", "tipo_dev": "devolucao_venda",
              "quem": "Cliente", "origem": "Pedido de venda", "sentido": "Os itens voltam para o estoque pelo custo da venda."},
    "compra": {"slug": "devolucao-compra", "titulo": "Devolução de Compra", "app": "compras", "lista": "Devoluções de compra",
               "pedido": "compra.pedido", "pedido_base": "/compras", "tipo_fatura": "compra", "tipo_dev": "devolucao_compra",
               "quem": "Fornecedor", "origem": "Pedido de compra", "sentido": "Os itens saem do estoque pelo custo da compra."},
}


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _uuid(valor) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(valor))
    except ValueError:
        return None


def _nota_prevista(env, fatura, itens) -> dict:
    """Mostra, antes de confirmar, o que a nota de devolução vai levar (CFOP, finalidade, NF-e original)."""
    modo = fatura.tipo
    empresa_uf, parceiro_uf = DV._uf(env, fatura.parceiro_id)
    mesma = not empresa_uf or not parceiro_uf or empresa_uf == parceiro_uf
    cfops = sorted({DV.cfop_devolucao(modo, mesma, False)})
    return {"finalidade": "4 (devolução)", "natureza": DV.NATUREZA[modo], "cfops": cfops,
            "chave": DV.chave_da_original(env, fatura), "tipo_operacao": "entrada" if modo == "venda" else "saída"}


def _form(request: Request, modo: str, fatura_id: uuid.UUID, pedido_id: uuid.UUID | None = None):
    env_of, _fe, load_context, render, toast = _web()
    cfg = MODOS[modo]
    ctx = load_context(request)
    volta = f"/{cfg['slug']}"
    with env_of(ctx) as env:
        fatura = env["fin.movimento"].browse([fatura_id])
        if not fatura or fatura.tipo != cfg["tipo_fatura"]:
            toast(request, "error", f"Fatura não encontrada para {cfg['titulo']}.")
            return RedirectResponse(volta, status_code=303)
        if fatura.estado != "lancado" or fatura.estornado or fatura.estorno_de:
            toast(request, "error", "Só a fatura lançada e em vigor tem devolução.")
            return RedirectResponse(f"/financeiro/movimentos/{fatura.id}", status_code=303)
        itens = DV.itens_devolviveis(env, fatura.id)
        anteriores = DV.devolucoes_da_fatura(env, fatura.id)
        parceiro = env["core.parceiro"].browse([fatura.parceiro_id]) if fatura.parceiro_id else None
        dados = {"fatura": {"id": fatura.id, "nome": fatura.nome, "origem": fatura.origem, "total": fatura.valor_total,
                            "data": fatura.data},
                 "parceiro": parceiro.display_name if parceiro else "—",
                 "anteriores": [{"id": m.id, "nome": m.nome, "data": m.data, "valor": m.valor_total, "motivo": m.devolucao_motivo}
                                for m in anteriores],
                 "nota": _nota_prevista(env, fatura, itens)}
    return render(request, "devolucao_form.html", ctx, cfg=cfg, itens=itens, pedido_id=pedido_id, **dados)


def _lista(request: Request, modo: str):
    env_of, _fe, load_context, render, _toast = _web()
    cfg = MODOS[modo]
    ctx = load_context(request)
    with env_of(ctx) as env:
        devs = list(env["fin.movimento"].search(Filter.and_(
            Filter.eq("tipo", cfg["tipo_dev"]), Filter.not_null("devolucao_de_id")), order="data desc, nome desc", limit=200))
        nomes = {}
        for m in devs:
            if m.parceiro_id and m.parceiro_id not in nomes:
                p = env["core.parceiro"].browse([m.parceiro_id])
                nomes[m.parceiro_id] = p.display_name if p else "—"
        linhas = [{"id": m.id, "nome": m.nome, "data": m.data, "parceiro": nomes.get(m.parceiro_id, "—"), "valor": m.valor_total,
                   "motivo": m.devolucao_motivo, "estornada": bool(m.estornado), "original": m.devolucao_de_id} for m in devs]
        faturas = [m for m in env["fin.movimento"].search(Filter.and_(
            Filter.eq("tipo", cfg["tipo_fatura"]), Filter.eq("estado", "lancado"), Filter.is_null("estorno_de")),
            order="data desc, nome desc", limit=60) if not m.estornado]
        para_devolver = []
        for m in faturas[:30]:
            p = env["core.parceiro"].browse([m.parceiro_id]) if m.parceiro_id else None
            para_devolver.append({"id": m.id, "nome": m.nome, "data": m.data, "parceiro": p.display_name if p else "—",
                                  "valor": m.valor_total, "origem": m.origem})
    return render(request, "devolucao_lista.html", ctx, cfg=cfg, devolucoes=linhas, faturas=para_devolver)


async def _criar(request: Request, modo: str, fatura_id: uuid.UUID, pedido_id: uuid.UUID | None):
    env_of, friendly_error, load_context, _render, toast = _web()
    cfg = MODOS[modo]
    ctx = load_context(request)
    form = await request.form()
    itens = {}
    for chave, valor in form.items():
        if chave.startswith("qtd_") and str(valor).strip():
            lid = _uuid(chave[4:])
            if lid:
                itens[lid] = str(valor).strip()
    itens = {k: v for k, v in itens.items() if v.replace(",", ".").strip("0.") != ""}     # campo em branco ou zero: não devolve
    volta = f"/{cfg['slug']}/nova/{fatura_id}" + (f"?pedido={pedido_id}" if pedido_id else "")
    try:
        with env_of(ctx) as env:
            fatura = env["fin.movimento"].browse([fatura_id])
            if not fatura or fatura.tipo != cfg["tipo_fatura"]:
                raise FaturaErro(f"Fatura não encontrada para {cfg['titulo']}.")
            dev = DV.devolver(env, fatura_id, itens, str(form.get("motivo") or ""))
            destino = f"/financeiro/movimentos/{dev.id}"
            nome = dev.nome
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", f"{cfg['titulo']} {nome} lançada: estoque, contabilidade e financeiro atualizados. "
                              "Os dados da nota fiscal de devolução ficaram prontos.")
    request.session["app_origem"] = cfg["app"]
    return RedirectResponse(destino, status_code=303)


def _do_pedido(request: Request, modo: str, rid: uuid.UUID):
    env_of, _fe, load_context, _render, toast = _web()
    cfg = MODOS[modo]
    ctx = load_context(request)
    volta = f"{cfg['pedido_base']}/{rid}"
    with env_of(ctx) as env:
        pedido = env[cfg["pedido"]].browse([rid])
        if not pedido:
            toast(request, "error", "Pedido não encontrado nesta empresa.")
            return RedirectResponse(cfg["pedido_base"], status_code=303)
        faturas = DV.faturas_do_pedido(env, pedido)
    if not faturas:
        toast(request, "error", f"Este pedido ainda não tem fatura lançada. A {cfg['titulo']} sai da fatura lançada.")
        return RedirectResponse(volta, status_code=303)
    return RedirectResponse(f"/{cfg['slug']}/nova/{faturas[0].id}?pedido={rid}", status_code=303)


@router.get("/devolucao-venda", response_class=HTMLResponse)
def lista_venda(request: Request):
    return _lista(request, "venda")


@router.get("/devolucao-compra", response_class=HTMLResponse)
def lista_compra(request: Request):
    return _lista(request, "compra")


@router.get("/vendas/{rid}/devolucao")
def venda_do_pedido(request: Request, rid: uuid.UUID):
    return _do_pedido(request, "venda", rid)


@router.get("/compras/{rid}/devolucao")
def compra_do_pedido(request: Request, rid: uuid.UUID):
    return _do_pedido(request, "compra", rid)


@router.get("/devolucao-venda/nova/{fid}", response_class=HTMLResponse)
def venda_form(request: Request, fid: uuid.UUID, pedido: str = ""):
    return _form(request, "venda", fid, _uuid(pedido))


@router.get("/devolucao-compra/nova/{fid}", response_class=HTMLResponse)
def compra_form(request: Request, fid: uuid.UUID, pedido: str = ""):
    return _form(request, "compra", fid, _uuid(pedido))


@router.post("/devolucao-venda/nova/{fid}")
async def venda_criar(request: Request, fid: uuid.UUID, pedido: str = ""):
    return await _criar(request, "venda", fid, _uuid(pedido))


@router.post("/devolucao-compra/nova/{fid}")
async def compra_criar(request: Request, fid: uuid.UUID, pedido: str = ""):
    return await _criar(request, "compra", fid, _uuid(pedido))
