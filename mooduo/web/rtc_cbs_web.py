"""Configuração nativa da CBS, exclusivamente em laboratório isolado.

Não instancia ClienteApuracaoCBS/ServicoCBS, nem recebe access token, senha
mestra, empresa/CNPJ como autoridade, URL ou ambiente de produção.
"""
from __future__ import annotations

import os
from urllib.parse import parse_qsl
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg import Error as PostgresError

from mooduo import db
from mooduo.addons.mooduo_rtc_cbs.servico import CodecCBS, RepositorioCBS
from mooduo.config import settings
from mooduo.integrations.apuracao_cbs import AmbienteCBS, EscopoCBS, FalhaCBS
from . import csrf

router = APIRouter()
BASE = "/configuracoes/receita-federal"
MODULO = "mooduo_rtc_cbs"
_CAMPOS = {"empresa", "ambiente", "ni_consumidor", "client_id", "client_secret"}
_LIMITE = 32768
_ERROS = {
    "CREDENCIAL_INVALIDA": "Informe o NI do titular/procurador (11 ou 14 dígitos), Client ID e Client Secret.",
    "CREDENCIAL_JA_VINCULADA": "A credencial não pode ser vinculada a este ambiente. Confira a configuração.",
    "CIFRA_INDISPONIVEL": "O cofre de credenciais está indisponível. A credencial existente não foi alterada.",
}


def _matriz(conn, ctx):
    return conn.execute("""
        SELECT c.razao_social, c.cnpj_raiz FROM core_company c
        JOIN core_user_company uc ON uc.company_id=c.id
        JOIN core_user u ON u.id=uc.user_id
        WHERE c.id=%s AND u.id=%s AND c.ativo AND c.parent_id IS NULL
          AND u.ativo AND u.is_admin AND NOT u.portal AND c.cnpj_raiz ~ '^[0-9]{8}$'
    """, (ctx["company_id"], ctx["user"]["id"])).fetchone()


def disponivel(conn, ctx, installed):
    """Usado apenas para o link da configuração. A rota repete todas as guardas."""
    return bool(os.getenv("MOODUO_RTC_CBS_LAB") == "1" and MODULO in installed
                and ctx["user"]["is_admin"]
                and conn.execute("SELECT current_database()").fetchone()[0].startswith("mooduo_test")
                and _matriz(conn, ctx))


def _contexto(request):
    from .app import env_of, installed_modules, load_context

    if os.getenv("MOODUO_RTC_CBS_LAB") != "1":
        raise HTTPException(404, "Integração CBS indisponível.")
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403, "Somente administrador da matriz pode configurar CBS.")
    with env_of(ctx) as env:
        conn = env.conn
        installed = installed_modules(conn)
        if MODULO not in installed or not conn.execute("SELECT current_database()").fetchone()[0].startswith("mooduo_test"):
            raise HTTPException(404, "Integração CBS indisponível.")
        matriz = _matriz(conn, ctx)
        if not matriz:
            raise HTTPException(403, "Selecione a matriz à qual você está vinculado como administrador.")
    escopo = EscopoCBS(ctx["company_id"], matriz[1], AmbienteCBS.RESTRITO)
    try:
        repo = RepositorioCBS(escopo=escopo, ator=ctx["user"]["id"], intencao=uuid4(),
                              conectar=db.connect, codec=CodecCBS(settings.secret_key))
        cadastrado = repo.status_credencial()
    except FalhaCBS as exc:
        if exc.codigo == "ACESSO_NEGADO":
            raise HTTPException(403, "Acesso à matriz não autorizado.") from None
        raise HTTPException(503, "O cofre de credenciais está indisponível.") from None
    except PostgresError:
        raise HTTPException(503, "O cofre de credenciais está indisponível.") from None
    return ctx, matriz, installed, repo, cadastrado


def _pagina(request, contexto, *, erro=None, status_code=200):
    from mooduo.addons.mooduo_settings.models import load_registry
    from .app import render

    ctx, matriz, installed, _, cadastrado = contexto
    sections = [s for s in load_registry(settings.addons_path, installed) if s.key != "whatsapp"]
    response = render(request, "rtc_cbs_configuracoes.html", ctx, sections=sections, matriz=matriz[0],
                      cnpj_base=matriz[1], cadastrado=cadastrado, erro=erro, action=BASE)
    response.status_code = status_code
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get(BASE, response_class=HTMLResponse)
def configuracoes(request: Request):
    return _pagina(request, _contexto(request))


async def _campos(request):
    # Nunca usar parâmetros Form/Body do FastAPI: o erro 422 nativo pode incluir o input.
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/x-www-form-urlencoded":
        raise ValueError
    corpo = bytearray()
    async for bloco in request.stream():
        if len(corpo) + len(bloco) > _LIMITE:
            raise ValueError
        corpo.extend(bloco)
    registros = parse_qsl(corpo.decode("utf-8"), keep_blank_values=True, strict_parsing=True,
                          errors="strict", max_num_fields=8)
    dados = dict(registros)
    # O middleware CSRF remove o campo antes da rota. Não aceite campos livres,
    # listas ou parâmetros repetidos, nem interprete corpo/valor como autoridade.
    if len(dados) != len(registros) or set(dados) != _CAMPOS:
        raise ValueError
    return dados


@router.post(BASE, response_class=HTMLResponse)
async def salvar(request: Request):
    contexto = await run_in_threadpool(_contexto, request)
    ctx, _, _, repo, cadastrado = contexto
    # A guarda global permite Bearer nas APIs; esta rota só aceita sessão
    # de navegador e não pode usar essa exceção para escapar de CSRF.
    if request.headers.get("authorization") is not None:
        raise HTTPException(403, "A configuração exige sessão de navegador com proteção CSRF.")
    if csrf.modo() != "bloquear":
        raise HTTPException(503, "Ative a proteção CSRF antes de gravar credenciais.")
    try:
        dados = await _campos(request)
    except (ValueError, UnicodeError):
        return await run_in_threadpool(_pagina, request, contexto, erro="Formulário inválido. Reabra a tela e tente novamente.",
                                       status_code=400)
    if dados["empresa"] != str(ctx["company_id"]):
        return await run_in_threadpool(_pagina, request, contexto, erro="A empresa ativa mudou. Reabra a configuração antes de salvar.",
                                       status_code=409)
    if dados["ambiente"] != AmbienteCBS.RESTRITO.value:
        return await run_in_threadpool(_pagina, request, contexto, erro="Produção permanece bloqueada neste laboratório.",
                                       status_code=400)
    valores = {k: dados[k] for k in ("ni_consumidor", "client_id", "client_secret")}
    if not any(valores.values()) and cadastrado:
        # Sem preencher de novo nenhum campo: mantém a credencial, sem resolver/decriptar.
        return RedirectResponse(BASE, status_code=303, headers={"Cache-Control": "no-store"})
    try:
        await run_in_threadpool(repo.definir_credencial, **valores)
    except FalhaCBS as exc:
        if exc.codigo == "ACESSO_NEGADO":
            raise HTTPException(403, "Acesso à matriz não autorizado.") from None
        erro = _ERROS.get(exc.codigo, "Não foi possível gravar a credencial. Confira o ambiente e tente novamente.")
        return await run_in_threadpool(_pagina, request, contexto, erro=erro, status_code=422)
    except PostgresError:
        # Não encaminhar a exceção do driver para logging/template: pode conter parâmetros.
        return await run_in_threadpool(_pagina, request, contexto, erro="O cofre de credenciais está indisponível.",
                                       status_code=503)
    from .app import toast
    toast(request, "success", "Credencial salva no cofre do laboratório. Não validada pela Receita Federal.")
    return RedirectResponse(BASE, status_code=303, headers={"Cache-Control": "no-store"})
