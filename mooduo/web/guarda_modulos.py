"""Guarda por empresa: módulo desligado para a empresa ativa não existe para ela (404), como módulo não instalado.

Numa instalação com perfil (``segmentos.PERFIS``), os endereços dos apps que o perfil esconde também respondem 404.

Fica por dentro do SessionMiddleware (precisa saber quem está logado e qual empresa está ativa). Quem não está logado
passa direto: as telas públicas (mesa por QR, aprovação de orçamento) e o login decidem sozinhos.
"""

from __future__ import annotations

import logging
import uuid

log = logging.getLogger("mooduo.modulos")


def empresa_ativa(conn, session: dict) -> uuid.UUID | None:
    """Empresa ativa da sessão (a escolhida no topo ou a padrão do usuário)."""
    uid = session.get("uid") if session else None
    if not uid:
        return None
    cid = session.get("company_id")
    if cid:
        try:
            return uuid.UUID(str(cid))
        except ValueError:
            pass
    row = conn.execute("SELECT company_id FROM core_user WHERE id = %s", (uid,)).fetchone()
    return row[0] if row else None


def caminho_oculto(path: str, prefixos) -> bool:
    return any(path == p or path.startswith(p + "/") for p in prefixos)


def _oculto_pelo_perfil(path: str, A) -> bool:
    """Instalação com perfil (ex.: base central da Mooduo): os endereços dos apps escondidos não existem (404)."""
    from ..addons.mooduo_core import segmentos

    fresco, nome = segmentos.perfil_em_cache()
    if fresco and not nome:
        return False                      # sem perfil (clientes e demonstrações): nenhum custo além disto
    try:
        if fresco:
            prefixos = segmentos.PERFIS.get(nome, {}).get("prefixos_ocultos", ())
        else:
            with A.db.init_pool().connection() as conn:
                prefixos = segmentos.prefixos_ocultos(conn)
    except Exception:  # noqa: BLE001 — na dúvida deixa passar (a rota tem as guardas dela)
        log.debug("perfil da instalação indisponível", exc_info=True)
        return False
    return caminho_oculto(path, prefixos)


def modulo_do_caminho(path: str, apps: list[dict]) -> str | None:
    for a in apps:
        if any(path == p or path.startswith(p + "/") for p in a.get("prefixes", ())):
            return a.get("module")
    return None


class ModulosDaEmpresaMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or "session" not in scope:
            return await self.app(scope, receive, send)
        path = scope.get("path") or "/"
        if path.startswith(("/static", "/design", "/health", "/api/")) or not scope["session"].get("uid"):
            return await self.app(scope, receive, send)
        from ..addons.mooduo_core import segmentos
        from . import app as A

        # Usuário do portal (cliente externo): só o chat (e sair). Qualquer outro endereço volta para /chat —
        # a cerca de dados fica no ORM (orm/acesso.py) e no serviço do chat (canais.py).
        if not (path == "/chat" or path.startswith("/chat/") or path in ("/login", "/logout")
                or path.startswith("/s/")):
            try:
                with A.db.init_pool().connection() as conn:
                    linha = conn.execute("SELECT portal AND NOT is_admin FROM core_user WHERE id = %s AND ativo",
                                         (scope["session"]["uid"],)).fetchone()
                portal = bool(linha and linha[0])
            except Exception:  # noqa: BLE001 — sem a coluna portal ou banco indisponível: segue o fluxo normal
                log.debug("guarda do portal indisponível", exc_info=True)
                portal = False
            if portal:
                from fastapi.responses import RedirectResponse

                return await RedirectResponse("/chat", status_code=303)(scope, receive, send)

        if _oculto_pelo_perfil(path, A):
            from fastapi.responses import HTMLResponse

            from .errors import error_page

            resp = HTMLResponse(error_page("-", 404), status_code=404)
            return await resp(scope, receive, send)
        modulo = modulo_do_caminho(path, A.APPS)
        if modulo in segmentos.OPCIONAIS:
            try:
                with A.db.init_pool().connection() as conn:
                    cid = empresa_ativa(conn, scope["session"])
                    fora = modulo in segmentos.desligados(conn, cid)
            except Exception:  # noqa: BLE001 — na dúvida deixa passar (a rota tem as guardas dela)
                log.debug("guarda de módulos por empresa indisponível", exc_info=True)
                fora = False
            if fora and not (modulo == "mooduo_mcp" and path == "/integracoes/mcp"
                             and scope.get("method") == "GET"):
                from fastapi.responses import HTMLResponse

                from .errors import error_page

                resp = HTMLResponse(error_page("-", 404), status_code=404)
                return await resp(scope, receive, send)
        return await self.app(scope, receive, send)
