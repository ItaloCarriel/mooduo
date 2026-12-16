"""Servidor do site público. Lê o snapshot em disco. A única escrita é o lead do contato e do teste.

Sem sessão de ERP, sem login. Não envia e-mail.
"""

from __future__ import annotations

import os
import re
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from mooduo.site_publico import paginas as P
from mooduo.site_publico import textos as T

_LIMITE: dict[str, list[float]] = {}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _pasta() -> Path:
    return Path(os.environ.get("MOODUO_SITE_DIR") or "var/site-mooduo") / "atual"


def _snap() -> dict:
    arq = _pasta() / "dados.json"
    if not arq.is_file():
        return {"sem_dados": True, "dados": {}, "empresa": {}, "planos": [], "teste_ativo": True, "teste_dias": 3}
    import json
    return json.loads(arq.read_text(encoding="utf-8"))


def _arquivo(nome: str) -> str | None:
    arq = _pasta() / nome
    if arq.is_file():
        return arq.read_text(encoding="utf-8")
    return None


def _ip(request: Request) -> str:
    return (request.client.host if request.client else "") or ""


def _limite(ip: str) -> bool:
    agora = time.time()
    janela = [t for t in _LIMITE.get(ip, []) if agora - t < 600]
    if len(janela) >= 8:
        _LIMITE[ip] = janela
        return False
    janela.append(agora)
    _LIMITE[ip] = janela
    return True


def _token(request: Request) -> str:
    return request.cookies.get("mo_csrf") or secrets.token_urlsafe(24)


def _confere_csrf(request: Request, form) -> bool:
    cookie = request.cookies.get("mo_csrf") or ""
    return bool(cookie) and secrets.compare_digest(cookie, str(form.get("csrf") or ""))


def _tempo_ok(form) -> bool:
    minimo = float(os.environ.get("MOODUO_SITE_TEMPO_MINIMO", "2") or 0)
    try:
        ts = float(form.get("ts") or 0)
    except ValueError:
        return minimo <= 0
    return (time.time() - ts) >= minimo


def _cabecalhos(resp: Response, *, cache: str) -> Response:
    resp.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    resp.headers["Cache-Control"] = cache
    resp.headers["X-Robots-Tag"] = "index, follow"
    return resp


def _html(corpo: str, status: int = 200, *, cache: str = "public, max-age=60") -> HTMLResponse:
    return _cabecalhos(HTMLResponse(corpo, status_code=status), cache=cache)


def _com_csrf(dados: dict, token: str) -> dict:
    dados = dict(dados)
    dados["csrf"] = token
    dados["ts"] = str(int(time.time()))
    return dados


def _marcar(request: Request, resp: Response, token: str) -> Response:
    if request.cookies.get("mo_csrf") != token:
        resp.set_cookie("mo_csrf", token, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    return resp


def criar_app() -> FastAPI:
    app = FastAPI(title="Mooduo", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/site.css")
    def css():
        texto = _arquivo("site.css") or ""
        return _cabecalhos(Response(texto, media_type="text/css"), cache="public, max-age=3600")

    @app.get("/site.js")
    def js():
        texto = _arquivo("site.js") or ""
        return _cabecalhos(Response(texto, media_type="text/javascript"), cache="public, max-age=3600")

    @app.get("/")
    def inicio():
        pronto = _arquivo("index.html")
        if not pronto:
            return _html(P.manutencao(), 503, cache="no-store")
        return _html(pronto)

    @app.get("/planos")
    def planos():
        return _html(_arquivo("planos.html") or P.planos(_snap()))

    @app.get("/privacidade")
    def privacidade():
        return _html(_arquivo("privacidade.html") or P.legal(_snap(), "privacidade"))

    @app.get("/termos")
    def termos():
        return _html(_arquivo("termos.html") or P.legal(_snap(), "termos"))

    @app.get("/contato")
    def contato_get(request: Request):
        token = _token(request)
        return _marcar(request, _html(P.contato(_com_csrf(_snap(), token)), cache="no-store"), token)

    @app.post("/contato")
    async def contato_post(request: Request):
        form = await request.form()
        token = _token(request)
        snap = _com_csrf(_snap(), token)
        if form.get("website"):
            return _html(P.contato(snap, ok=True), cache="no-store")
        if not _confere_csrf(request, form) or not _tempo_ok(form):
            return _html(P.contato(snap, aviso="Não conseguimos enviar agora. Fale pelo WhatsApp ou e-mail."), cache="no-store")
        if not _limite(_ip(request)):
            return _html(P.contato(snap, aviso="Muitas tentativas. Tente de novo em alguns minutos ou fale pelo WhatsApp."),
                         cache="no-store")
        valores = {k: str(form.get(k) or "") for k in ("nome", "email", "whatsapp", "empresa", "ramo", "plano", "mensagem")}
        if form.get("aceite"):
            valores["aceite"] = "1"
        erros = _erros_contato(valores)
        if erros:
            return _html(P.contato(snap, valores=valores, erros=erros), cache="no-store")
        try:
            _gravar_lead(request, valores, origem="site")
        except Exception:  # noqa: BLE001 — a pessoa vê o contato alternativo; o erro não vaza
            return _html(P.contato(snap, valores=valores,
                                   aviso="Não conseguimos enviar agora. Fale pelo WhatsApp ou e-mail."), cache="no-store")
        return _html(P.contato(snap, ok=True), cache="no-store")

    @app.get("/entrar")
    def entrar_get(request: Request, ident: str = ""):
        token = _token(request)
        endereco = ident if ident and "@" not in ident and P.slug_valido(ident) else ""
        return _marcar(request, _html(P.entrar(_com_csrf(_snap(), token), valor=ident, endereco=endereco), cache="no-store"), token)

    @app.post("/entrar")
    async def entrar_post(request: Request):
        form = await request.form()
        token = _token(request)
        snap = _com_csrf(_snap(), token)
        ident = str(form.get("ident") or "").strip().lower()
        if not _confere_csrf(request, form):
            return _html(P.entrar(snap, valor=ident, erro="Recarregue a página e tente de novo."), cache="no-store")
        if "@" in ident:
            if not _EMAIL.match(ident):
                return _html(P.entrar(snap, valor=ident, erro="Confira o e-mail."), cache="no-store")
            if not _limite(_ip(request)):
                return _html(P.entrar(snap, valor=ident, erro="Muitas tentativas. Tente de novo em alguns minutos."),
                             cache="no-store")
            return _html(P.entrar(snap, enviado=ident), cache="no-store")
        if not P.slug_valido(ident):
            return _html(P.entrar(snap, valor=ident,
                                  erro="Não encontramos esse endereço. Confira ou entre com o seu e-mail."),
                         cache="no-store")
        return RedirectResponse(f"https://{ident}.mooduo.com.br/login", status_code=303)

    @app.get("/teste")
    def teste(request: Request):
        token = _token(request)
        return _marcar(request, _html(P.pagina(_snap(), "Teste grátis | Mooduo", _teste_html(_com_csrf(_snap(), token)),
                                               descricao="Teste a Mooduo por 3 dias.",
                                               canon="https://mooduo.com.br/teste"), cache="no-store"), token)

    @app.get("/sitemap.xml")
    def sitemap():
        texto = _arquivo("sitemap.xml") or ""
        return _cabecalhos(Response(texto, media_type="application/xml"), cache="public, max-age=60")

    @app.get("/robots.txt")
    def robots():
        texto = _arquivo("robots.txt") or "User-agent: *\nAllow: /\n"
        return _cabecalhos(PlainTextResponse(texto), cache="public, max-age=60")

    @app.get("/saude")
    def saude():
        return _cabecalhos(PlainTextResponse("ok" if (_pasta() / "index.html").is_file() else "sem-publicacao"),
                           cache="no-store")

    @app.api_route("/{resto:path}", methods=["GET"])
    def faltou(resto: str):
        if resto.startswith("teste/"):
            return _html(P.nao_encontrada(_snap()), 404, cache="no-store")
        return _html(_arquivo("404.html") or P.nao_encontrada(_snap()), 404, cache="no-store")

    return app


def _erros_contato(valores: dict) -> dict:
    erros = {}
    nome = valores.get("nome", "").strip()
    if len(nome) < 2 or len(nome) > 120:
        erros["nome"] = "Use de 2 a 120 caracteres."
    if not _EMAIL.match(valores.get("email", "").strip()):
        erros["email"] = "Confira o e-mail."
    digitos = re.sub(r"\D", "", valores.get("whatsapp", ""))
    if digitos.startswith("55") and len(digitos) > 11:
        digitos = digitos[2:]
    if len(digitos) not in (10, 11):
        erros["whatsapp"] = "Use 10 ou 11 dígitos."
    if len(valores.get("mensagem", "")) > 2000:
        erros["mensagem"] = "Até 2.000 caracteres."
    if not valores.get("aceite"):
        erros["aceite"] = "Marque o consentimento para enviar."
    return erros


def _gravar_lead(request: Request, valores: dict, *, origem: str) -> None:
    """Abre a base central e grava o lead. Sem MOODUO_SITE_GRAVAR, só valida (o teste liga a gravação)."""
    if os.environ.get("MOODUO_SITE_GRAVAR") != "1":
        return
    from mooduo import db
    from mooduo.addons.mooduo_institucional.servico import contato_do_site
    from mooduo.config import settings
    from mooduo.orm import Environment

    company = os.environ.get("MOODUO_SITE_COMPANY_ID") or ""
    with db.connect(settings) as conn:
        node_id, tag = db.node_identity(conn)
        import uuid
        cid = uuid.UUID(company) if company else conn.execute("SELECT id FROM core_company LIMIT 1").fetchone()[0]
        with conn.transaction():
            env = Environment(conn, user_id=None, company_id=cid, company_ids=(cid,), node_id=node_id, node_tag=tag)
            env.apply_db_context()
            contato_do_site(env, {"nome": valores.get("nome"), "email": valores.get("email"),
                                  "telefone": valores.get("whatsapp"), "empresa": valores.get("empresa"),
                                  "ramo": valores.get("ramo") or None, "mensagem": valores.get("mensagem"),
                                  "plano_interesse": valores.get("plano") or None},
                            ip=_ip(request), navegador=request.headers.get("user-agent", "")[:300], origem=origem)


def _teste_html(dados: dict) -> str:
    dias = int((dados.get("dados") or {}).get("teste_dias") or 3)
    return (
        '<main class="mo-teste"><aside><h2>Teste a Mooduo por '
        f'{dias} dias</h2><p>Depois deste passo: confirme no e-mail, crie a sua senha e use com os seus dados.</p>'
        '<p class="mo-nota">A consulta pública do CNPJ ainda não está ligada. Preencha os dados da empresa.</p></aside>'
        '<form class="mo-form" method="get" action="/teste">'
        '<p class="mo-passos"><span class="mo-agora" aria-current="step">1 Empresa</span>'
        '<span>2 Apps</span><span>3 Acesso</span></p>'
        '<p class="mo-rotulo">Passo 1 de 3</p>'
        '<label class="mo-campo"><span>CNPJ <span class="mo-req">*</span></span>'
        '<input name="cnpj" inputmode="numeric" placeholder="00.000.000/0000-00"></label>'
        '<p class="mo-aviso">Não conseguimos consultar o CNPJ agora. Preencha os dados abaixo para continuar.</p>'
        '<label class="mo-campo"><span>Razão social <span class="mo-req">*</span></span><input name="razao"></label>'
        '<label class="mo-campo"><span>Nome fantasia</span><input name="fantasia"></label>'
        f'<p class="mo-nota">{T.SEMPRE}</p></form></main>'
    )


app = criar_app()
