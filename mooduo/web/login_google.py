"""Entrar com o Google (OAuth 2.0 / OpenID Connect) na tela de login.

Fluxo (authorization code):
* ``GET /login/google`` guarda um ``state`` aleatório na sessão e manda o navegador
  para o Google (``scope=openid email profile``).
* ``GET /login/google/callback`` confere o ``state``, troca o código pelo ID token
  direto com o Google (com o client secret, que nunca sai do servidor), valida a
  assinatura do ID token contra as chaves públicas do Google (JWKS) e exige
  ``email_verified``. Quem já tem usuário com ``login`` igual ao e-mail entra; quem
  não tem ganha a conta na hora (senha aleatória inutilizável, sem ser admin) na
  empresa configurada. A sessão aberta é a mesma do login por senha, inclusive a
  etapa de 2FA quando o usuário a tem (ou quando é obrigatória para admin).

Configuração (Configurações › Site › Entrar com o Google; só administrador altera):
* Interruptor ``acesso.google_habilitado`` (nasce ligado), Client ID
  (``acesso.google_client_id``) e Client Secret (``acesso.google_client_secret``,
  segredo: nunca volta para a tela nem para log). Botão só aparece com o
  interruptor ligado E as credenciais presentes; desligado, o botão some e as
  rotas fecham, mesmo com credenciais no servidor.
* ``acesso.google_empresa_id`` (opcional): empresa em que a conta nova entra.
  Sem ela, a primeira empresa ativa (matriz antes de filial, depois nome).
* ``acesso.google_dominios`` (opcional): domínios de e-mail que podem CRIAR conta
  (separados por vírgula, ex.: ``empresa.com.br``). Quem já tem usuário entra de
  qualquer domínio; vazio = qualquer conta Google cria conta.

Precedência: **a tela manda; a variável de ambiente é reserva** para quem já
configurou pelo ``.env`` (``MOODUO_GOOGLE_CLIENT_ID``/``_CLIENT_SECRET``,
``MOODUO_GOOGLE_EMPRESA_ID``, ``MOODUO_GOOGLE_DOMINIOS``). As credenciais valem
em par: o par da tela, se completo; senão o par do ambiente — nunca mistura
Client ID de um lugar com o segredo do outro. Empresa e domínios: valor da tela
se informado, senão o do ambiente.
* ``MOODUO_GOOGLE_REDIRECT_URI`` (opcional, só ambiente): fixa o redirect URI
  quando o endereço público difere do que o servidor enxerga (proxy/túnel). Sem
  ela, é montado do endereço da requisição + ``/login/google/callback``.
"""

from __future__ import annotations

import base64
import hmac
import json
import logging
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from .. import db
from ..security import hash_password

log = logging.getLogger("mooduo.login")

router = APIRouter()

URL_AUTORIZACAO = "https://accounts.google.com/o/oauth2/v2/auth"
URL_TOKEN = "https://oauth2.googleapis.com/token"
URL_JWKS = "https://www.googleapis.com/oauth2/v3/certs"
EMISSORES = frozenset({"accounts.google.com", "https://accounts.google.com"})
CHAVE_STATE = "google_state"

ERRO_GENERICO = "Não foi possível entrar com o Google. Tente de novo ou entre com usuário e senha."
ERRO_CANCELADO = "Entrada com o Google cancelada. Você pode tentar de novo ou entrar com usuário e senha."
ERRO_EMAIL_NAO_VERIFICADO = ("O e-mail dessa conta Google não está verificado. "
                             "Verifique o e-mail no Google ou entre com usuário e senha.")
ERRO_CONTA_DESATIVADA = "Este usuário está desativado. Fale com o administrador do Mooduo."
ERRO_DOMINIO = "Contas novas com esse domínio de e-mail não são aceitas aqui. Fale com o administrador do Mooduo."
ERRO_SEM_EMPRESA = "Ainda não há empresa cadastrada para receber a conta nova. Fale com o administrador do Mooduo."


# ------------------------------------------------------------------ configuração
@dataclass(frozen=True)
class _Config:
    habilitado: bool
    client_id: str
    client_secret: str
    empresa_id: str
    dominios: frozenset[str]

    @property
    def ativo(self) -> bool:
        """Botão e rotas só com o interruptor ligado e as credenciais presentes."""
        return self.habilitado and bool(self.client_id and self.client_secret)


def _texto(valor) -> str:
    return str(valor).strip() if valor is not None else ""


def _da_tela(conn) -> dict:
    """Valores gravados em Configurações › Site (globais; leitura sem login).

    Banco ou módulo de configurações indisponível = como se nada estivesse
    gravado (vale o ambiente); a tela de login nunca quebra por causa disto."""
    try:
        from ..addons.mooduo_settings.models import read_global

        return {k: read_global(conn, f"acesso.google_{k}")
                for k in ("habilitado", "client_id", "client_secret", "empresa_id", "dominios")}
    except Exception:  # noqa: BLE001
        log.warning("login Google: configurações da tela indisponíveis; usando o ambiente")
        return {}


def _montar(tela: dict) -> _Config:
    # Credenciais em par: o da tela, se completo; senão o do ambiente (reserva).
    id_tela, segredo_tela = _texto(tela.get("client_id")), _texto(tela.get("client_secret"))
    if id_tela and segredo_tela:
        client_id, client_secret = id_tela, segredo_tela
    else:
        client_id = (os.getenv("MOODUO_GOOGLE_CLIENT_ID") or "").strip()
        client_secret = (os.getenv("MOODUO_GOOGLE_CLIENT_SECRET") or "").strip()
    dominios = _texto(tela.get("dominios")) or (os.getenv("MOODUO_GOOGLE_DOMINIOS") or "")
    return _Config(
        # Sem valor gravado o padrão da definição é ligado (read_global já devolve o padrão);
        # só um "desligado" gravado na tela fecha a entrada pelo Google.
        habilitado=tela.get("habilitado") is not False,
        client_id=client_id,
        client_secret=client_secret,
        empresa_id=_texto(tela.get("empresa_id")) or (os.getenv("MOODUO_GOOGLE_EMPRESA_ID") or "").strip(),
        dominios=frozenset(d.strip().lower().lstrip("@") for d in dominios.split(",") if d.strip()),
    )


def _config(conn=None) -> _Config:
    if conn is not None:
        return _montar(_da_tela(conn))
    try:
        with db.init_pool().connection() as c:
            return _montar(_da_tela(c))
    except Exception:  # noqa: BLE001 — sem banco, vale só o ambiente
        return _montar({})


def configurado() -> bool:
    """Botão só aparece com o login Google habilitado e as credenciais presentes."""
    return _config().ativo


def _redirect_uri(request: Request) -> str:
    fixa = (os.getenv("MOODUO_GOOGLE_REDIRECT_URI") or "").strip()
    if fixa:
        return fixa
    return str(request.base_url).rstrip("/") + "/login/google/callback"


def _voltar(request: Request, mensagem: str) -> RedirectResponse:
    from .app import toast

    toast(request, "error", mensagem)
    return RedirectResponse("/login", status_code=303)


# ------------------------------------------------------------------ ID token
_jwks_cache: dict = {"chaves": {}, "expira": 0.0}


def _buscar_jwks() -> dict:
    """Chaves públicas do Google por ``kid`` (cache de 1 h). Separado para os testes simularem."""
    agora = time.time()
    if _jwks_cache["chaves"] and _jwks_cache["expira"] > agora:
        return _jwks_cache["chaves"]
    resp = httpx.get(URL_JWKS, timeout=10)
    resp.raise_for_status()
    chaves = {k["kid"]: k for k in resp.json().get("keys", []) if k.get("kid")}
    _jwks_cache.update(chaves=chaves, expira=agora + 3600)
    return chaves


def _b64url(dados: str) -> bytes:
    return base64.urlsafe_b64decode(dados + "=" * (-len(dados) % 4))


def _validar_id_token(id_token: str, cfg: _Config | None = None) -> dict | None:
    """Confere assinatura (RS256 contra o JWKS do Google), emissor, audiência e validade.

    Devolve as claims ou ``None`` (motivo só no log, sem detalhe para o usuário)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers

    try:
        cabecalho_b64, corpo_b64, assinatura_b64 = id_token.split(".")
        cabecalho = json.loads(_b64url(cabecalho_b64))
        claims = json.loads(_b64url(corpo_b64))
        if cabecalho.get("alg") != "RS256":
            raise ValueError("alg inesperado")
        jwk = _buscar_jwks().get(cabecalho.get("kid") or "")
        if not jwk:
            _jwks_cache["expira"] = 0.0                     # chave nova do Google: busca de novo uma vez
            jwk = _buscar_jwks().get(cabecalho.get("kid") or "")
        if not jwk:
            raise ValueError("kid desconhecido")
        numeros = RSAPublicNumbers(
            e=int.from_bytes(_b64url(jwk["e"]), "big"),
            n=int.from_bytes(_b64url(jwk["n"]), "big"),
        )
        numeros.public_key().verify(
            _b64url(assinatura_b64),
            f"{cabecalho_b64}.{corpo_b64}".encode(),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except Exception as exc:  # noqa: BLE001 — qualquer falha de validação recusa igual
        log.warning("login Google recusado: ID token inválido (%s)", type(exc).__name__)
        return None
    if claims.get("iss") not in EMISSORES or claims.get("aud") != (cfg or _config()).client_id:
        log.warning("login Google recusado: emissor/audiência inesperados")
        return None
    if int(claims.get("exp") or 0) <= time.time():
        log.warning("login Google recusado: ID token vencido")
        return None
    return claims


def _trocar_codigo(code: str, redirect_uri: str, cfg: _Config | None = None) -> str | None:
    """Troca o código pelo ID token direto com o Google. Separado para os testes simularem."""
    cfg = cfg or _config()
    try:
        resp = httpx.post(URL_TOKEN, timeout=10, data={
            "code": code,
            "client_id": cfg.client_id,
            "client_secret": cfg.client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        })
        if resp.status_code != 200:
            log.warning("login Google recusado: troca do código respondeu %s", resp.status_code)
            return None
        return resp.json().get("id_token") or None
    except Exception as exc:  # noqa: BLE001 — rede fora do ar vira mensagem genérica
        log.warning("login Google recusado: falha ao falar com o Google (%s)", type(exc).__name__)
        return None


# ------------------------------------------------------------------ usuário
def _empresa_da_conta_nova(conn, cfg: _Config) -> uuid.UUID | None:
    fixa = cfg.empresa_id
    if fixa:
        try:
            cid = uuid.UUID(fixa)
        except ValueError:
            log.error("empresa das contas novas do login Google não é um UUID válido; conta nova recusada")
            return None
        row = conn.execute("SELECT id FROM core_company WHERE id=%s AND ativo", (cid,)).fetchone()
        return row[0] if row else None
    row = conn.execute(
        """SELECT id FROM core_company WHERE ativo
            ORDER BY (parent_id IS NOT NULL), razao_social LIMIT 1""").fetchone()
    return row[0] if row else None


def _criar_usuario(conn, email: str, nome: str, cfg: _Config) -> tuple[tuple | None, bool]:
    """Cria o usuário (login = e-mail) e o vínculo com a empresa.

    Devolve ``(linha, criou_agora)``; linha ``None`` = sem empresa para receber.
    Insert direto, como o seed faz: o caminho normal (ORM) exige um administrador
    logado e uma senha inicial, e aqui quem cria é a própria pessoa pelo Google.
    A senha gravada é de um segredo aleatório descartado: entrar por senha só
    depois que um administrador definir uma. O parceiro do usuário nasce pelo
    mesmo cadastro automático do cadastro normal (``_garantir_parceiro``)."""
    empresa = _empresa_da_conta_nova(conn, cfg)
    if empresa is None:
        return None, False
    uid = uuid.uuid4()
    with conn.transaction():
        inserido = conn.execute(
            """INSERT INTO core_user (id, login, nome, password_hash, company_id)
               VALUES (%s, %s, %s, %s, %s) ON CONFLICT (login) DO NOTHING RETURNING id""",
            (uid, email, nome, hash_password(secrets.token_urlsafe(32)), empresa)).fetchone()
        if inserido:
            conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s, %s) "
                         "ON CONFLICT DO NOTHING", (uid, empresa))
            log.info("conta criada pelo login Google: usuário=%s empresa=%s", email, empresa)
    # corrida com outra entrada simultânea: relê quem ficou gravado
    row = conn.execute(
        """SELECT id, company_id, is_developer, developer_mode, is_admin, ativo
             FROM core_user WHERE login=%s""", (email,)).fetchone()
    return row, bool(inserido)


def _garantir_parceiro(uid, empresa) -> None:
    """Parceiro do usuário novo pelo cadastro automático existente (melhor esforço:
    falha aqui nunca impede a entrada; a subida do sistema tenta de novo)."""
    try:
        from ..addons.mooduo_clientes.cadastro_automatico import garantir_do_usuario

        with db.pooled_env(user_id=uid, company_id=empresa, company_ids=[empresa]) as env:
            garantir_do_usuario(env, env["core.user"].browse([uid]))
    except Exception:  # noqa: BLE001
        log.warning("parceiro do usuário %s (login Google) não criado agora", uid, exc_info=True)


def _abrir_sessao(request: Request, row, email: str):
    """Mesma sessão do login por senha, inclusive a etapa de 2FA quando ela se aplica.

    ``row``: (id, company_id, is_developer, developer_mode, is_admin, ativo)."""
    from . import doisfatores as _2fa
    from . import limite_login as _lim

    # apos_senha espera a linha do login por senha: (id, password_hash, company_id, is_developer, developer_mode, is_admin)
    linha = (row[0], None, row[1], row[2], row[3], row[4])
    etapa2 = _2fa.apos_senha(request, linha, email)
    if etapa2 is not None:
        return etapa2
    _lim.registrar_sucesso(email)
    request.session.clear()
    sess = {"uid": str(row[0]), "company_id": str(row[1])}
    if row[2] and row[3]:
        sess["debug"] = "1"
    request.session.update(sess)
    return RedirectResponse("/", status_code=303)


# ------------------------------------------------------------------ rotas
@router.get("/login/google")
def login_google_inicio(request: Request):
    cfg = _config()
    if not cfg.ativo:
        return _voltar(request, ERRO_GENERICO)
    from . import limite_login as _lim

    espera = _lim.segundos_bloqueado(_lim.ip_do_cliente(request), "google")
    if espera:
        return _voltar(request, _lim.mensagem(espera))
    state = secrets.token_urlsafe(32)
    request.session[CHAVE_STATE] = state
    params = {
        "client_id": cfg.client_id,
        "redirect_uri": _redirect_uri(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    }
    return RedirectResponse(f"{URL_AUTORIZACAO}?{urlencode(params)}", status_code=303)


@router.get("/login/google/callback")
def login_google_callback(request: Request):
    from . import limite_login as _lim

    ip = _lim.ip_do_cliente(request)
    cfg = _config()
    if not cfg.ativo:
        return _voltar(request, ERRO_GENERICO)
    esperado = request.session.pop(CHAVE_STATE, None)
    recebido = request.query_params.get("state") or ""
    if not esperado or not hmac.compare_digest(esperado, recebido):
        _lim.registrar_falha(ip, "google")
        log.warning("login Google recusado: state não confere (ip=%s)", ip)
        return _voltar(request, ERRO_GENERICO)
    if request.query_params.get("error"):
        return _voltar(request, ERRO_CANCELADO)
    code = request.query_params.get("code") or ""
    if not code:
        _lim.registrar_falha(ip, "google")
        return _voltar(request, ERRO_GENERICO)
    id_token = _trocar_codigo(code, _redirect_uri(request), cfg)
    claims = _validar_id_token(id_token, cfg) if id_token else None
    if not claims:
        _lim.registrar_falha(ip, "google")
        return _voltar(request, ERRO_GENERICO)
    email = str(claims.get("email") or "").strip().lower()
    if not email or "@" not in email:
        _lim.registrar_falha(ip, "google")
        return _voltar(request, ERRO_GENERICO)
    if claims.get("email_verified") not in (True, "true"):
        _lim.registrar_falha(ip, email)
        return _voltar(request, ERRO_EMAIL_NAO_VERIFICADO)
    espera = _lim.segundos_bloqueado(ip, email)
    if espera:
        return _voltar(request, _lim.mensagem(espera))

    criou_agora = False
    with db.init_pool().connection() as conn:
        row = conn.execute(
            """SELECT id, company_id, is_developer, developer_mode, is_admin, ativo
                 FROM core_user WHERE login=%s""", (email,)).fetchone()
        if row is None:
            if cfg.dominios and email.rsplit("@", 1)[-1] not in cfg.dominios:
                _lim.registrar_falha(ip, email)
                return _voltar(request, ERRO_DOMINIO)
            nome = str(claims.get("name") or "").strip() or email.split("@")[0]
            row, criou_agora = _criar_usuario(conn, email, nome[:120], cfg)
            if row is None:
                return _voltar(request, ERRO_SEM_EMPRESA)
    if not row[5]:
        _lim.registrar_falha(ip, email)
        return _voltar(request, ERRO_CONTA_DESATIVADA)
    if criou_agora:
        _garantir_parceiro(row[0], row[1])
    return _abrir_sessao(request, row, email)
