"""Servidor do site público: serve a publicação atual (pasta ``<raiz>/<número>/``, ponteiro ``<raiz>/atual``).

Não tem login, não tem sessão e não fala com o banco. Só os nomes de arquivo da lista abaixo são servidos; o caminho
da URL nunca vira caminho de arquivo. Sem publicação, responde 503 com a página de manutenção.
"""

from __future__ import annotations

import os
import pathlib
import re

import json
import time
import uuid
from html import escape

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from mooduo.site_publico.trial import router as trial_router

from . import chat_publico, cloud_intake

RAIZ = pathlib.Path(os.environ.get("MOODUO_SITE_SNAPSHOT_DIR", "/app/data/site"))
# Pasta com permissão de escrita (separada do snapshot, que é só leitura): cada envio do formulário vira um JSON aqui.
ENTRADA = pathlib.Path(os.environ.get("MOODUO_SITE_ENTRADA_DIR", "/app/data/entrada"))
LIMITE_ENVIOS = 5                  # por IP, na janela
# Mesma lista de paginas.FONTES_ARQUIVOS (este app não importa o módulo: fica sem dependências do sistema).
FONTES_ARQUIVOS = ("Sora-Variable.ttf", "IBMPlexSans-Regular.woff2", "IBMPlexSans-Medium.woff2",
                   "IBMPlexSans-SemiBold.woff2")
JANELA_SEGUNDOS = 600
_ENVIOS: dict[str, list[float]] = {}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Endereço de página: "/" (o arquivo index.html) ou um nome curto, que vira "<nome>.html" (ver paginas._arquivo).
CLOUD_PAGINA_RE = re.compile(r"^/(?:blog|secoes)/[a-z0-9]+(?:-[a-z0-9]+)*$")
MODULO_RE = re.compile(r"^/modulos/[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
IMAGEM_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(?:png|jpg|webp)$")
PAGINA_RE = re.compile(r"^/(?:[a-z][a-z0-9]*(?:-[a-z0-9]+)*)?$")
ARQUIVOS = {"/robots.txt": ("robots.txt", "text/plain; charset=utf-8"),
            "/sitemap.xml": ("sitemap.xml", "application/xml; charset=utf-8"),
            "/site.css": ("site.css", "text/css; charset=utf-8"),
            "/tema.css": ("tema.css", "text/css; charset=utf-8"),
            "/aceite.json": ("aceite.json", "application/json; charset=utf-8"),
            "/cloud-site.css": ("cloud-site.css", "text/css; charset=utf-8"),
            "/cloud-intake.js": ("cloud-intake.js", "text/javascript; charset=utf-8")}
MANUTENCAO = ('<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" '
              'content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="10">'
              "<title>Mooduo · Em manutenção</title></head><body><h1>Estamos atualizando o site.</h1>"
              "<p>Volte daqui a pouco. A página recarrega sozinha.</p></body></html>")
CSP = ("default-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'self'; "
       "frame-ancestors 'none'; base-uri 'none'")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

# Rotas explícitas antes do catch-all de snapshots.
app.include_router(trial_router)
app.include_router(cloud_intake.router)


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


def _limpo(valor: str, limite: int) -> str:
    return _CONTROLE.sub("", (valor or "")).strip()[:limite]


def _dentro_do_limite(ip: str, agora: float) -> bool:
    if len(_ENVIOS) > 10000:                  # memória: esquece os IPs antigos de vez em quando
        _ENVIOS.clear()
    recentes = [t for t in _ENVIOS.get(ip, []) if agora - t < JANELA_SEGUNDOS]
    if len(recentes) >= LIMITE_ENVIOS:
        _ENVIOS[ip] = recentes
        return False
    recentes.append(agora)
    _ENVIOS[ip] = recentes
    return True


def _pagina_simples(titulo: str, texto: str, status: int) -> HTMLResponse:
    corpo = (f'<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
             f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(titulo)}</title>'
             '<link rel="stylesheet" href="/site.css"></head><body><main class="contenedor pagina-aviso">'
             f'<h1>{escape(titulo)}</h1><p>{escape(texto)}</p><p><a class="botao" href="/">Voltar ao início</a></p>'
             "</main></body></html>")
    return HTMLResponse(corpo, status_code=status)


@app.post("/contato/envio")
async def contato_envio(request: Request):
    """Recebe o formulário de contato. Sem login e sem banco: grava um JSON na pasta de entrada, e o sistema importa."""
    if os.environ.get("MOODUO_SITE_CLOUD_ENABLED") == "1":
        return _pagina_simples("Canal comercial em preparação", "Não foi possível enviar sua mensagem agora. Tente novamente mais tarde.", 503)
    form = await request.form()
    if _limpo(str(form.get("website") or ""), 200):
        return _pagina_simples("Recebemos sua mensagem", "Obrigado.", 200)     # campo-armadilha preenchido: é robô
    ip = request.client.host if request.client else "desconhecido"
    if not _dentro_do_limite(ip, time.monotonic()):
        return _pagina_simples("Muitos envios", "Aguarde alguns minutos e tente de novo.", 429)
    nome = _limpo(str(form.get("nome") or ""), 120)
    email = _limpo(str(form.get("email") or ""), 160)
    telefone = _limpo(str(form.get("telefone") or ""), 20)
    digitos = re.sub(r"\D", "", telefone)
    if not nome or not _EMAIL.match(email) or not (10 <= len(digitos) <= 13):
        return _pagina_simples("Confira os dados", "Informe nome, e-mail válido e WhatsApp com DDD.", 422)
    if str(form.get("aceite") or "") != "1":
        return _pagina_simples("Falta o aceite", "Marque a caixa de concordância com a Política de privacidade.", 422)
    pasta = pasta_atual()
    aceite = pasta / "aceite.json" if pasta else None
    if aceite is None or not aceite.is_file():
        return _pagina_simples("Site em atualização", "O formulário volta em instantes.", 503)
    try:
        versao = json.loads(aceite.read_text(encoding="utf-8")).get("versao_texto") or ""
    except (OSError, ValueError):                 # aceite.json ilegível: o site está sendo publicado de novo
        return _pagina_simples("Site em atualização", "O formulário volta em instantes.", 503)
    envio = {"nome": nome, "email": email, "telefone": telefone,
             "empresa": _limpo(str(form.get("empresa") or ""), 120),
             "mensagem": _limpo(str(form.get("mensagem") or ""), 1000),
             "versao_texto": versao, "ip": ip, "navegador": _limpo(request.headers.get("user-agent", ""), 200),
             "recebido_em": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    ENTRADA.mkdir(parents=True, exist_ok=True)
    tmp = ENTRADA / f"{uuid.uuid4().hex}.tmp"
    tmp.write_text(json.dumps(envio, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, tmp.with_suffix(".json"))            # só aparece para o sistema depois de inteiro
    return _pagina_simples("Recebemos sua mensagem", "Obrigado. Responderemos pelo WhatsApp ou pelo e-mail.", 200)


@app.get("/health")
def saude():
    pasta = pasta_atual()
    return JSONResponse({"ok": True, "publicacao": pasta.name if pasta else None})


chat_publico.registrar(app, pasta_atual)


@app.get("/{caminho:path}")
def pagina(caminho: str):
    chave = "/" + caminho.strip("/") if caminho.strip("/") else "/"
    pasta = pasta_atual()
    if pasta is None:
        return HTMLResponse(MANUTENCAO, status_code=503, headers={"Retry-After": "600"})
    if chave.startswith("/fontes/"):             # fontes da identidade: só os nomes de FONTES_ARQUIVOS
        nome = chave[len("/fontes/"):]
        if nome not in FONTES_ARQUIVOS:
            return HTMLResponse("Arquivo não encontrado.", status_code=404)
        arquivo_fonte = pasta / "fontes" / nome
        if not arquivo_fonte.is_file():
            return HTMLResponse("Arquivo não encontrado.", status_code=404)
        tipo_fonte = "font/ttf" if nome.endswith(".ttf") else "font/woff2"
        return FileResponse(arquivo_fonte, media_type=tipo_fonte, headers={"Cache-Control": "public, max-age=86400"})
    if chave.startswith("/img/"):                 # imagem da publicação: só nomes gerados pelo sistema
        nome = chave[len("/img/"):]
        if not IMAGEM_RE.match(nome):
            return HTMLResponse("Imagem não encontrada.", status_code=404)
        arquivo_img = pasta / "img" / nome
        if not arquivo_img.is_file():
            return HTMLResponse("Imagem não encontrada.", status_code=404)
        tipo_img = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[nome.rsplit(".", 1)[1]]
        return FileResponse(arquivo_img, media_type=tipo_img, headers={"Cache-Control": "public, max-age=86400"})
    if chave in ARQUIVOS:
        arquivo, tipo = ARQUIVOS[chave]
    elif ((MODULO_RE.fullmatch(chave) or CLOUD_PAGINA_RE.fullmatch(chave)) and len(chave) <= 80):
        arquivo, tipo = chave[1:] + ".html", "text/html; charset=utf-8"
    elif PAGINA_RE.match(chave):
        arquivo, tipo = ("index.html" if chave == "/" else chave[1:] + ".html"), "text/html; charset=utf-8"
    else:
        arquivo, tipo = "404.html", "text/html; charset=utf-8"
    caminho_arquivo = pasta / arquivo
    if not caminho_arquivo.is_file():          # página que não está nesta publicação: a página 404 do site
        arquivo, tipo = "404.html", "text/html; charset=utf-8"
        caminho_arquivo = pasta / arquivo
        if not caminho_arquivo.is_file():
            return HTMLResponse("Página não encontrada.", status_code=404)
    status = 404 if arquivo == "404.html" else 200
    if arquivo.endswith(".html"):
        com_chat = chat_publico.pagina_com_chat(caminho_arquivo, status)
        if com_chat is not None:
            return com_chat
    return FileResponse(caminho_arquivo, media_type=tipo, status_code=status,
                        headers={"Cache-Control": "public, max-age=300"})
