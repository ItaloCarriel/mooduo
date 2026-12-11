"""Moldura única para a área do cliente e os websites públicos."""
from __future__ import annotations


def base_publica(request, chave: str) -> str:
    from .site_web import chave_do_host

    return "" if chave_do_host(request.url.hostname or "") == chave else f"/s/{chave}"


def nav(base: str, autenticado: bool = False, csrf: str = "") -> dict:
    return {
        "conta_url": f"{base}/conta",
        "sair_url": f"{base}/conta/sair",
        "autenticado": autenticado,
        "csrf": csrf if autenticado else "",
    }


def atualizar_nav(request, env, site, contexto: dict) -> None:
    """Consulta somente a identidade validada deste site. Não cria sessão de visitante."""
    from .portal_web import csrf_atual, identidade_atual

    autenticado = bool(identidade_atual(request, env, site))
    contexto["portal_nav"] = nav(
        contexto["base"], autenticado, csrf_atual(request, site, criar=True) if autenticado else "",
    )


def sem_cache(resposta):
    """HTML dependente de autenticação nunca deve entrar no cache compartilhado."""
    resposta.headers["Cache-Control"] = "private, no-store"
    resposta.headers.add_vary_header("Cookie")
    return resposta


def render_portal(request, chave, env, site, *, titulo, portal, autenticado=False, csrf="", status=200):
    from ..addons.mooduo_website.servico import resolver_publico
    from .site_web import _contexto, _web

    home = resolver_publico(env, site, "/")
    versao = (home or {}).get("versao")
    base = base_publica(request, chave)
    contexto = _contexto(
        env, site, [], versao.tema if versao else {}, [], [], base=base,
        midia_base=f"{base}/midia", titulo=titulo,
        descricao="", palavras="", indexar=False, preview=False,
    )
    contexto.update(portal=portal, portal_nav=nav(base, autenticado, csrf))
    _, _, render, _ = _web()
    resposta = render(request, "site_publico.html", None, **contexto)
    resposta.status_code = status
    resposta.headers["Referrer-Policy"] = "no-referrer"
    return sem_cache(resposta)
