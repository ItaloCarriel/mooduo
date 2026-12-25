"""Prazo de acesso do ERP de avaliação. Inativo em instalações normais.

O worker escreve a ativação em diretório montado somente para leitura.
Não lê cookie, banco, cabeçalho de aprovação ou relógio do navegador.
O isolamento de rede e a revogação da rota são camadas independentes.
"""
from __future__ import annotations

import json
import os
import re
import stat
import time
from pathlib import Path

from starlette.responses import PlainTextResponse

from .cookie_seguro import _com_secure
from .trial_policy import MODULOS_TRIAL, parse_modulos, permitido


DURACAO = 72 * 3600
ARQUIVO = Path("/run/mooduo-trial/activation.json")
SLUG = re.compile(r"teste-[0-9a-f]{32}")


def _pares(pares):
    d = {}
    for k, v in pares:
        if k in d:
            raise ValueError("Ativação inválida.")
        d[k] = v
    return d


def ler_ativacao(path=ARQUIVO):
    # O app não é o dono do arquivo. O diretório é bind mount somente leitura.
    parent = path.parent.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0 or parent.st_mode & 0o022
            or not os.statvfs(path.parent).f_flag & os.ST_RDONLY):
        raise ValueError("Diretório de ativação inválido.")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o222 or not 1 <= s.st_size <= 512:
            raise ValueError("Ativação inválida.")
        b = f.read(513)
    if len(b) > 512:
        raise ValueError("Ativação inválida.")
    return json.loads(b, object_pairs_hook=_pares)


def prazo_valido(d, slug, agora):
    return (type(d) is dict and set(d) == {"slug", "inicio", "expira"}
            and d["slug"] == slug
            and type(d["inicio"]) is int and type(d["expira"]) is int
            and 0 < d["inicio"] <= agora < d["expira"]
            and d["expira"] - d["inicio"] == DURACAO)


class TrialGuard:
    def __init__(self, app, *, slug, modulos=frozenset(), ler=ler_ativacao, agora=time.time):
        if not isinstance(slug, str) or not SLUG.fullmatch(slug):
            raise RuntimeError("Identidade da avaliação inválida.")
        if not isinstance(modulos, frozenset) or not modulos <= MODULOS_TRIAL:
            raise RuntimeError("Módulos de avaliação inválidos.")
        self.modulos = modulos
        self.app, self.slug, self.ler, self.agora = app, slug, ler, agora

    def _permitir(self):
        try:
            return prazo_valido(self.ler(), self.slug, self.agora())
        except (OSError, ValueError, TypeError):
            return False

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            # Nenhuma conexão perene consegue sobreviver ao vencimento por essa via.
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        hosts = [v for k, v in scope.get("headers", []) if k.lower() == b"host"]
        # Health interno do contêiner para o provisionador, não via proxy público.
        if (scope.get("path") == "/health" and scope.get("method") in {"GET", "HEAD"}
                and hosts == [b"127.0.0.1:8080"]
                and (scope.get("client") or ("", 0))[0] == "127.0.0.1"):
            await self.app(scope, receive, send)
            return
        if (scope.get("scheme") != "https" or scope.get("root_path")
                or hosts != [(self.slug + ".mooduo.com.br").encode()] or not self._permitir()):
            await PlainTextResponse("Ambiente de avaliação indisponível. Entre em contato com a Mooduo.",
                                    status_code=403, headers={"Cache-Control": "no-store"})(scope, receive, send)
            return
        if not permitido(scope, self.modulos):
            await PlainTextResponse("Esta função não está disponível na avaliação.",
                                    status_code=403, headers={"Cache-Control": "no-store"})(scope, receive, send)
            return

        async def enviar(message):
            # Uma rota nativa pode responder com cache privado; não deixar
            # um navegador reutilizar uma resposta de avaliação após vencer.
            if message["type"] == "http.response.start":
                message = dict(message)
                # A avaliação só aceita HTTPS. Mesmo que o middleware interno
                # esteja configurado para diagnóstico local (cookie nunca Secure),
                # não deixar o navegador enviar sessão/CSRF por HTTP.
                message["headers"] = [(k, _com_secure(v) if k.lower() == b"set-cookie" else v)
                                      for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        await self.app(scope, receive, enviar)


def instalar_trial_guard(app, env=None):
    env = os.environ if env is None else env
    flag = env.get("MOODUO_CLOUD_TRIAL", "0")
    slug = env.get("MOODUO_CLOUD_TENANT", "")
    if flag == "0" and not slug.startswith("teste-"):
        return
    if (flag != "1" or not SLUG.fullmatch(slug)
            or env.get("MOODUO_AMBIENTE_FISCAL") != "homologacao"
            or env.get("MOODUO_SEED_DEMO") != "0"
            or env.get("MOODUO_RELAY_INTERVAL_SECONDS") != "0"
            or env.get("MOODUO_SCHEDULER_INTERVAL_SECONDS") != "0"
            or env.get("MOODUO_EMAIL_ENVIO_REAL") != "0"):
        raise RuntimeError("Configuração de avaliação insegura; ERP não iniciado.")
    try:
        modulos = parse_modulos(env.get("MOODUO_CLOUD_TRIAL_MODULES"))
    except ValueError as exc:
        raise RuntimeError("Módulos de avaliação obrigatórios; ERP não iniciado.") from exc
    app.add_middleware(TrialGuard, slug=slug, modulos=modulos)
