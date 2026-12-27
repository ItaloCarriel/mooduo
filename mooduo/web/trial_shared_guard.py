"""Guarda por sessão já autenticada, diferente da guarda global por container."""
from starlette.responses import PlainTextResponse

from .. import trial_shared
from ..orm.env import AccessError
from .cookie_seguro import _com_secure, modo
from .trial_policy import permitido


class SharedTrialGuard:
    def __init__(self, app, *, buscar):
        self.app, self.buscar = app, buscar

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        sessao = scope.get("session")
        if not sessao or not sessao.get("uid"):
            return await self.app(scope, receive, send)
        try:
            grant = self.buscar(sessao["uid"])
            trial_shared.validar_sessao(grant, sessao)
        except Exception:  # noqa: BLE001 - falha de fonte/estado não é licença
            sessao.clear()
            return await self._negar(scope, receive, send)
        if grant is None:
            return await self.app(scope, receive, send)
        hosts = [v for k, v in scope.get("headers", ()) if k.lower() == b"host"]
        if (scope["type"] == "websocket" or scope.get("scheme") != "https" or scope.get("root_path")
                or hosts != [b"homologacao.mooduo.com.br"] or not permitido(scope, grant.modulos)):
            return await self._negar(scope, receive, send)

        async def enviar(message):
            if message["type"] == "http.response.start":
                message = dict(message)
                message["headers"] = [(k, _com_secure(v) if k.lower() == b"set-cookie" else v)
                                      for k, v in message.get("headers", ()) if k.lower() != b"cache-control"]
                message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        return await self.app(scope, receive, enviar)

    @staticmethod
    async def _negar(scope, receive, send):
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        return await PlainTextResponse("Esta função ou avaliação não está disponível.",
                                       status_code=403, headers={"Cache-Control": "no-store"})(scope, receive, send)


def buscar_grant(usuario):
    from .. import db

    with db.init_pool().connection() as conn:
        return trial_shared.ler(conn, usuario)


def instalar(app):
    if trial_shared.modo_lab():
        # SessionMiddleware emite cookies fora desta guarda, inclusive no
        # primeiro login. Exigir Secure na camada externa antes de iniciar.
        if modo() != "sempre":
            raise RuntimeError("Avaliação compartilhada exige MOODUO_COOKIE_SECURE=sempre.")
        app.add_middleware(SharedTrialGuard, buscar=buscar_grant)


def validar_contexto_sessao(conn, sessao):
    if trial_shared.modo_lab():
        try:
            grant = trial_shared.ler(conn, sessao.get("uid"))
            trial_shared.validar_sessao(grant, sessao)
        except AccessError:
            sessao.clear()
            raise
