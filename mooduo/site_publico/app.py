"""Servidor do site público: serve a publicação atual (pasta ``<raiz>/<número>/``, ponteiro ``<raiz>/atual``).

Não tem login, não tem sessão e não fala com o banco. Só os nomes de arquivo da lista abaixo são servidos; o caminho
da URL nunca vira caminho de arquivo. Sem publicação, responde 503 com a página de manutenção.
"""

from __future__ import annotations

import os
import pathlib
import re

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

RAIZ = pathlib.Path(os.environ.get("MOODUO_SITE_SNAPSHOT_DIR", "/app/data/site"))
PAGINAS = {"/": "home.html", "/planos": "planos.html", "/contato": "contato.html",
           "/privacidade": "privacidade.html", "/termos": "termos.html"}
ARQUIVOS = {"/robots.txt": ("robots.txt", "text/plain; charset=utf-8"),
            "/sitemap.xml": ("sitemap.xml", "application/xml; charset=utf-8"),
            "/site.css": ("site.css", "text/css; charset=utf-8")}
MANUTENCAO = ('<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" '
              'content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="10">'
              "<title>Mooduo · Em manutenção</title></head><body><h1>Estamos atualizando o site.</h1>"
              "<p>Volte daqui a pouco. A página recarrega sozinha.</p></body></html>")
CSP = ("default-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'self'; "
       "frame-ancestors 'none'; base-uri 'none'")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def pasta_atual() -> pathlib.Path | None:
    try:
        numero = (RAIZ / "atual").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not re.fullmatch(r"\d{1,9}", numero):
        return None
    pasta = RAIZ / numero
    return pasta if pasta.is_dir() else None


@app.middleware("http")
async def cabecalhos(request, call_next):
    resposta = await call_next(request)
    resposta.headers.setdefault("X-Content-Type-Options", "nosniff")
    resposta.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resposta.headers.setdefault("Content-Security-Policy", CSP)
    return resposta


@app.get("/health")
def saude():
    pasta = pasta_atual()
    return JSONResponse({"ok": True, "publicacao": pasta.name if pasta else None})


@app.get("/{caminho:path}")
def pagina(caminho: str):
    chave = "/" + caminho.strip("/") if caminho.strip("/") else "/"
    pasta = pasta_atual()
    if pasta is None:
        return HTMLResponse(MANUTENCAO, status_code=503, headers={"Retry-After": "600"})
    if chave in PAGINAS:
        arquivo, tipo = PAGINAS[chave], "text/html; charset=utf-8"
    elif chave in ARQUIVOS:
        arquivo, tipo = ARQUIVOS[chave]
    else:
        arquivo, tipo = "404.html", "text/html; charset=utf-8"
    caminho_arquivo = pasta / arquivo
    if not caminho_arquivo.is_file():
        return HTMLResponse("Página não encontrada.", status_code=404)
    status = 404 if arquivo == "404.html" else 200
    return FileResponse(caminho_arquivo, media_type=tipo, status_code=status,
                        headers={"Cache-Control": "public, max-age=300"})
