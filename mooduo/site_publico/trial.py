"""Formulário público para solicitar teste. Nenhuma fila privilegiada ou SMTP no site."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import pathlib
import re
import stat
import time
from html import escape
from urllib.parse import parse_qs
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from mooduo.integrations.br_lookup import ConsultaErro, cnpj_valido, consultar_cnpj
from mooduo.site_publico.catalogo import MODULOS

router = APIRouter()
ORIGIN = "https://mooduo.com.br"
ENDPOINT = "https://cloud.mooduo.com.br/internal/trials"
MODULES = frozenset({
    "mooduo_pos_retail", "mooduo_pos_restaurant", "mooduo_service", "mooduo_petshop",
    "mooduo_website", "mooduo_ecommerce", "mooduo_entregas", "mooduo_locacao",
    "mooduo_ponto", "mooduo_3d",
})
RAMOS = {
    "varejo": "Varejo", "varejo.vestuario": "Loja de roupas", "varejo.petshop": "Pet shop",
    "varejo.oficina": "Oficina", "varejo.refrigeracao": "Refrigeração",
    "restaurante": "Restaurante", "servicos.salao": "Salão de beleza",
    "servicos.barbearia": "Barbearia", "servicos": "Serviços",
}
UF = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
HASH = re.compile(r"[0-9a-f]{64}")
COOKIE = "__Host-mooduo-trial"
MAX_BODY = 8192
ASSETS = pathlib.Path(__file__).resolve().parent / "estatico"
_LIMITES: dict[tuple, list[float]] = {}


def _e(v) -> str:
    return escape(str(v), quote=True)


def configuracao():
    """Falha fechada: ativação explícita, destino fixo e segredo somente de arquivo."""
    if os.environ.get("MOODUO_SITE_TRIAL_ENABLED") != "1":
        return None
    if os.environ.get("MOODUO_SITE_TRIAL_URL") != ENDPOINT:
        return None
    permitidos = frozenset(os.environ.get("MOODUO_SITE_TRIAL_MODULES", "").split(",")) - {""}
    if not permitidos or not permitidos <= MODULES:
        return None
    try:
        caminho = pathlib.Path(os.environ["MOODUO_SITE_TRIAL_TOKEN_FILE"])
        if not caminho.is_absolute() or caminho.is_symlink():
            return None
        info = caminho.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 512:
            return None
        token = caminho.read_text(encoding="ascii").strip()
    except (KeyError, OSError, UnicodeError):
        return None
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", token):
        return None
    return token, permitidos


def legal():
    from mooduo.site_publico.app import pasta_atual

    pasta = pasta_atual()
    if not pasta:
        return None
    try:
        if not all((pasta / f).is_file() for f in ("privacidade.html", "termos.html")):
            return None
        revisoes = json.loads((pasta / "aceite.json").read_text(encoding="utf-8"))["trial_consent"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(revisoes, dict) or set(revisoes) != {"privacy", "terms"}:
        return None
    return revisoes if all(isinstance(v, str) and HASH.fullmatch(v) for v in revisoes.values()) else None


def _assinatura(token, nonce, instante, revisoes):
    texto = f"mooduo-site-trial-v1:{nonce}:{instante}:{revisoes['privacy']}:{revisoes['terms']}"
    return hmac.new(token.encode(), texto.encode(), hashlib.sha256).hexdigest()


def _csrf(token, nonce, revisoes):
    instante = str(int(time.time()))
    return instante + "." + _assinatura(token, nonce, instante, revisoes)


def _nonce_valido(nonce):
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
        return False
    return UUID(nonce).version == 4


def _validar_csrf(request, token, revisoes, enviado):
    nonce = request.cookies.get(COOKIE, "")
    if request.headers.get("origin") != ORIGIN or not _nonce_valido(nonce):
        return False
    try:
        instante, assinatura = enviado.split(".", 1)
        idade = time.time() - int(instante)
    except (ValueError, AttributeError):
        return False
    return (0 <= idade <= 1800 and HASH.fullmatch(assinatura)
            and hmac.compare_digest(assinatura, _assinatura(token, nonce, instante, revisoes)))


def _limite(request, acao, maximo):
    ip = request.client.host if request.client else "desconhecido"
    agora = time.monotonic()
    # Sem confiar em X-Forwarded-For arbitrário; ajuste de proxy é da implantação.
    if len(_LIMITES) >= 4096:
        for chave in list(_LIMITES):
            if not any(agora - t < 600 for t in _LIMITES[chave]):
                del _LIMITES[chave]
        if len(_LIMITES) >= 4096 and (ip, acao) not in _LIMITES:
            return False
    chave = (ip, acao)
    recentes = [t for t in _LIMITES.get(chave, []) if agora - t < 600]
    _LIMITES[chave] = recentes
    if len(recentes) >= maximo:
        return False
    recentes.append(agora)
    return True


async def _form(request):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/x-www-form-urlencoded":
        raise ValueError("Envio inválido.")
    corpo = bytearray()
    async for pedaco in request.stream():
        corpo.extend(pedaco)
        if len(corpo) > MAX_BODY:
            raise ValueError("Dados excedem o limite.")
    return parse_qs(corpo.decode("utf-8"), keep_blank_values=True, max_num_fields=50)


def _um(form, nome, limite=160, *, obrigatorio=True):
    vals = form.get(nome, [])
    if len(vals) > 1:
        raise ValueError("Envio inválido.")
    texto = vals[0].strip() if vals else ""
    if len(texto) > limite or any(ord(c) < 32 or ord(c) == 127 for c in texto):
        raise ValueError("Confira o campo " + nome + ".")
    if obrigatorio and not texto:
        raise ValueError("Preencha o campo " + nome + ".")
    return texto


def validar(form, permitidos, revisoes, nonce):
    entrada = _um(form, "cnpj", 18)
    cnpj = re.sub(r"[^0-9]", "", entrada)
    if not re.fullmatch(r"[0-9./-]+", entrada) or not cnpj_valido(cnpj):
        raise ValueError("CNPJ inválido. Confira os 14 números.")
    uf = _um(form, "uf", 2).upper()
    ramo = _um(form, "ramo", 40)
    if uf not in UF or ramo not in RAMOS:
        raise ValueError("Selecione a UF e o ramo da empresa.")
    tel = re.sub(r"[^0-9]", "", _um(form, "telefone", 25))
    if not 10 <= len(tel) <= 13:
        raise ValueError("Informe o WhatsApp com DDD.")
    email = _um(form, "email").lower()
    if not EMAIL.fullmatch(email) or len(email) > 160:
        raise ValueError("Confira o e-mail informado.")
    modulos = form.get("modules", [])
    if not modulos or len(modulos) != len(set(modulos)) or not set(modulos) <= permitidos:
        raise ValueError("Selecione ao menos um dos apps disponíveis.")
    if _um(form, "aceite", 1, obrigatorio=False) != "1":
        raise ValueError("Aceite os Termos de uso e a Política de privacidade.")
    razao = _um(form, "razao_social")
    nome = _um(form, "nome", 120)
    if len(razao) < 2 or len(nome) < 2:
        raise ValueError("Confira o nome e a razão social.")
    return {
        "company": {"cnpj": cnpj, "razao_social": razao,
                    "nome_fantasia": _um(form, "nome_fantasia", obrigatorio=False),
                    "uf": uf, "municipio": _um(form, "municipio"), "ramo": ramo, "telefone": tel},
        "modules": sorted(modulos),
        "owner": {"nome": nome, "email": email},
        "consent_revision": revisoes,
        "idempotency_key": nonce,
    }


def encaminhar(payload, token):
    """Servidor para servidor: destino fixo, TLS verificado, sem redirects nem retry cego."""
    try:
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as cli:
            with cli.stream("POST", ENDPOINT, json=payload, headers={"Authorization": "Bearer " + token}) as resp:
                if resp.status_code != 202:
                    return False
                dados = bytearray()
                for parte in resp.iter_bytes():
                    dados.extend(parte)
                    if len(dados) > 2048:
                        return False
                valor = json.loads(dados)
        return (isinstance(valor, dict) and valor.get("accepted") is True
                and isinstance(valor.get("request_id"), str) and bool(HASH.fullmatch(valor["request_id"])))
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def _pagina(corpo, status=200):
    html = ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Teste grátis · Mooduo</title><link rel="stylesheet" href="/tema.css">'
            '<link rel="stylesheet" href="/site.css"><link rel="stylesheet" href="/teste.css">'
            '<script defer src="/teste.js"></script></head><body>'
            '<header class="topo"><div class="contenedor topo-linha">'
            '<a class="marca" href="/"><svg class="marca-simbolo" viewBox="0 0 54 28" aria-hidden="true">'
            '<rect x="0" y="2" width="24" height="24" rx="6" fill="currentColor"/>'
            '<rect x="32" y="4" width="20" height="20" rx="4.5" fill="none" stroke="currentColor" stroke-width="4"/>'
            '</svg><span>Mooduo</span></a><a href="/entrar">Já tem conta? Entrar</a></div></header>'
            f'<main class="contenedor trial-area">{corpo}</main></body></html>')
    return HTMLResponse(html, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin",
                                                            "X-Robots-Tag": "noindex, nofollow"})


def _aviso(titulo, texto, status):
    return _pagina(f'<section class="trial-msg"><h1>{_e(titulo)}</h1><p>{_e(texto)}</p>'
                   '<p><a class="botao" href="/teste">Voltar ao cadastro</a> <a href="/contato">Fale com a Mooduo</a></p></section>',
                   status)


def _campo(nome, rotulo, *, opcional=False, tipo="text", maximo=160, autocomplete="off"):
    req = "" if opcional else " required"
    return (f'<label for="{nome}">{rotulo}{"" if opcional else " *"}</label>'
            f'<input id="{nome}" name="{nome}" type="{tipo}" autocomplete="{autocomplete}" maxlength="{maximo}"{req}>')


def _formulario(csrf, permitidos):
    ufs = "".join(f'<option value="{u}">{u}</option>' for u in sorted(UF))
    ramos = "".join(f'<option value="{k}">{_e(v)}</option>' for k, v in RAMOS.items())
    apps = "".join(f'<label class="trial-app"><input type="checkbox" name="modules" value="{_e(c)}">'
                   f'<span><strong>{_e(n)}</strong><small>{_e(d)}</small></span></label>'
                   for _, itens in MODULOS for c, n, d in itens if c in permitidos)
    return (
        '<div class="trial-layout"><aside class="trial-side"><p class="rotulo">Teste grátis</p>'
        '<h1>Teste a Mooduo por 3 dias</h1><p>Sem cartão de crédito. Use um ambiente exclusivo de homologação.</p>'
        '<ol><li>Confirme pelo e-mail.</li><li>Crie a sua senha.</li><li>Use com os seus dados.</li></ol></aside>'
        '<section class="trial-wizard"><ol class="trial-steps" aria-label="Etapas">'
        '<li aria-current="step">1 Empresa</li><li>2 Apps</li><li>3 Acesso</li></ol>'
        '<form method="post" action="/teste" id="trial-form">'
        f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        '<div hidden><label>Deixe vazio<input name="website" tabindex="-1" autocomplete="off"></label></div>'
        '<fieldset data-step="1"><legend>Dados da empresa</legend><div class="trial-fields">'
        + _campo("cnpj", "CNPJ", maximo=18)
        + '<button type="button" class="trial-secondary" id="consultar">Consultar CNPJ</button>'
        '<p id="consulta-status" role="status">Confira os dados ou preencha manualmente.</p>'
        + _campo("razao_social", "Razão social") + _campo("nome_fantasia", "Nome fantasia", opcional=True)
        + _campo("municipio", "Município") + '<label for="uf">UF *</label><select name="uf" id="uf" required>'
        '<option value="">Selecione</option>' + ufs + '</select></div></fieldset>'
        '<fieldset data-step="2"><legend>Qual é o seu ramo?</legend>'
        f'<label for="ramo">Ramo *</label><select id="ramo" name="ramo" required><option value="">Selecione</option>{ramos}</select>'
        '<h2>Escolha os apps</h2><div class="trial-apps">' + apps + '</div>'
        '<p id="app-count" role="status">Selecione ao menos um app.</p>'
        '<p>Sempre incluídos: Catálogo, Clientes e Configurações.</p></fieldset>'
        '<fieldset data-step="3"><legend>Dados de acesso</legend><div class="trial-fields">'
        + _campo("nome", "Seu nome", maximo=120, autocomplete="name")
        + _campo("email", "E-mail", tipo="email", autocomplete="email")
        + _campo("telefone", "WhatsApp", tipo="tel", maximo=25, autocomplete="tel")
        + '</div><p>O endereço do seu ambiente será enviado por e-mail depois da confirmação.</p>'
        '<label class="trial-accept"><input type="checkbox" name="aceite" value="1" required>'
        '<span>Li e aceito os <a href="/termos" target="_blank" rel="noopener">Termos de uso</a> e a '
        '<a href="/privacidade" target="_blank" rel="noopener">Política de privacidade</a>.</span></label>'
        '<p>Usamos esses dados para criar o seu teste e falar com você sobre ele.</p></fieldset>'
        '<p id="trial-error" role="alert"></p><div class="trial-actions">'
        '<button type="button" id="trial-back" class="trial-secondary" hidden>Voltar</button>'
        '<button type="button" id="trial-next" class="botao" hidden>Continuar</button>'
        '<button type="submit" id="trial-submit" class="botao">Criar meu teste</button></div></form></section></div>'
    )


@router.get("/teste")
def teste(request: Request):
    cfg, revisoes = configuracao(), legal()
    if not cfg or not revisoes:
        return _aviso("Teste grátis em preparação", "Ainda não é possível criar um ambiente. Fale com a Mooduo para conhecer o sistema.", 503)
    token, permitidos = cfg
    nonce = request.cookies.get(COOKIE, "")
    if not _nonce_valido(nonce):
        nonce = uuid4().hex
    resposta = _pagina(_formulario(_csrf(token, nonce, revisoes), permitidos))
    resposta.set_cookie(COOKIE, nonce, secure=True, httponly=True, samesite="strict", max_age=1800, path="/")
    return resposta


@router.post("/teste")
async def solicitar(request: Request):
    cfg, revisoes = configuracao(), legal()
    if not cfg or not revisoes:
        return _aviso("Teste indisponível", "Tente novamente mais tarde.", 503)
    token, permitidos = cfg
    if not _limite(request, "solicitar", 5):
        return _aviso("Muitas solicitações", "Aguarde alguns minutos antes de continuar.", 429)
    try:
        form = await _form(request)
        if not _validar_csrf(request, token, revisoes, _um(form, "csrf", 100)):
            return _aviso("Sessão expirada", "Reabra o cadastro para conferir os termos vigentes.", 403)
        if _um(form, "website", 100, obrigatorio=False):
            return _aviso("Não foi possível continuar", "Reabra o cadastro e confira os campos.", 422)
        payload = validar(form, permitidos, revisoes, request.cookies[COOKIE])
    except (ValueError, UnicodeError) as exc:
        # Validador próprio retorna somente mensagens fixas; não exibir erro bruto de parser HTTP.
        msg = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else "Confira os dados."
        if not (msg.startswith(("CNPJ inválido", "Confira", "Preencha", "Selecione", "Informe", "Aceite",
                               "Envio inválido", "Dados excedem"))):
            msg = "Confira os dados."
        return _aviso("Confira os dados", msg, 422)
    if not await run_in_threadpool(encaminhar, payload, token):
        return _aviso("Não foi possível confirmar a solicitação",
                      "Aguarde. Não há confirmação de criação; tente novamente sem enviar dados diferentes.", 503)
    resposta = _pagina('<section class="trial-msg"><h1>Confira seu e-mail</h1>'
                       '<p>Se a solicitação puder prosseguir, você receberá as instruções de confirmação por e-mail. '
                       'Confira também a caixa de spam.</p><p>O ambiente não foi criado nesta página.</p>'
                       '<a class="botao" href="/">Voltar ao início</a></section>', 202)
    resposta.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    return resposta


@router.post("/teste/cnpj")
async def consulta(request: Request):
    cfg, revisoes = configuracao(), legal()
    if not cfg or not revisoes:
        return JSONResponse({"erro": "Consulta indisponível. Preencha manualmente."}, 503)
    if not _limite(request, "cnpj", 10):
        return JSONResponse({"erro": "Aguarde ou preencha manualmente."}, 429)
    try:
        form = await _form(request)
        if not _validar_csrf(request, cfg[0], revisoes, _um(form, "csrf", 100)):
            return JSONResponse({"erro": "Sessão expirada."}, 403)
        cnpj = re.sub(r"[^0-9]", "", _um(form, "cnpj", 18))
        if not cnpj_valido(cnpj):
            raise ValueError("CNPJ")
        dados = await run_in_threadpool(consultar_cnpj, cnpj)
        # Não retornar telefone, e-mail, endereço ou dados pessoais do provedor.
        chaves = ("razao_social", "nome_fantasia", "municipio", "uf")
        return JSONResponse({k: str(dados.get(k) or "")[:160] for k in chaves},
                            headers={"Cache-Control": "no-store"})
    except ConsultaErro:
        return JSONResponse({"erro": "Não conseguimos consultar o CNPJ agora. Preencha os dados manualmente."}, 503)
    except (ValueError, UnicodeError):
        return JSONResponse({"erro": "Confira os 14 números do CNPJ."}, 422)


@router.get("/teste.css")
def css():
    return FileResponse(ASSETS / "teste.css", media_type="text/css; charset=utf-8")


@router.get("/teste.js")
def js():
    return FileResponse(ASSETS / "teste.js", media_type="application/javascript; charset=utf-8")
