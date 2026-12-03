"""Guarda por empresa: módulo desligado para a empresa ativa não existe para ela (404), como módulo não instalado.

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

        modulo = modulo_do_caminho(path, A.APPS)
        if modulo in segmentos.OPCIONAIS:
            try:
                with A.db.init_pool().connection() as conn:
                    cid = empresa_ativa(conn, scope["session"])
                    fora = modulo in segmentos.desligados(conn, cid)
            except Exception:  # noqa: BLE001 — na dúvida deixa passar (a rota tem as guardas dela)
                log.debug("guarda de módulos por empresa indisponível", exc_info=True)
                fora = False
            if fora:
                from fastapi.responses import HTMLResponse

                from .errors import error_page

                resp = HTMLResponse(error_page("-", 404), status_code=404)
                return await resp(scope, receive, send)
        return await self.app(scope, receive, send)
