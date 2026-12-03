"""Computador do PDV: reconhece o navegador (cookie), mostra o painel na tela do PDV e barra quem não pode operar o caixa.

Visitar o PDV **não** cadastra computador: o cadastro nasce do botão "Vincular este computador" do caixa
(``pdv_caixas_web``). Aqui só se reconhece o token que já foi vinculado.

O ``guarda`` entra como dependência do roteador do PDV (``pdv_web``). O controle só vale quando a empresa liga
``pdv.controle_terminal`` e algum caixa já tem computador vinculado (``terminal.controle_ativo``).
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, Request

from ..addons.mooduo_pos_base import terminal as T

# Telas e ações que não pedem computador vinculado (o service worker, a lista de caixas que registra o computador)
_LIVRES = ("/pdv", "/pdv/", "/pdv/sw.js", "/pdv/manifest.webmanifest", "/pdv/offline")


def _web():
    from .app import env_of, load_context, toast

    return env_of, load_context, toast


def token_do_pedido(request: Request) -> str | None:
    return request.cookies.get(T.COOKIE) or None


def ip_do_pedido(request: Request) -> str:
    return request.client.host if request.client else ""


def garantir_cookie(request: Request, response, token: str) -> None:
    """Guarda o token no navegador (10 anos). Só mexe no cookie se ele ainda não é este. Sem token, não faz nada."""
    if not token or request.cookies.get(T.COOKIE) == token:
        return
    response.set_cookie(T.COOKIE, token, max_age=10 * 365 * 86400, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https", path="/")


def _uuid(valor):
    try:
        return uuid.UUID(str(valor))
    except (ValueError, TypeError):
        return None


def _caixa_do_pedido(env, request: Request, form=None):
    """O caixa que a chamada quer usar: pelo caminho (caixa, venda ou item) ou pelo formulário de abertura."""
    pp = request.path_params
    if pp.get("caixa_id"):
        return _uuid(pp["caixa_id"])
    if pp.get("venda_id"):
        venda = env["pos.venda"].browse([_uuid(pp["venda_id"])]) if _uuid(pp["venda_id"]) else None
        return venda.caixa_id if venda else None
    if pp.get("item_id"):
        item = env["pos.venda_item"].browse([_uuid(pp["item_id"])]) if _uuid(pp["item_id"]) else None
        venda = env["pos.venda"].browse([item.venda_id]) if item else None
        return venda.caixa_id if venda else None
    if form is not None and form.get("caixa_id"):
        return _uuid(form.get("caixa_id"))
    return None


async def guarda(request: Request) -> None:
    """Recusa a chamada do PDV vinda de um computador que não pode operar aquele caixa."""
    caminho = request.url.path
    if caminho in _LIVRES:
        return
    env_of, load_context, toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        return                                    # a própria tela explica que falta escolher a loja
    form = None
    if request.method == "POST" and caminho == "/pdv/abrir":
        form = await request.form()
    with env_of(ctx) as env:
        motivo = T.verificar_acesso(env, token_do_pedido(request), _caixa_do_pedido(env, request, form))
    if not motivo:
        return
    if caminho.startswith("/pdv/api/") or "application/json" in request.headers.get("accept", ""):
        raise HTTPException(403, motivo)
    toast(request, "error", motivo)
    raise HTTPException(303, motivo, headers={"Location": "/pdv"})


def painel(request: Request, env, ctx: dict) -> dict:
    """Situação deste computador para a tela inicial do PDV. Reconhece o computador; nunca cadastra."""
    T.garantir_numeracao(env)
    token = token_do_pedido(request)
    ip = ip_do_pedido(request)
    terminal = T.reconhecer_terminal(env, token, request.headers.get("user-agent", ""), ip)
    meu = T.caixa_do_terminal(env, terminal) if terminal is not None else None
    return {
        "token": token if terminal is not None else "", "registrado": terminal is not None,
        "id": str(terminal.id) if terminal is not None else "", "nome": terminal.nome if terminal is not None else "",
        "estado": terminal.estado if terminal is not None else "",
        "navegador": (terminal.navegador or "") if terminal is not None else "",
        "ativo": T.controle_ativo(env), "admin": bool(ctx["user"].get("is_admin")),
        "caixa_id": str(meu.id) if meu else "", "caixa": f"{meu.codigo} {meu.nome}" if meu else "",
        "caixa_aberto": bool(meu and T.caixa_esta_aberto(env, meu.id)),
        "serie": meu.serie_nfce if meu else None, "aviso_ip": T.aviso_de_ip(meu, ip) if meu else None,
    }


def filtrar_caixas(info: dict, caixas: list[dict]) -> list[dict]:
    """Com o controle ligado, o computador vê só o caixa dele; sem vínculo, nenhum."""
    if not info["ativo"]:
        return caixas
    return [c for c in caixas if c["id"] == info["caixa_id"]]


def vincular_ao_criar(request: Request, env, ctx: dict, caixa) -> None:
    """Quem cria um caixa a partir de um computador já vinculado antes e hoje livre passa a operá-lo (administrador)."""
    if not ctx["user"].get("is_admin"):
        return
    terminal = T.achar_terminal(env, token_do_pedido(request))
    if terminal is None or terminal.estado == "bloqueado" or T.caixa_do_terminal(env, terminal) is not None:
        return
    T.vincular(env, terminal.id, caixa.id)
