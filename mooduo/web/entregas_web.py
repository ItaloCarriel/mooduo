"""App Entregas: painel (``/entregas``) e a janela "Registrar entrega/recebimento" por item. Só existe com o módulo
``mooduo_entregas`` instalado (e ligado para a empresa: ``guarda_modulos``).

A lista e o formulário do carrinho são os genéricos (``records``, ``/carrinhos``); as ações de concluir, cancelar e
reabrir ficam em ``fatura_web``. O registro usa ``registrar_no_carrinho`` de ``mooduo_fatura.servico``: as validações
de quantidade (nem negativa, nem acima do pedido) e o recálculo da situação são as de lá.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..addons.mooduo_entregas import acesso as AC
from ..addons.mooduo_entregas import painel as PN
from ..addons.mooduo_fatura.servico import FaturaErro, registrar_no_carrinho
from ..orm import Filter
from .app import env_of, friendly_error, load_context, render, toast

router = APIRouter()


def _qtd(v) -> str:
    """2 → "2"; 2.5 → "2,5" (quantidade sem zeros sobrando)."""
    d = Decimal(str(v or 0)).normalize()
    if d == d.to_integral():
        d = d.quantize(Decimal(1))
    return f"{d:f}".replace(".", ",")


def _numero(txt) -> Decimal | None:
    """Quantidade digitada em pt-BR: 1,5 e 1.000,5 (ponto de milhar com vírgula decimal) ou 1.5. Só o ponto com grupos de
    três ("1.500") é ambíguo (mil e quinhentos ou um e meio?) e é recusado. Vazio é "nada a registrar neste item"."""
    t = (txt or "").strip().replace(" ", "")
    if not t:
        return None
    if not re.fullmatch(r"-?[\d.]*,?\d*", t) or not re.search(r"\d", t):
        raise FaturaErro(f"Quantidade inválida: {txt}.")
    if "," in t:
        # Com vírgula, o ponto só pode ser separador de milhar (1.000,5); "1.2,5" e "1.2.3,4" são erro de digitação.
        if not re.fullmatch(r"-?(\d{1,3}(\.\d{3})+|\d*),\d+", t):
            raise FaturaErro(f"Quantidade inválida: {txt}. Use vírgula só para decimais (1,5) e ponto só para milhar (1.000,5).")
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):
        raise FaturaErro(f"Quantidade ambígua: {txt}. Use vírgula para decimais (1,5) e escreva mil sem ponto (1000).")
    try:
        return Decimal(t)
    except Exception:  # noqa: BLE001
        raise FaturaErro(f"Quantidade inválida: {txt}.") from None


def _conferir_aberto(estado: str) -> None:
    if estado not in PN.EM_ABERTO:
        raise FaturaErro("Só dá para registrar em carrinho pendente ou parcial."
                         + (" Reabra antes." if estado == "cancelado" else ""))


@router.get("/entregas", response_class=HTMLResponse)
def painel(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        if not AC.pode_registrar(env):              # o app some da grade de quem não tem o grupo; o endereço também
            raise HTTPException(404, "Sem acesso ao app Entregas")
        d = PN.resumo(env)
    return render(request, "entregas_painel.html", ctx, d=d)


def _registrar_ctx(env, rid, **extra) -> dict | None:
    car = env["ped.carrinho"].browse([rid])
    if not car:
        return None
    entrega = car.tipo == "entrega"
    parceiro = env["core.parceiro"].browse([car.parceiro_id]) if car.parceiro_id else None
    itens = list(env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id), order="sequencia, id"))
    data = {
        "car": {"id": str(car.id), "nome": car.nome or "Carrinho", "estado": car.estado, "entrega": entrega,
                "parceiro": parceiro.display_name if parceiro else ""},
        "titulo": "Registrar entrega" if entrega else "Registrar recebimento",
        "feito": "Entregue" if entrega else "Recebido",
        "itens": [{"id": str(i.id), "descricao": i.descricao or "", "quantidade": _qtd(i.quantidade),
                   "feita": _qtd(i.quantidade_feita), "pendente": _qtd(i.pendente),
                   "aberto": Decimal(str(i.pendente or 0)) > 0} for i in itens],
        "valores": {}, "error": None, "fragment": False,
        "action": f"/entregas/carrinhos/{car.id}/registrar",
        "voltar": f"/carrinhos/{car.id}",
    }
    data.update(extra)
    return data


@router.get("/entregas/carrinhos/{rid}/registrar", response_class=HTMLResponse)
def registrar_form(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    modal = request.query_params.get("modal") == "1"
    with env_of(ctx) as env:
        data = _registrar_ctx(env, rid, fragment=modal)
        if data is None:
            toast(request, "error", "Carrinho não encontrado nesta empresa.")
            return RedirectResponse("/carrinhos", status_code=303)
        try:
            AC.conferir(env, "registrar")
            _conferir_aberto(data["car"]["estado"])
        except FaturaErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse(data["voltar"], status_code=303)
        if modal:
            data["action"] += "?modal=1"
        return render(request, "entregas_registrar.html", ctx, **data)


@router.post("/entregas/carrinhos/{rid}/registrar")
async def registrar_salvar(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    modal = request.query_params.get("modal") == "1"
    form = await request.form()
    valores = {k[2:]: str(v) for k, v in form.items() if k.startswith("q_")}
    try:
        with env_of(ctx) as env:
            car = env["ped.carrinho"].browse([rid])
            if not car:
                raise FaturaErro("Carrinho não encontrado nesta empresa.")
            AC.conferir(env, "registrar")
            _conferir_aberto(car.estado)
            do_carrinho = {str(i.id) for i in env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id))}
            quantidades = {}
            for iid, txt in valores.items():
                if iid not in do_carrinho:
                    raise FaturaErro("Item que não é deste carrinho.")
                n = _numero(txt)
                if n is None or n == 0:
                    continue
                if n < 0:                    # desfazer o que foi registrado é correção: fica com o Administrador
                    raise FaturaErro("Informe quanto saiu ou chegou agora (maior que zero).")
                quantidades[uuid.UUID(iid)] = n
            if not quantidades:
                raise FaturaErro("Informe a quantidade de pelo menos um item.")
            registrar_no_carrinho(env, car, quantidades)
            situacao = env["ped.carrinho"].browse([rid]).estado
    except Exception as exc:  # noqa: BLE001
        erro = str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc)
        with env_of(ctx) as env:
            data = _registrar_ctx(env, rid, error=erro, valores=valores, fragment=modal)
            if data is None:
                toast(request, "error", erro)
                return RedirectResponse("/carrinhos", status_code=303)
            if modal:
                data["action"] += "?modal=1"
            resp = render(request, "entregas_registrar.html", ctx, **data)
            resp.status_code = 422
            return resp
    toast(request, "success", {"concluido": "Tudo registrado: carrinho concluído.",
                               "parcial": "Registrado. Ainda falta parte dos itens."}.get(situacao, "Registrado."))
    return JSONResponse({"ok": True}) if modal else RedirectResponse(f"/carrinhos/{rid}", status_code=303)
