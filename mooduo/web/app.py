"""Interface web (pt-BR, renderizada no servidor) + API JSON do nó local."""

from __future__ import annotations

import contextvars
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

import psycopg
from fastapi.exceptions import RequestValidationError
from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from psycopg import errors as pgerr
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from ..applog import record_error, request_ctx, setup_logging
from .busca_menus import itens_busca, menus_finais
from .errors import ErrorMiddleware
from .restaurante_nav import menus_topo as restaurante_menus, papeis_de as restaurante_papeis

from .. import __version__, db
from ..config import settings
from ..modules.installer import import_models, module_overview
from ..orm import AccessError, DomainError, Filter
from ..security import verify_password

log = logging.getLogger("mooduo.web")
HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))

# Último resultado do relay (para o indicador de sincronização)
relay_state: dict = {"last_run": None, "last_error": None, "last_ok": None}

EVENT_LABELS = {
    "core.produto.criado": "Produto cadastrado",
    "core.produto.alterado": "Produto alterado",
    "core.produto.arquivado": "Produto arquivado",
    "core.parceiro.criado": "Cliente cadastrado",
    "core.parceiro.alterado": "Cliente alterado",
}
ACTION_LABELS = {"criado": "Registro criado", "alterado": "Registro alterado", "arquivado": "Registro arquivado",
                 "reenviado": "Enviado de novo para a nuvem"}
STATUS_LABELS = {
    "pending": "Aguardando envio",
    "sending": "Enviando",
    "acked": "Na nuvem",
    "rejected": "Recusado pela nuvem",
    "dead": "Parado — precisa de atenção",
}


def plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def duracao(minutos) -> str:
    """Tempo legível: "45 min", "2 h", "25 h 13 min" (antes as telas mostravam "1513 min")."""
    try:
        m = max(int(minutos or 0), 0)
    except (TypeError, ValueError):
        return ""
    h, r = divmod(m, 60)
    if not h:
        return f"{r} min"
    return f"{h} h {r} min" if r else f"{h} h"


def _asset_version() -> str:
    """Versão dos arquivos estáticos: muda quando qualquer um muda, para o navegador não ficar com JS/CSS velho."""
    try:
        stamp = int(max(p.stat().st_mtime for p in (HERE / "static").rglob("*") if p.is_file()))
    except (OSError, ValueError):
        stamp = 0
    return f"{__version__}.{stamp}"


templates.env.globals.update(EVENT_LABELS=EVENT_LABELS, STATUS_LABELS=STATUS_LABELS, plural=plural, duracao=duracao,
                             version=_asset_version())


def brl(v) -> str:
    if v is None or v == "":
        return ""
    try:
        # meio para cima (ROUND_HALF_UP), como o cálculo dos documentos fiscais; o format padrão arredonda meio para o par
        n = Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError):
        return str(v)
    s = f"{n:,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")


def brl_cont(v) -> str:
    """Valor do relatório. Saldo credor, negativo na coluna devedora, fica entre parênteses."""
    if v is None or v == "":
        return ""
    try:
        n = Decimal(v)
    except (InvalidOperation, TypeError, ValueError):
        return brl(v)
    if n < 0:
        return "(" + brl(-n) + ")"
    return brl(n)


templates.env.filters["brl"] = brl


def brl_curto(v) -> str:
    """Valor curto para rótulos de gráfico: 'R$ 265' (sem centavos e sem espaço que quebre)."""
    from decimal import Decimal

    n = Decimal(str(v or 0)).quantize(Decimal("1"))
    return "R$" + f"{int(n):,}".replace(",", ".")


templates.env.filters["brl_curto"] = brl_curto
templates.env.filters["brl_cont"] = brl_cont


# Fuso da empresa ativa (Configurações › Geral), definido a cada página renderizada.
_tz: contextvars.ContextVar[str] = contextvars.ContextVar("mooduo_tz", default="America/Manaus")


def fmt_dt(v) -> str:
    """Data em dd/mm/aaaa. Hora só quando o valor é data e hora, no fuso da empresa."""
    if not v:
        return ""
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    if isinstance(v, str):
        texto = v.strip()
        if len(texto) >= 10 and texto[4] == "-" and texto[7] == "-":
            try:
                if "T" in texto or " " in texto[:19]:
                    v = datetime.fromisoformat(texto.replace("Z", "+00:00"))
                else:
                    v = date.fromisoformat(texto[:10])
            except ValueError:
                return texto
        else:
            return texto
    if isinstance(v, datetime):
        return v.astimezone(ZoneInfo(_tz.get())).strftime("%d/%m/%Y %H:%M")
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    return str(v)


templates.env.filters["dt"] = fmt_dt


# ---------------------------------------------------------------------------
def relay_config() -> dict:
    """Endereço, intervalo e lote do envio: Configurações › Sincronização (ou a instalação)."""
    from ..addons.mooduo_settings.models import sync_config

    try:
        with db.init_pool().connection() as conn:
            cfg = sync_config(conn)
    except Exception:  # noqa: BLE001
        cfg = {"cloud_url": settings.cloud_url, "intervalo": settings.relay_interval_seconds, "lote": 500}
    cfg["intervalo"] = max(2, int(cfg["intervalo"] or settings.relay_interval_seconds or 10))
    return cfg


def _relay_loop(interval: int, stop: threading.Event) -> None:
    from ..addons.mooduo_sync.models import relay_once

    # O intervalo é relido a cada volta: mudar em Configurações vale sem reiniciar.
    while not stop.wait(relay_config()["intervalo"]):
        run_relay(relay_once)


def _scheduler_loop(interval: int, stop: threading.Event) -> None:
    """Agendador: ações programadas vencidas e regras de automação por tempo (como o cron do Odoo)."""
    from ..addons.mooduo_studio.automacao import tick

    while not stop.wait(interval):
        try:
            with db.init_pool().connection() as conn:
                tick(conn)
        except Exception:  # noqa: BLE001 — o agendador nunca derruba o servidor
            log.exception("agendador falhou")
        try:                                   # mensagens de serviços: envia o que a empresa deixou automático
            if _modulos_ativos is None or "mooduo_service" in _modulos_ativos:
                from ..addons.mooduo_service.envio import tick_envio

                tick_envio()
        except Exception:  # noqa: BLE001
            log.exception("envio das mensagens falhou")
        try:                                   # e-mail: envia a fila vencida (com novas tentativas) de cada empresa
            if _modulos_ativos is None or "mooduo_email" in _modulos_ativos:
                from ..addons.mooduo_email.servico import tick_email

                tick_email()
        except Exception:  # noqa: BLE001
            log.exception("fila de e-mail falhou")
        try:
            # A instalação do módulo pode acontecer depois da partida do agendador.
            with db.init_pool().connection() as conn:
                infinitepay_ativo = "mooduo_infinitepay" in installed_modules(conn)
            if infinitepay_ativo:
                from ..addons.mooduo_infinitepay.servico import tick as tick_infinitepay

                tick_infinitepay()
        except Exception:  # noqa: BLE001
            log.error("Fila InfinitePay pendente de processamento")
        try:
            if _modulos_ativos is not None and "mooduo_ecommerce" in _modulos_ativos:
                from ..addons.mooduo_ecommerce.online import tick as tick_checkout
                from ..addons.mooduo_ecommerce.mercadopago import tick as tick_mercado_pago

                if "mooduo_infinitepay" in _modulos_ativos:
                    tick_checkout()
                tick_mercado_pago()
        except Exception:  # noqa: BLE001
            log.error("Fila de checkout da loja pendente de processamento")
        try:                                   # restaurante: busca os pedidos do iFood (a cada 30 s por empresa)
            if _modulos_ativos is None or "mooduo_pos_restaurant" in _modulos_ativos:
                from ..addons.mooduo_pos_restaurant.ifood import tick_ifood

                tick_ifood()
        except Exception:  # noqa: BLE001
            log.exception("busca do iFood falhou")


def run_relay(relay_once=None) -> dict:
    if relay_once is None:
        from ..addons.mooduo_sync.models import relay_once
    try:
        cfg = relay_config()
        with db.init_pool().connection() as conn:
            res = relay_once(conn, cfg["cloud_url"], batch_size=cfg["lote"])
    except Exception as exc:  # noqa: BLE001
        import traceback

        log.exception("relay falhou")
        record_error(origem="relay", nivel="error", mensagem=f"relay falhou: {type(exc).__name__}: {exc}",
                     traceback=traceback.format_exc(), caminho="relay", exc_type=type(exc).__name__)
        res = {"enviados": 0, "acked": 0, "duplicate": 0, "rejected": 0, "erro": str(exc), "_registrado": True}
    if res.get("erro") and not res.pop("_registrado", False):
        # sem internet / nuvem fora do ar: aviso (soma ocorrências na mesma linha)
        log.warning("relay sem envio: %s", res["erro"], extra={"event": "relay"})
        record_error(origem="relay", nivel="warning", mensagem=f"relay sem envio: {res['erro']}", caminho="relay")
    if res.get("rejected"):
        log.warning("nuvem recusou %s evento(s)", res["rejected"], extra={"event": "relay", "resultado": res})
        record_error(origem="relay", nivel="warning", mensagem=f"nuvem recusou {res['rejected']} evento(s)",
                     caminho="relay", detalhe={"resultado": res})
    relay_state["last_run"] = time.time()
    relay_state["last_error"] = res.get("erro")
    if not res.get("erro"):
        relay_state["last_ok"] = time.time()
    return res


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging("app")
    import_models(["mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_catalogo", "mooduo_clientes",
                    "mooduo_financeiro", "mooduo_fatura", "mooduo_studio"])
    db.init_pool()
    ativos = atualizar_modulos_ativos()
    import_models(sorted(m for m in ROTAS_SOB_DEMANDA if ativos is None or m in ativos))     # só o que foi instalado
    if ativos:
        import_models(sorted(ativos))
    carregar_rotas_instaladas()
    try:
        from ..addons.mooduo_studio.models import load as studio_load

        with db.init_pool().connection() as conn:
            studio_load(conn)
    except Exception:  # noqa: BLE001 — banco sem o Studio
        log.warning("Studio não carregado", exc_info=True)
    from ..addons.mooduo_financeiro.plano_padrao import garantir
    from ..addons.mooduo_studio.regras_contas import garantir as garantir_contas_cliente
    from ..addons.mooduo_studio.regras_conta_bancaria import garantir as garantir_contas_bancarias
    from ..addons.mooduo_clientes.localidades import garantir as garantir_localidades
    from ..addons.mooduo_clientes.aliquotas_estado import garantir as garantir_aliquotas
    from ..addons.mooduo_catalogo.fiscal_dados import garantir as garantir_fiscal
    from ..addons.mooduo_fatura.sincronizacao import garantir as garantir_sincronizacao_financeiro
    from ..addons.mooduo_clientes.cadastro_automatico import garantir as garantir_parceiros_do_sistema
    from ..addons.mooduo_fiscal_br.pendentes import garantir_automacao as garantir_pendentes_fiscais
    from ..seed import avisar_senhas_publicas, garantir_administrador

    with db.init_pool().connection() as conn:
        garantir_administrador(conn)
        avisar_senhas_publicas(conn)
        garantir(conn)
        garantir_contas_cliente(conn)
        garantir_contas_bancarias(conn)
        garantir_localidades(conn)
        garantir_aliquotas(conn)
        garantir_fiscal(conn)
        garantir_sincronizacao_financeiro(conn)
        garantir_parceiros_do_sistema(conn)
        garantir_pendentes_fiscais(conn)
        _garantir_grupos_de_acesso(conn)
    stop = threading.Event()
    # Retenção do cache de perfis é independente de automações de negócio.
    from ..addons.mooduo_whatsapp import evolution_chat_profiles

    profile_cleanup = None
    if evolution_chat_profiles.cleanup_company() is not None:
        profile_cleanup = threading.Thread(target=evolution_chat_profiles.cleanup_loop, args=(stop,), daemon=True)
        profile_cleanup.start()
    # Independent, explicit pilot-only worker; does not start the ERP scheduler.
    from ..addons.mooduo_whatsapp import evolution_chat_media_recovery_worker
    media_recovery = None
    if evolution_chat_media_recovery_worker.queue.runtime_company() is not None:
        media_recovery = threading.Thread(target=evolution_chat_media_recovery_worker.loop,
                                          args=(stop,), daemon=True)
        media_recovery.start()
    if settings.scheduler_interval_seconds > 0:
        threading.Thread(target=_scheduler_loop, args=(settings.scheduler_interval_seconds, stop), daemon=True).start()
    if settings.relay_interval_seconds > 0:
        threading.Thread(target=_relay_loop, args=(settings.relay_interval_seconds, stop), daemon=True).start()
    try:
        yield
    finally:
        stop.set()
        if profile_cleanup is not None:
            profile_cleanup.join(timeout=20)
        if media_recovery is not None:
            media_recovery.join(timeout=20)
        db.close_pool()


app = FastAPI(title="Mooduo", version=__version__, lifespan=lifespan)
# CSRF: o mais de dentro (lê o token da sessão e tira o campo csrf_token do corpo antes das rotas). Ver web/csrf.py.
from .csrf import CSRFMiddleware, instalar_jinja as _csrf_jinja  # noqa: E402

app.add_middleware(CSRFMiddleware)
_csrf_jinja(templates.env)
# Módulos por empresa (ramo de atividade): por dentro da sessão, para saber a empresa ativa. Ver web/guarda_modulos.py.
from .guarda_modulos import ModulosDaEmpresaMiddleware  # noqa: E402

app.add_middleware(ModulosDaEmpresaMiddleware)
# Erros: fica dentro da sessão (sabe quem é o usuário); o SessionMiddleware é o de fora.
app.add_middleware(ErrorMiddleware, service="app")
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax", max_age=60 * 60 * 12)
# Cookie Secure quando o acesso é por HTTPS (MOODUO_COOKIE_SECURE=auto|sempre|nunca). Ver web/cookie_seguro.py.
from .cookie_seguro import CookieSeguroMiddleware  # noqa: E402

app.add_middleware(CookieSeguroMiddleware)
class _EstaticosComCache(StaticFiles):
    """Fontes e ícones quase nunca mudam: o navegador guarda por um ano (a letra não pisca ao trocar de página)."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        resp = super().file_response(full_path, stat_result, scope, status_code)
        nome = str(full_path).lower()
        if nome.endswith(".css"):
            resp.headers["Cache-Control"] = "no-cache"
        if nome.endswith((".woff2", ".woff", ".ttf")):
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            if nome.endswith(".woff2"):
                resp.headers["Content-Type"] = "font/woff2"
        return resp


app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
# Design System (mooduo_design/: tokens, componentes e ícones do Brand Book)
DESIGN_DIR = HERE.parent.parent / "mooduo_design"
if DESIGN_DIR.is_dir():
    app.mount("/design", _EstaticosComCache(directory=str(DESIGN_DIR)), name="design")
templates.env.globals["has_design"] = DESIGN_DIR.is_dir()


# ---------------------------------------------------------------------------
# Sessão / contexto de empresa
# ---------------------------------------------------------------------------
class NotLogged(Exception):
    pass


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    """404/403 nas telas: página amigável com o código (a API continua em JSON)."""
    from fastapi.exception_handlers import http_exception_handler

    from .errors import error_page, wants_json

    rc = request_ctx.get() or {}
    if isinstance(exc.detail, str):
        rc["motivo"] = exc.detail          # o log de erros diz por que o pedido foi recusado, não só o código
    if exc.status_code not in (403, 404) or wants_json(request.scope) or not rc.get("request_id"):
        return await http_exception_handler(request, exc)
    return HTMLResponse(error_page(rc["request_id"], exc.status_code), status_code=exc.status_code,
                        headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def _endereco_invalido(request: Request, exc: RequestValidationError):
    """Compras, Site e Configurações: endereço de tela com id que não é um id (ex.: /compras/xyz/pdf) abre a página 404 amigável, não o JSON
    do 422. Formulário com campo inválido, a API e as telas dos outros módulos seguem com o 422 de sempre."""
    from fastapi.exception_handlers import request_validation_exception_handler

    from .errors import error_page, wants_json

    rc = request_ctx.get() or {}
    so_offset = bool(exc.errors()) and all(tuple(e.get("loc", ())) == ("query", "offset") for e in exc.errors())
    if so_offset and request.method == "GET" and not wants_json(request.scope):     # ?offset=abc: volta para a 1ª página
        from urllib.parse import urlencode

        resto = [(k, v) for k, v in request.query_params.multi_items() if k != "offset"]
        return RedirectResponse(request.url.path + ("?" + urlencode(resto) if resto else ""), status_code=303)
    so_caminho = bool(exc.errors()) and all(e.get("loc", ("",))[0] == "path" for e in exc.errors())
    nas_compras = request.url.path.startswith(("/compras/", "/devolucao-compra/", "/carrinhos/", "/site/", "/configuracoes/"))
    if not (so_caminho and nas_compras) or wants_json(request.scope) or not rc.get("request_id"):
        return await request_validation_exception_handler(request, exc)
    return HTMLResponse(error_page(rc["request_id"], 404), status_code=404)


@app.exception_handler(AccessError)
async def _sem_permissao(request: Request, exc: AccessError):
    """Sem permissão para o cadastro (grupos de acesso): página 403 com o motivo, em vez de erro do servidor."""
    from .errors import error_page, wants_json

    texto = str(exc)
    if wants_json(request.scope):
        return JSONResponse({"detail": texto}, status_code=403)
    rc = request_ctx.get() or {}
    return HTMLResponse(error_page(rc.get("request_id") or "-", 403, texto), status_code=403)


@app.exception_handler(NotLogged)
async def _not_logged(request: Request, exc: NotLogged):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "faça login"}, status_code=401)
    return RedirectResponse("/login", status_code=303)


def load_context(request: Request) -> dict:
    uid = request.session.get("uid")
    if not uid:
        raise NotLogged()
    with db.init_pool().connection() as conn:
        user = conn.execute(
            """SELECT id, login, nome, company_id, is_admin, is_developer, developer_mode, tema, foto IS NOT NULL
                 FROM core_user WHERE id=%s AND ativo""",
            (uid,)).fetchone()
        if not user:
            request.session.clear()
            raise NotLogged()
        rc = request_ctx.get()
        if rc is not None:
            rc["user"], rc["user_id"] = user[1], str(user[0])
        companies = conn.execute(
            """SELECT c.id, coalesce(c.nome_fantasia, c.razao_social), c.cnpj, c.segmento
                 FROM core_user_company uc JOIN core_company c ON c.id = uc.company_id
                WHERE uc.user_id = %s AND c.ativo ORDER BY 2""",
            (uid,),
        ).fetchall()
        from ..addons.mooduo_core.models import company_tree, descendants

        allowed = [c[0] for c in companies]
        tree = company_tree(conn, allowed, only_active=True)
        active = request.session.get("company_id")
        active = uuid.UUID(active) if active else user[3]
        if active not in allowed:
            active = user[3] if user[3] in allowed else allowed[0]
        branches = [c for c in descendants(conn, active) if c in allowed]
        if rc is not None:
            rc["company"] = str(active)
    # Modo de visão (seletor de empresas, como o do Odoo): só a ativa, a ativa e as filiais,
    # escolhidas uma a uma, ou todas. Ter acesso à matriz não dá acesso às filiais.
    modo = request.session.get("modo") or ("todas" if request.session.get("show_all") else "")
    if modo == "todas" and len(allowed) > 1:
        visible = list(allowed)
    elif modo == "filiais":
        visible = [active, *branches]
    elif modo == "escolhidas":
        extra = {uuid.UUID(x) for x in request.session.get("visiveis") or []}
        visible = [active, *[c for c in allowed if c in extra and c != active]]
    else:
        modo, visible = "", [active]
    # o tema da pessoa também fica na sessão: a página de erro (que não consulta o banco) segue a mesma escolha
    if request.session.get("tema") != (user[7] or "system"):
        request.session["tema"] = user[7] or "system"
    info = {c[0]: c for c in companies}
    return {
        "user": {"id": user[0], "login": user[1], "nome": user[2], "is_admin": bool(user[4]),
                 "is_developer": bool(user[5]), "developer_mode": bool(user[6]), "tema": user[7] or "system",
                 "tem_foto": bool(user[8])},
        "companies": [{"id": cid, "nome": info[cid][1], "cnpj": info[cid][2], "segmento": info[cid][3],
                       "nivel": nivel, "visivel": cid in visible} for cid, _n, nivel, _p in tree],
        "company_id": active,
        "company_ids": visible,
        "all_company_ids": allowed,
        "show_all": len(visible) > 1,
        "modo": modo,
        "filiais": branches,
        "active_company": info[active][1],
    }


def env_of(ctx: dict):
    return db.pooled_env(user_id=ctx["user"]["id"], company_id=ctx["company_id"], company_ids=ctx["company_ids"])


def _foto_da_conta(ctx: dict, *, apenas_existe: bool = False):
    """Foto da conta autenticada; se ausente, usa o parceiro vinculado."""
    with env_of(ctx) as env:
        from .renderer import image_type

        if ctx["user"].get("tem_foto"):
            campo_usuario = "substring(foto from 1 for 12)" if apenas_existe else "foto"
            foto = env.conn.execute(
                f"SELECT {campo_usuario} FROM core_user WHERE id=%s AND ativo",
                (ctx["user"]["id"],),
            ).fetchone()
            if foto and image_type(bytes(foto[0] or b"")):
                return True if apenas_existe else foto[0]
        if "mooduo_clientes" not in installed_modules(env.conn):
            return None
        if "core.parceiro" not in env or "foto" not in env["core.parceiro"]._fields:
            return None
        campos = "substring(p.foto from 1 for 12)" if apenas_existe else "p.foto"
        linha = env.conn.execute(
            f"""SELECT {campos} FROM core_user u JOIN core_parceiro p ON p.id = u.parceiro_id
                  WHERE u.id=%s AND u.ativo AND p.ativo AND octet_length(p.foto)>0
                    AND (p.company_id IS NULL OR p.company_id = ANY(%s))""",
            (ctx["user"]["id"], ctx["company_ids"]),
        ).fetchone()
        if not linha:
            return None
        if apenas_existe:
            from .renderer import image_type

            return bool(image_type(bytes(linha[0])))
        return linha[0]


@app.get("/conta/foto")
def foto_da_conta(request: Request):
    from fastapi.responses import Response

    from .renderer import image_type

    data = bytes(_foto_da_conta(load_context(request)) or b"")
    tipo = image_type(data)
    if not tipo:
        return Response(status_code=404)
    return Response(data, media_type=tipo, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


def sync_status(ctx: dict) -> dict:
    """Texto calmo para o indicador de sincronização (sempre visível)."""
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                         ("{" + ",".join(map(str, ctx["company_ids"])) + "}",))
            pending = conn.execute("SELECT count(*) FROM sync_outbox WHERE status IN ('pending','sending')").fetchone()[0]
            problems = conn.execute("SELECT count(*) FROM sync_outbox WHERE status IN ('rejected','dead')").fetchone()[0]
    offline = bool(relay_state.get("last_error"))
    if pending == 0 and problems == 0:
        return {"kind": "ok", "title": "Tudo sincronizado", "detail": "Seus dados estão em dia com a nuvem.",
                "pending": 0, "problems": 0}
    if problems and not pending:
        return {"kind": "error", "title": plural(problems, "registro precisa", "registros precisam") + " de atenção",
                "detail": "A nuvem recusou alguns envios. Veja em Sincronização.", "pending": 0, "problems": problems}
    text = plural(pending, "registro aguardando envio", "registros aguardando envio")
    if offline:
        return {"kind": "local", "title": "Operando local", "detail": text + ". Envio automático quando a internet voltar.",
                "pending": pending, "problems": problems}
    return {"kind": "syncing", "title": text, "detail": "Será enviado para a nuvem em instantes.",
            "pending": pending, "problems": problems}


def _garantir_grupos_de_acesso(conn) -> None:
    """Cada aplicativo instalado ganha o par de grupos Usuário/Administrador (e o restaurante, os papéis dele)."""
    try:
        from ..addons.mooduo_settings.acesso_padrao import garantir

        garantir(conn, [(a["key"], a["name"]) for a in apps_for(installed_modules(conn), conn)
                        if a.get("ready") and a["key"] not in ("sincronizacao", "configuracoes")])
    except Exception:  # noqa: BLE001 — nunca impede o sistema de subir
        import logging

        logging.getLogger("mooduo.acesso").warning("grupos de acesso não criados", exc_info=True)
    for _modulo, _nome in (("mooduo_salao", "salão"), ("mooduo_barbearia", "barbearia"),
                           ("mooduo_oficina", "oficina"),
                           ("mooduo_refrigeracao", "refrigeração")):                     # perfis dos módulos de ramo
        if _modulo in installed_modules(conn):
            try:
                import importlib

                importlib.import_module(f"mooduo.addons.{_modulo}.acesso").garantir(conn)
            except Exception:  # noqa: BLE001
                import logging

                logging.getLogger("mooduo.acesso").warning("perfis do %s não criados", _nome, exc_info=True)


def _hrefs_por_modelo() -> dict:
    """Caminho da lista de cada cadastro → modelo (o menu some quando a pessoa não pode ver aquele cadastro)."""
    from . import records as _R

    return {c["base"]: m for m, c in _R.CONFIG.items() if c.get("base")}


def _restringir_apps(conn, user_id, apps: list[dict]) -> list[dict]:
    """Aplicativos e menus conforme os grupos da pessoa (administrador vê tudo)."""
    import types

    from ..orm.acesso import Acesso

    ac = Acesso(types.SimpleNamespace(conn=conn, user_id=user_id))
    if ac.e_super():
        return apps
    ac._carregar()
    if ac.portal:                                          # cliente do portal: só o Chat, sem criar canal
        return [{**a, "menus": [m for m in a.get("menus", []) if m[1] == "/chat"]}
                for a in apps if a["key"] == "chat"]
    # Apps (instalar e desinstalar módulos) só para o administrador do sistema, como no Odoo 19 (base.group_system):
    # os grupos "Usuário" do app são dados a todos, então o filtro é explícito. Nenhum grupo é apagado.
    apps = [a for a in apps if a["key"] not in {"apps", "whatsapp_meta"}]
    base = _hrefs_por_modelo()

    def pode(href) -> bool:
        modelo = base.get(str(href).partition("?")[0])
        return modelo is None or ac.pode(modelo, "read")

    saida = []
    for a in apps:
        # A área do participante virá depois; nesta fase o catálogo é administrativo.
        if a["key"] == "treinamentos" and not (ac.tem_grupo("treinamentos", "Instrutor")
                                                or ac.tem_grupo("treinamentos", "Administrador")):
            continue
        if not ac.app_visivel(a.get("acesso_de", a["key"])):     # acesso_de: o tile segue o grupo do app de origem
            continue
        menus = []
        fonte = restaurante_menus(restaurante_papeis(ac)) if a["key"] == "restaurante" else a.get("menus", [])   # só o que o papel usa
        for label, href in fonte:
            if isinstance(href, (list, tuple)):
                sub_ = [(sl, sh) for sl, sh in href if pode(sh)]
                if sub_:
                    menus.append((label, sub_))
            elif pode(href):
                menus.append((label, href))
        saida.append({**a, "menus": menus} if a.get("menus") else a)
    return saida


def _restringir_vendas_da_loja(conn, user_id, apps: list[dict]) -> None:
    """Loja de roupas: Clientes e Relatórios (vendas) somem do menu de quem só tem o papel Estoquista."""
    i = next((n for n, a in enumerate(apps) if a["key"] == "loja_roupas"), None)
    if i is None:
        return
    import types

    from ..addons.mooduo_loja_roupas.acesso import pode_ver_vendas
    from ..orm.acesso import Acesso

    if not pode_ver_vendas(Acesso(types.SimpleNamespace(conn=conn, user_id=user_id))):
        fora = ("/loja-roupas/clientes", "/loja-roupas/relatorios")
        apps[i] = {**apps[i], "menus": [m for m in apps[i].get("menus", []) if m[1] not in fora]}   # cópia: APPS é global


def _entregas_assume_carrinhos(apps: list[dict], conn, ctx: dict) -> list[dict]:
    """App Entregas instalado e ligado para a empresa: Entregas e Recebimentos saem dos menus de Vendas e Compras (nos
    pedidos fica o botão do topo) e a lista de carrinhos (``/carrinhos``) passa a abrir dentro do app Entregas.

    Quem não tem acesso ao app também não vê os itens em Vendas e Compras; a lista continua no contexto de Vendas para
    essa pessoa (o botão do pedido abre o carrinho com ``?app=vendas``). "Notas em conferência" só aparece com a Entrada
    de mercadoria instalada, com a conferência ligada e para quem vê a Entrada (a lista e a regra são as dela)."""
    import types

    from ..orm.acesso import Acesso

    tem_entregas = any(a["key"] == "entregas" for a in apps)

    def sem_carrinhos(menus):
        return [m for m in menus if not (isinstance(m[1], str) and m[1].partition("?")[0] == "/carrinhos")]

    saida = []
    for a in apps:
        if a["key"] in ("vendas", "compras"):
            a = {**a, "menus": sem_carrinhos(a.get("menus", []))}
            if tem_entregas:
                a["prefixes"] = tuple(p for p in a.get("prefixes", ()) if p != "/carrinhos")
        elif a["key"] == "entregas":
            conferencia = ("mooduo_entrada" in installed_modules(conn)
                           and company_setting(ctx, "entrada.habilitar_conferencia") is not False
                           and Acesso(types.SimpleNamespace(conn=conn, user_id=ctx["user"]["id"])).app_visivel("entrada"))
            menus = [m for m in a.get("menus", []) if conferencia or not str(m[1]).startswith("/entrada/")]
            a = {**a, "menus": menus, "prefixes": tuple(a.get("prefixes", ())) + ("/carrinhos",)}
        saida.append(a)
    return saida


def _apps_dentro_de_outro(apps: list[dict]) -> list[dict]:
    """App com ``dentro_de`` (o Estoque dentro do Catálogo; Notas recebidas e Entrada de mercadoria dentro de Compras)
    não ganha ícone na grade: os menus dele passam para o app de destino, num submenu com o nome dele, e os endereços
    dele (``prefixes``) passam a valer como os do destino.

    O submenu entra antes do item ``antes_de`` (rótulo no destino) ou, sem ele, antes do primeiro submenu próprio do
    destino (as Tabelas do Catálogo). Com ``no_grupo`` (rótulo de um submenu do destino), os itens entram no fim desse
    submenu em vez de criar um novo (a Sincronização em Configurações › Operação); se a pessoa não vê esse submenu, ele
    é criado só com os itens, na posição de ``antes_de``. A navbar só desenha um nível de submenu: um submenu do app que
    entra (as Tabelas da Entrada) vai para o grupo "Configuração" do destino, no fim, em vez de virar submenu dentro de
    submenu.

    Só entram os menus de quem está pronto e que a pessoa pode ver (``apps`` já vem filtrado por módulo, ramo e acesso).
    Sem o app de destino na lista, nada muda. O módulo continua existindo: a guarda de módulo instalado olha ``APPS``."""
    chaves = {x["key"] for x in apps}
    saida = [a for a in apps if a.get("dentro_de") not in chaves]
    entrou: dict[str, set] = {}                  # rótulos dos submenus que cada destino já ganhou
    for a in apps:
        alvo_key = a.get("dentro_de")
        i = next((n for n, x in enumerate(saida) if x["key"] == alvo_key), None) if alvo_key else None
        if i is None or not a.get("ready") or not a.get("menus"):
            continue
        alvo = saida[i]
        menus = list(alvo.get("menus", []))
        grupo_config = "Configurações" if alvo_key == "compras" else "Configuração"
        itens, config = [], []
        for label, href in a["menus"]:
            (config if isinstance(href, (list, tuple)) else itens).extend(href if isinstance(href, (list, tuple))
                                                                          else [(label, href)])
        ja = entrou.setdefault(alvo_key, set())
        grupo = next((n for n, m in enumerate(menus) if a.get("no_grupo") and m[0] == a["no_grupo"]
                      and isinstance(m[1], (list, tuple))), None)
        if grupo is not None and itens:          # ``no_grupo``: os itens entram no fim de um submenu que já existe
            menus[grupo] = (menus[grupo][0], list(menus[grupo][1]) + itens)
            itens = []
        pos = next((n for n, m in enumerate(menus) if m[0] == a.get("antes_de")), None)
        if pos is None:
            pos = next((n for n, m in enumerate(menus) if isinstance(m[1], (list, tuple)) and m[0] not in ja
                        and m[0] != grupo_config), None)
        if pos is None:
            pos = next((n for n, m in enumerate(menus) if m[0] == grupo_config), len(menus))
        if itens:
            nome = a.get("no_grupo") or a["name"]    # sem o submenu de ``no_grupo`` à vista, ele nasce com estes itens
            menus.insert(pos, (nome, itens))
            ja.add(nome)
        if config:
            n = next((n for n, m in enumerate(menus) if m[0] == grupo_config and isinstance(m[1], (list, tuple))), None)
            if n is None:
                menus.append((grupo_config, config))
            else:
                menus[n] = (grupo_config, list(menus[n][1]) + config)
        saida[i] = {**alvo, "menus": menus, "prefixes": tuple(alvo.get("prefixes", ())) + tuple(a.get("prefixes", ()))}
    return saida


def _whatsapp_admin_nav(apps: list[dict], provedor) -> list[dict]:
    """O WhatsApp instalado tem um único app administrativo e ambos os canais no menu."""
    legado = next((a for a in apps if a["key"] == "whatsapp" and a.get("ready")), None)
    central = next((a for a in apps if a["key"] == "whatsapp_meta" and a.get("ready")), None)
    if legado is None or central is None:
        return apps
    unificado = {**central,
                 "href": "/whatsapp/evolution" if provedor == "evolution" else central["href"],
                 "prefixes": (*central["prefixes"], *legado["prefixes"]),
                 "menus": [("Meta API", list(central["menus"])),
                           ("Evolution API", "/whatsapp/evolution"),
                           ("Configurações", "/whatsapp/configuracoes")]}
    return [unificado if a is central else a for a in apps if a is not legado]


def apps_visiveis(ctx: dict) -> list:
    """Apps que a pessoa vê na grade e na barra: módulos instalados, ramo da empresa, grupos de acesso, papel e
    ``dentro_de``. Usado por ``render()`` em toda tela e pela busca de apps e menus (``/busca/menus``)."""
    with db.init_pool().connection() as conn:
        apps = apps_for(installed_modules(conn), conn)
        from ..addons.mooduo_core.segmentos import desligados as _desligados

        _fora = _desligados(conn, ctx["company_id"])       # módulos que o ramo da empresa não usa: somem da grade
        if _fora:
            apps = [x for x in apps if x.get("module") not in _fora]
        if "mooduo_petshop" in installed_modules(conn) and company_setting(ctx, "servicos.tipo_padrao") == "petshop":
            # pet shop: o tile Serviços (oficina) não aparece; o módulo continua existindo por trás do pet shop
            apps = [x for x in apps if x["key"] != "servicos"]
        _ramo_servicos = company_setting(ctx, "servicos.tipo_padrao")
        if (_ramo_servicos == "salao" and "mooduo_salao" in installed_modules(conn)) or (
                _ramo_servicos == "barbearia" and "mooduo_barbearia" in installed_modules(conn)) or (
                _ramo_servicos == "oficina" and "mooduo_oficina" in installed_modules(conn)) or (
                _ramo_servicos == "refrigeracao" and "mooduo_refrigeracao" in installed_modules(conn)):
            # salão, barbearia, oficina e refrigeração: o tile Serviços não aparece; o módulo continua por trás do
            # aplicativo do ramo
            apps = [x for x in apps if x["key"] != "servicos"]
        if ctx["user"].get("is_admin") and ctx.get("company_id") and "mooduo_ecommerce" in installed_modules(conn):
            from .ecommerce_web import CONFIG

            _base_ecommerce = "/site/ecommerce"
            _loja_menus = [
                ("E-commerce", [
                    ("Pedidos", _base_ecommerce + "/pedidos"),
                    ("Pedidos não pagos", _base_ecommerce + "/pedidos-nao-pagos"),
                    ("Produtos", _base_ecommerce + "/produtos"),
                    ("Avaliações", _base_ecommerce + "/avaliacoes"),
                    ("Categorias do e-commerce", _base_ecommerce + "/categorias")]),
                ("Relatórios", [("E-commerce", _base_ecommerce + "/relatorios")]),
                ("Configuração", [(rotulo, _base_ecommerce + "/config/" + slug) for rotulo, slug in CONFIG]),
            ]
            apps = [{**a, "menus": a["menus"] + _loja_menus} if a["key"] == "site" else a for a in apps]
        apps = _restringir_apps(conn, ctx["user"]["id"], apps)
        _restringir_vendas_da_loja(conn, ctx["user"]["id"], apps)
        if "mooduo_entregas" in installed_modules(conn) and "mooduo_entregas" not in _fora:
            apps = _entregas_assume_carrinhos(apps, conn, ctx)
    if ctx["user"].get("is_admin") and any(a["key"] == "whatsapp_meta" and a.get("ready") for a in apps):
        apps = _whatsapp_admin_nav(apps, company_setting(ctx, "servicos.wa_provedor"))
    if company_setting(ctx, "entrada.habilitar_conferencia") is False:
        for a in apps:
            if a["key"] == "entrada":
                a["menus"] = [m for m in a["menus"] if m[1] != "/entrada/conferencias/lista"]
    apps = _apps_dentro_de_outro(apps)      # depois dos recortes: Estoque, Notas e Entrada viram menus
    ramo_servicos = company_setting(ctx, "servicos.tipo_padrao")
    if ramo_servicos:                       # o ramo da empresa esconde os menus de Serviços que ele não usa
        from ..addons.mooduo_service.servico import menus_do_ramo

        for a in apps:
            if a["key"] == "servicos":
                a["menus"] = menus_do_ramo(a["menus"], ramo_servicos)
    for a in apps:                          # o papel (atendente, técnico, gerente) também recorta o menu de Serviços
        if a["key"] == "servicos":
            from ..addons.mooduo_service.acesso import menus_do_papel, papel_do_usuario

            with db.init_pool().connection() as conn:
                papel_servicos, _tec = papel_do_usuario(conn, ctx["user"]["id"], ctx["company_id"], ctx["user"]["is_admin"])
            a["menus"] = menus_do_papel(a["menus"], papel_servicos)
    for a in apps:                          # refrigeração: o menu Cadastros só aparece para o gerente e o administrador
        if a["key"] == "refrigeracao":
            from ..addons.mooduo_refrigeracao.acesso import e_gerente
            from ..addons.mooduo_refrigeracao.acesso import menus_do_papel as menus_da_refrigeracao

            with db.init_pool().connection() as conn:
                gerente = e_gerente(conn, ctx["user"]["id"], ctx["company_id"], ctx["user"]["is_admin"])
            a["menus"] = menus_da_refrigeracao(a["menus"], gerente)
    return apps


def render(request: Request, name: str, ctx: dict | None, **kw):
    toast = request.session.pop("toast", None)
    data = {"request": request, "ctx": ctx, "toast": toast, **kw}
    if ctx:
        from . import devtools

        devtools.atualizar_sessao(request, ctx)
        data["debug"] = devtools.ligado(request, ctx)
        data["debug_value"] = request.session.get("debug") or ("1" if ctx["user"].get("developer_mode") else "")
        data["sync"] = sync_status(ctx)
        data["tem_foto_usuario"] = _foto_da_conta(ctx, apenas_existe=True)
        _tz.set(company_setting(ctx, "geral.fuso") or "America/Manaus")
        data["apps"] = apps_visiveis(ctx)
        data["current_app"] = current_app(request.url.path, data["apps"])
        if request.url.path.startswith("/servicos") and not data["current_app"]:
            # lista/ficha do Serviços sem ?app=: o aplicativo do ramo da empresa (salão ou barbearia) continua aberto
            _chave_ramo = {"salao": "salao", "barbearia": "barbearia", "oficina": "oficina",
                           "refrigeracao": "refrigeracao"}.get(
                company_setting(ctx, "servicos.tipo_padrao"))
            if _chave_ramo:
                data["current_app"] = next((a for a in data["apps"] if a["key"] == _chave_ramo), None)
        # a fatura aberta a partir do pedido continua dentro do módulo de origem (Vendas/Compras), como no Odoo
        # e quem segue um link para um registro de outro módulo (produto, cliente…) também fica onde está: o link
        # leva ?app=<módulo atual>. O módulo de origem vale nas telas de registro; na lista ou no início ele solta.
        import re as _re

        # As telas da central Meta mantem o menu proprio tambem nas fichas.
        central_whatsapp = (data["current_app"] or {}).get("key") == "whatsapp_meta"
        param = None if central_whatsapp else request.query_params.get("app")
        if param and any(a["key"] == param for a in data["apps"]):
            if request.session.get("app_origem") != param:
                request.session.pop("crumb_origem", None)
            request.session["app_origem"] = param
            request.session["app_origem_path"] = request.url.path        # vale só para esta tela (e o salvar dela)
        origem = request.session.get("app_origem")
        # o módulo de origem vale em qualquer tela de registro (abrir outro produto pela seta do cabeçalho, voltar
        # pela trilha, salvar…) e só solta na lista ou no início, como o menu raiz do Odoo
        etiquetas_no_app = origem in ("vendas", "compras") and request.url.path in (
            "/cadastros/etiquetas", "/cadastros/etiquetas/novo")
        valido = not central_whatsapp and (bool(param) or etiquetas_no_app
                                           or (origem and _re.search(r"/[0-9a-f]{8}-[0-9a-f]{4}-", request.url.path)))
        if origem and valido:
            data["current_app"] = next((a for a in data["apps"] if a["key"] == origem), data["current_app"])
            if request.url.path.startswith("/financeiro/movimentos") and origem in ("vendas", "compras"):
                data["crumb_origem"] = request.session.get("crumb_origem")
        elif origem:
            request.session.pop("app_origem", None)
            request.session.pop("app_origem_path", None)
            request.session.pop("crumb_origem", None)
    ca = data.get("current_app")
    if ca and ca.get("menus"):
        # perfil, personalização e ?app=: a mesma função monta a busca da home (busca_menus.itens_busca)
        data["current_app"] = {**ca, "menus": menus_finais(ctx, ca)}
    return templates.TemplateResponse(request, name, data)


# Tabelas de referência e a configuração fiscal/contábil: quem opera o dia a dia (caixa, vendedor, estoquista) não
# precisa delas no menu. Aparecem para o administrador do sistema e para quem é "Administrador" do aplicativo
# (Configurações › Grupos de acesso). As telas continuam abrindo pelo endereço para quem tem permissão.
MENUS_SO_ADMIN_APP = frozenset({
    "/clientes/paises", "/clientes/estados", "/clientes/cidades", "/clientes/classes-fiscais",
    "/catalogo/ncm", "/catalogo/cest", "/catalogo/grupos-tributacao", "/catalogo/tipos-produto",
    "/entrada/tabelas/cfops", "/entrada/tabelas/cfop",
})
# A parte contábil do Financeiro: só para o grupo Financeiro › Contabilidade (e o administrador). Endereço completo,
# porque "Comissões a faturar" usa a mesma lista de itens de diário com outro filtro e continua para todos.
MENUS_CONTABEIS = frozenset({
    "/financeiro/movimentos?f=lancamentos", "/financeiro/lancamentos",
    "/financeiro/relatorios/dre", "/financeiro/relatorios/balanco", "/financeiro/relatorios/balancete",
    "/financeiro/relatorios/razao",
    "/financeiro/grupos", "/financeiro/diarios", "/financeiro/contas", "/financeiro/regras-contabeis",
})


def _href_base(href: str) -> str:
    return href.split("?", 1)[0]


def _so_admin(href: str) -> bool:
    return _href_base(href) in MENUS_SO_ADMIN_APP


def _filtrar_menus_admin(itens: list, tirar=_so_admin) -> list:
    saida = []
    for label, href in itens:
        if isinstance(href, (list, tuple)):
            sub = [(sl, sh) for sl, sh in href if not (isinstance(sh, str) and tirar(sh))]
            if sub:
                saida.append((label, sub))
        elif not (isinstance(href, str) and tirar(href)):
            saida.append((label, href))
    return saida


def _menus_do_perfil(ctx: dict, app: dict, acesso=None) -> list:
    """Menu do app sem as tabelas de administração (para quem não administra o sistema nem o aplicativo) e sem a
    parte contábil (para quem não é do grupo Financeiro › Contabilidade). ``acesso`` (algo com ``tem_grupo``) vem da
    busca da home, que monta o menu de todos os apps com uma consulta só; sem ele, o perfil é lido no banco."""
    menus = app["menus"]
    if ctx["user"].get("is_admin"):
        return menus
    def _contabil(h):
        return h in MENUS_CONTABEIS

    if _filtrar_menus_admin(menus) == list(menus) and _filtrar_menus_admin(menus, _contabil) == list(menus):
        return menus
    try:
        from ..addons.mooduo_settings.acesso_padrao import GRUPO_CONTABILIDADE

        if acesso is not None:
            admin_app = acesso.tem_grupo(app["key"], "Administrador")
            contabil = acesso.tem_grupo(*GRUPO_CONTABILIDADE)
        else:
            with env_of(ctx) as env:
                admin_app = env.acesso.tem_grupo(app["key"], "Administrador")
                contabil = env.acesso.tem_grupo(*GRUPO_CONTABILIDADE)
    except Exception:  # noqa: BLE001 — banco sem as tabelas de acesso: o menu fica como o app definiu
        log.exception("menus do perfil")
        return menus
    return _filtrar_menus_admin(menus, lambda h: (not admin_app and _so_admin(h)) or (not contabil and _contabil(h)))


def _aplicar_menu(itens: list, regras: dict, prefixo: str = "") -> list:
    """Rótulo, ordem e visibilidade escolhidos pela pessoa; sem regra, o item fica como o app definiu."""
    saida = []
    for i, (label, href) in enumerate(itens):
        chave = href if isinstance(href, str) else "grupo:" + label
        rotulo, pos, oculto = regras.get(chave, (None, None, False))
        if oculto:
            continue
        if not isinstance(href, str):
            filhos = _aplicar_menu(list(href), regras)
            if not filhos:
                continue
            href = filhos
        saida.append(((rotulo or label), href, pos if pos is not None else i))
    saida.sort(key=lambda x: x[2])
    return [(l, h) for l, h, _p in saida]


def _regras_do_menu(conn, user_id, app_key: str) -> dict:
    try:
        rows = conn.execute("SELECT chave, rotulo, posicao, oculto FROM settings_menu_usuario WHERE user_id=%s AND app_key=%s",
                            (user_id, app_key)).fetchall()
    except Exception:  # noqa: BLE001 — banco ainda sem a tabela
        return {}
    return {r[0]: (r[1], r[2], bool(r[3])) for r in rows}


def _menus_do_usuario(user_id, app: dict) -> list:
    with db.init_pool().connection() as conn:
        regras = _regras_do_menu(conn, user_id, app["key"])
    return _aplicar_menu(app["menus"], regras) if regras else app["menus"]


def _menus_no_app(app: dict) -> list:
    """Item de menu que abre uma tela de outro módulo (CT-e recebidas no Frete, por exemplo) leva ?app=<este módulo>:
    quem navega fica no menu e no ambiente de onde partiu, em vez de saltar para o módulo dono da tela."""
    prefixos = tuple(app.get("prefixes", ()))

    def com_app(href):
        if not isinstance(href, str) or not href.startswith("/") or any(href.startswith(p) for p in prefixos) or "app=" in href:
            return href
        return href + ("&" if "?" in href else "?") + "app=" + app["key"]

    saida = []
    for label, href in app["menus"]:
        saida.append((label, [(sl, com_app(sh)) for sl, sh in href] if isinstance(href, (list, tuple)) else com_app(href)))
    return saida


def company_setting(ctx: dict, key: str):
    """Valor efetivo de uma configuração para a empresa ativa (ou o padrão)."""
    from ..addons.mooduo_settings.models import get_value

    try:
        with env_of(ctx) as env:
            return get_value(env, key)
    except Exception:  # noqa: BLE001 — banco sem o módulo de configurações
        from ..addons.mooduo_settings.models import definition

        return definition(key).default_value()


def toast(request: Request, kind: str, text: str) -> None:
    request.session["toast"] = {"kind": kind, "text": text}


def friendly_error(exc: Exception) -> str:
    """Mensagem para o usuário. Também registra o erro (log + Logs de erro)."""
    from .errors import note_handled_error

    msg = _friendly_error(exc)
    if msg is None:
        rid = note_handled_error(exc, "erro inesperado ao salvar", nivel="error")
        return "Não foi possível salvar. Tente de novo; se continuar, fale com o suporte." + (
            f" Código: {rid}" if rid else "")
    note_handled_error(exc, msg)
    return msg


# Textos genéricos: a restrição do banco não tem mensagem própria (pode ser bug, não só dado do usuário).
MSG_REGISTRO_REPETIDO = "Esse registro já existe."
MSG_FORMATO_INVALIDO = "Algum campo está com formato inválido. Confira e tente de novo."
MSG_EMPRESA_FORMATO_INVALIDO = "Algum dado da empresa está com formato inválido. Confira e tente de novo."
MSG_NUMERO_GRANDE_DEMAIS = "Algum número está grande demais para o campo. Confira os valores e tente de novo."
MENSAGENS_GENERICAS = frozenset({MSG_REGISTRO_REPETIDO, MSG_FORMATO_INVALIDO, MSG_EMPRESA_FORMATO_INVALIDO,
                                 MSG_NUMERO_GRANDE_DEMAIS})


def _friendly_error(exc: Exception) -> str | None:
    if isinstance(exc, pgerr.UniqueViolation):
        d = str(exc.diag.constraint_name or "")
        if "sku" in d or d == "core_produto_company_id_sku_key":
            return "Já existe um produto com esse código nesta empresa. Use outro código."
        if d.startswith(("fiscal_ncm", "fiscal_cest")):
            return "Esse código já está cadastrado. Procure-o na lista."
        if "produto" in d:
            return "Já existe um produto com esse código nesta empresa. Use outro código."
        if "parceiro" in d:
            return "Já existe um cliente com esse CPF/CNPJ. Procure-o na lista."
        if "fin_conta" in d and "codigo" in d:
            return "Já existe uma conta com esse código nesta empresa."
        if d.startswith("clientes_pais"):
            return "Já existe um país com essa sigla."
        if d.startswith("clientes_estado"):
            return "Já existe um estado com essa sigla neste país."
        if d.startswith("clientes_cidade"):
            return "Já existe uma cidade com esse código IBGE."
        if d == "core_company_cnpj_key":
            return "Já existe uma empresa com esse CNPJ. Procure-a na lista (pode estar arquivada)."
        if d == "core_user_login_key":
            return "Já existe um usuário com esse login. Escolha outro."
        if d == "loja_grade_valor":
            return "Grade: há tamanho ou cor repetido neste modelo. Deixe uma linha só para cada tamanho e cada cor."
        if d == "infinitepay_config_ativa":
            return ("Esta empresa já tem uma conta InfinitePay ativa. Edite essa conta ou desmarque Ativo nela "
                    "antes de ativar outra.")
        return MSG_REGISTRO_REPETIDO
    if isinstance(exc, pgerr.CheckViolation):
        d = str(exc.diag.constraint_name or "")
        if "ncm" in d:
            return "O NCM precisa ter 8 números, sem pontos. Ex.: 09012100."
        if "cest" in d:
            return "O CEST precisa ter 7 números, sem pontos. Ex.: 0302100."
        if "cfop" in d:
            return "O CFOP tem 4 números. Ex.: 5102."
        if "natureza_receita" in d:
            return "A natureza da receita tem 3 números."
        if "imposto_seletivo" in d or "classe_tributaria" in d:
            return "Confira o Imposto Seletivo: CST com 3 números e classificação com 6 números."
        if d.startswith("core_company_"):
            return {"core_company_cep_check": "CEP: use os 8 números.",
                    "core_company_inscricao_estadual_check": "Inscrição estadual: só números (até 14) ou ISENTO.",
                    "core_company_inscricao_municipal_check": "Inscrição municipal: use letras e números.",
                    "core_company_cnpj_check": "O CNPJ precisa ter 14 números."}.get(
                d, MSG_EMPRESA_FORMATO_INVALIDO)
        if d.startswith("clientes_estado_aliquota"):
            return "A alíquota vai de 0 a 100."
        if "cpf_cnpj" in d:
            return "CPF precisa ter 11 números e CNPJ 14 números, sem pontos ou traços."
        if "preco" in d:
            return "O preço não pode ser negativo."
        return MSG_FORMATO_INVALIDO
    if isinstance(exc, pgerr.NumericValueOutOfRange):
        # o ORM já confere a precisão dos campos; chegar aqui é valor calculado/SQL direto (continua "nova")
        return MSG_NUMERO_GRANDE_DEMAIS
    if isinstance(exc, pgerr.InsufficientPrivilege):
        return "Você não tem acesso a essa empresa."
    if isinstance(exc, AccessError) and str(exc).startswith(("Só administradores", "Você não tem permissão")):
        return str(exc)
    if isinstance(exc, AccessError):
        return "Você não tem acesso a essa empresa. Troque a empresa no topo da tela."
    if isinstance(exc, (ValueError, DomainError)):
        return str(exc)
    return None


def only_digits(s: str | None) -> str | None:
    d = "".join(ch for ch in (s or "") if ch.isdigit())
    return d or None


def parse_price(s: str | None) -> Decimal:
    s = (s or "0").strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s or "0")
    except InvalidOperation:
        raise ValueError("Preço inválido. Use números, por exemplo 29,90.") from None


# ---------------------------------------------------------------------------
# Rotas: autenticação e empresa
# ---------------------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "login.html", None)


@app.post("/login")
def login(request: Request, login: str = Form(...), senha: str = Form(...)):
    from . import limite_login as _lim

    if "\x00" in login or "\x00" in senha:
        # o PostgreSQL recusa NUL em campo texto (DataError → 500); trata como login inválido
        toast(request, "error", "Usuário ou senha incorretos. Confira e tente de novo.")
        return RedirectResponse("/login", status_code=303)
    ip = _lim.ip_do_cliente(request)
    espera = _lim.segundos_bloqueado(ip, login)
    if espera:
        log.warning("login recusado (limite de tentativas): usuário=%s ip=%s", login.strip().lower()[:60], ip)
        toast(request, "error", _lim.mensagem(espera))
        resp = render(request, "login.html", None)
        resp.status_code = 429
        resp.headers["Retry-After"] = str(espera)
        return resp
    with db.init_pool().connection() as conn:
        row = conn.execute(
            """SELECT id, password_hash, company_id, is_developer, developer_mode, is_admin
                 FROM core_user WHERE login=%s AND ativo""",
            (login.strip().lower(),)).fetchone()
    if not row or not verify_password(senha, row[1]):
        _lim.registrar_falha(ip, login)
        toast(request, "error", "Usuário ou senha incorretos. Confira e tente de novo.")
        return RedirectResponse("/login", status_code=303)
    _lim.registrar_sucesso(login)
    from . import doisfatores as _2fa

    etapa2 = _2fa.apos_senha(request, row, login)       # 2FA ligado (ou exigido do admin): falta o código
    if etapa2 is not None:
        return etapa2
    request.session.clear()
    sess = {"uid": str(row[0]), "company_id": str(row[2])}
    if row[3] and row[4]:
        sess["debug"] = "1"
    request.session.update(sess)
    return RedirectResponse("/", status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.post("/conta/tema")
def conta_tema(request: Request, tema: str = Form("system"), next: str = Form("/")):
    """Cada pessoa escolhe o próprio tema (automático, claro ou escuro) no menu do avatar."""
    ctx = load_context(request)
    if tema not in ("system", "light", "dark"):
        raise HTTPException(400, "tema inválido")
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("UPDATE core_user SET tema=%s WHERE id=%s", (tema, ctx["user"]["id"]))
    request.session["tema"] = tema
    destino = next if next.startswith("/") and not next.startswith("//") else "/"
    return RedirectResponse(destino, status_code=303)


def _app_do_menu(request: Request, key: str):
    """App cujo menu a pessoa personaliza, com os apps de dentro já fundidos no dono (Estoque no Catálogo, por
    exemplo), igual ao menu que ela vê: o submenu de dentro é editável como parte do dono."""
    with db.init_pool().connection() as conn:
        apps = _apps_dentro_de_outro(apps_for(installed_modules(conn), conn))
    return next((a for a in apps if a["key"] == key), None), apps


def _dono_do_menu(key: str) -> str | None:
    """App de destino de quem fica dentro de outro (``dentro_de``): o menu dele se personaliza no destino."""
    return next((a["dentro_de"] for a in APPS if a["key"] == key and a.get("dentro_de")), None)


@app.get("/conta/menus", response_class=HTMLResponse)
def conta_menus(request: Request, app_key: str = Query("", alias="app")):
    """Cada pessoa escolhe o que aparece no menu de cada app: mostrar, renomear e reordenar."""
    ctx = load_context(request)
    dono = _dono_do_menu(app_key)
    if dono:                         # link antigo (?app=estoque, ?app=dfe…): o menu agora é o do app dono
        return RedirectResponse(f"/conta/menus?app={dono}", status_code=303)
    alvo, apps = _app_do_menu(request, app_key)
    with db.init_pool().connection() as conn:
        from ..addons.mooduo_core.segmentos import desligados as _desligados

        _fora = _desligados(conn, ctx["company_id"])
    # na lista e na escolha padrão, só os apps que a empresa usa, na ordem da tela inicial (o ramo primeiro)
    apps = [a for a in apps if a.get("menus") and a.get("ready") and a.get("module") not in _fora]
    if not alvo:
        alvo = next(iter(apps), None)
    if not alvo:
        return RedirectResponse("/", status_code=303)
    with db.init_pool().connection() as conn:
        regras = _regras_do_menu(conn, ctx["user"]["id"], alvo["key"])
    linhas = []                      # (n, nivel, chave, rótulo original, rótulo escolhido, posição, mostrar)

    def somar(itens, nivel):
        for i, (label, href) in enumerate(itens):
            chave = href if isinstance(href, str) else "grupo:" + label
            rotulo, pos, oculto = regras.get(chave, (None, None, False))
            if nivel == 0 and (label in ADMIN_MENUS and not ctx["user"]["is_admin"] or label in DEV_MENUS and not ctx["user"]["is_developer"]):
                continue
            linhas.append({"n": len(linhas), "nivel": nivel, "chave": chave, "original": label, "rotulo": rotulo or "",
                           "pos": pos if pos is not None else i, "mostrar": not oculto})
            if not isinstance(href, str):
                somar(href, 1)

    somar(alvo["menus"], 0)
    return render(request, "conta_menus.html", ctx, alvo=alvo, apps=apps, linhas=linhas,
                  personalizado=bool(regras), current_app=None)


@app.post("/conta/menus")
async def conta_menus_salvar(request: Request):
    ctx = load_context(request)
    form = await request.form()
    app_key = str(form.get("app", ""))
    alvo, _apps = _app_do_menu(request, app_key)
    if not alvo:
        raise HTTPException(400, "app inválido")
    linhas = []
    for k, v in form.multi_items():
        if k.startswith("k-"):
            n = k[2:]
            try:
                pos = int(str(form.get("p-" + n, "0")).strip() or 0)
            except ValueError:
                pos = 0
            linhas.append((str(v), str(form.get("r-" + n, "")).strip()[:60], pos, ("v-" + n) not in form))
    topo = {h if isinstance(h, str) else "grupo:" + l for l, h in alvo["menus"]}
    if linhas and all(o for c, _r, _p, o in linhas if c in topo):
        request.session["toast"] = {"kind": "error", "text": "Deixe pelo menos um item do menu à mostra."}
        return RedirectResponse(f"/conta/menus?app={app_key}", status_code=303)
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM settings_menu_usuario WHERE user_id=%s AND app_key=%s", (ctx["user"]["id"], app_key))
            for chave, rotulo, pos, oculto in linhas:
                conn.execute("INSERT INTO settings_menu_usuario (user_id, app_key, chave, rotulo, posicao, oculto) VALUES (%s,%s,%s,%s,%s,%s)",
                             (ctx["user"]["id"], app_key, chave, rotulo or None, pos, oculto))
    request.session["toast"] = {"kind": "success", "text": "Menu salvo."}
    return RedirectResponse(f"/conta/menus?app={app_key}", status_code=303)


@app.post("/conta/menus/restaurar")
def conta_menus_restaurar(request: Request, app_key: str = Form("", alias="app")):
    ctx = load_context(request)
    app_key = _dono_do_menu(app_key) or app_key
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM settings_menu_usuario WHERE user_id=%s AND app_key=%s", (ctx["user"]["id"], app_key))
    request.session["toast"] = {"kind": "success", "text": "Menu voltou ao padrão."}
    return RedirectResponse(f"/conta/menus?app={app_key}", status_code=303)


@app.post("/empresa")
def switch_company(request: Request, company_id: str = Form(""), show_all: str | None = Form(None),
                   modo: str | None = Form(None), alternar: str | None = Form(None), next: str = Form("/")):
    """Troca a empresa ativa e/ou o que se vê (só a ativa, com filiais, escolhidas ou todas)."""
    ctx = load_context(request)
    try:
        cid = uuid.UUID(company_id) if company_id else ctx["company_id"]
    except ValueError:
        raise HTTPException(400, "empresa inválida") from None
    if cid not in ctx["all_company_ids"]:
        raise HTTPException(403, "empresa não permitida")
    nomes = {c["id"]: c["nome"] for c in ctx["companies"]}
    request.session.pop("show_all", None)
    if alternar:  # caixinha ao lado da empresa: inclui/tira da visão sem trocar a ativa
        alvo = uuid.UUID(alternar)
        if alvo not in ctx["all_company_ids"]:
            raise HTTPException(403, "empresa não permitida")
        vis = [c for c in ctx["company_ids"] if c != ctx["company_id"]]
        vis = [c for c in vis if c != alvo] if alvo in vis else [*vis, alvo]
        request.session.update({"company_id": str(ctx["company_id"]), "modo": "escolhidas" if vis else "",
                                "visiveis": [str(c) for c in vis]})
        n = len(vis) + 1
        toast(request, "success", f"Vendo dados de {plural(n, 'empresa', 'empresas')}. "
                                  f"Cadastros novos continuam em {ctx['active_company']}.")
    else:
        if show_all:
            modo = "todas"
        modo = modo if modo in ("", "filiais", "todas") else ""
        request.session.update({"company_id": str(cid), "modo": modo, "visiveis": []})
        nome = nomes[cid]
        toast(request, "success", {"": f"Agora você está em {nome}.",
                                   "todas": f"Criando em {nome} e vendo todas as suas empresas.",
                                   "filiais": f"Criando em {nome} e vendo também as filiais."}[modo])
    target = next if next.startswith("/") and not next.startswith("//") else "/"
    return RedirectResponse(target, status_code=303)


# ---------------------------------------------------------------------------
# Apps (menu principal, no estilo do cliente web do Odoo 19)
# ---------------------------------------------------------------------------
# Cada app tem: chave, nome, rota inicial, módulo que o habilita e menus próprios.
# Apps de módulos ainda não instalados aparecem na grade como "Em breve".
# A ordem da lista é a ordem da tela inicial (como o ``sequence`` do Odoo 19): primeiro o app do ramo, depois PDV,
# Vendas, Compras, Catálogo, Clientes, Financeiro, Fiscal, Frete, Site, Chat, os apps do Studio (apps_for), Apps e
# Configurações. Os apps de ramo ficam antes de Serviços (o primeiro prefixo que confere vale). No fim, os que não têm
# ícone e aparecem dentro de outro app (``dentro_de``). Decisão do Italo em 04/12 (plano-menus-home, D1).
APPS: list[dict] = [
    {"key": "restaurante", "name": "Restaurante", "href": "/restaurante/painel", "module": "mooduo_pos_restaurant",
     "prefixes": ("/restaurante",), "menus": restaurante_menus()},
    {"key": "petshop", "name": "Pet shop", "href": "/petshop/pets", "module": "mooduo_petshop", "prefixes": ("/petshop",),
     "menus": [("Pets", "/petshop/pets"), ("Banho e tosa", "/petshop/atendimentos"), ("Pacotes", "/petshop/pacotes"),
               ("Pacotes vendidos", "/petshop/vendas"), ("Avisos do dia", "/petshop/avisos"),
               ("Modelos de termo", "/petshop/termos")]},
    {"key": "salao", "name": "Salão de beleza", "href": "/salao", "module": "mooduo_salao",
     "prefixes": ("/salao",),
     "menus": [("Painel", "/salao"), ("Agenda", "/servicos/agenda"), ("Atendimentos", "/servicos"), ("Clientes", "/clientes"),
               ("Cadastros", [("Serviços do salão", "/servicos/tipos"), ("Cadeiras e salas", "/servicos/recursos"),
                              ("Agendamentos", "/servicos/agendamentos"), ("Situações", "/servicos/situacoes"),
                              ("Acesso aos serviços", "/servicos/acessos")])]},
    {"key": "barbearia", "name": "Barbearia", "href": "/barbearia", "module": "mooduo_barbearia",
     "prefixes": ("/barbearia",),
     "menus": [("Painel", "/barbearia"), ("Agenda", "/servicos/agenda"), ("Atendimentos", "/servicos"), ("Clientes", "/clientes"),
               ("Cadastros", [("Serviços da barbearia", "/servicos/tipos"), ("Cadeiras", "/servicos/recursos"),
                              ("Agendamentos", "/servicos/agendamentos"), ("Situações", "/servicos/situacoes"),
                              ("Acesso aos serviços", "/servicos/acessos")])]},
    # Oficina antes de Serviços: o cadastro de veículos (/servicos/veiculos…) é do aplicativo da oficina (a primeira
    # entrada cujo prefixo confere vale para o menu e para a guarda do módulo).
    {"key": "oficina", "name": "Oficina", "href": "/oficina", "module": "mooduo_oficina",
     "prefixes": ("/oficina", "/servicos/veiculos"),
     "menus": [("Painel", "/oficina"), ("Ordens de serviço", "/servicos"), ("Agenda", "/servicos/agenda"),
               ("Veículos", "/servicos/veiculos"), ("Clientes", "/clientes"),
               ("Cadastros", [("Tipos de atendimento", "/servicos/tipos"), ("Situações", "/servicos/situacoes"),
                              ("Checklist", "/servicos/checklist"),
                              ("Modelos de veículo", "/servicos/veiculos/modelos"),
                              ("Marcas de veículo", "/servicos/veiculos/marcas"),
                              ("Fabricantes de veículo", "/servicos/veiculos/fabricantes"),
                              ("Recursos da agenda", "/servicos/recursos"), ("Agendamentos", "/servicos/agendamentos"),
                              ("Apontamentos de horas", "/servicos/apontamentos"),
                              ("Acesso aos serviços", "/servicos/acessos")])]},
    # refrigeração: só painel, OS e agenda (sem Relatórios); o "Cadastros" é do gerente e do administrador
    # (mooduo_refrigeracao/acesso.py::menus_do_papel). OS e agenda são as do Serviços, sem duplicar.
    {"key": "refrigeracao", "name": "Refrigeração", "href": "/refrigeracao", "module": "mooduo_refrigeracao",
     "prefixes": ("/refrigeracao",),
     "menus": [("Painel", "/refrigeracao"), ("Ordens de serviço", "/servicos"), ("Agenda", "/servicos/agenda"),
               ("Cadastros", [("Tipos de atendimento", "/servicos/tipos"), ("Situações", "/servicos/situacoes"),
                              ("Checklist", "/servicos/checklist"),
                              ("Equipamentos dos clientes", "/servicos/ativos"),
                              ("Recursos da agenda", "/servicos/recursos"),
                              ("Acesso aos serviços", "/servicos/acessos")])]},
    # Loja de roupas: ligada por empresa pelo ramo "Varejo › Loja de roupas" (mooduo_core/segmentos.py).
    {"key": "loja_roupas", "name": "Loja de roupas", "href": "/loja-roupas/modelos", "module": "mooduo_loja_roupas",
     "prefixes": ("/loja-roupas",), "menus": [("Modelos", "/loja-roupas/modelos"), ("Variações", "/loja-roupas/variacoes"),
                                              ("Estoque", "/loja-roupas/estoque"), ("Clientes", "/loja-roupas/clientes"),
                                              ("Relatórios", "/loja-roupas/relatorios")]},
    {"key": "servicos", "name": "Serviços", "href": "/servicos", "module": "mooduo_service",
     "prefixes": ("/servicos",), "menus": [
         ("Ordens de serviço", "/servicos"),
         ("Agenda", "/servicos/agenda"),
         ("Relatórios", "/servicos/relatorios"),
         ("Tabelas", [("Acesso aos serviços", "/servicos/acessos"),
                      ("Apontamentos de horas", "/servicos/apontamentos"),
                      ("Agendamentos", "/servicos/agendamentos"),
                      ("Recursos da agenda", "/servicos/recursos"),
                      ("Tipos de atendimento", "/servicos/tipos"),
                      ("Tipos de ativo", "/servicos/tipos-ativo"),
                      ("Ativos dos clientes", "/servicos/ativos"),
                      ("Situações", "/servicos/situacoes"),
                      ("Equipamentos", "/servicos/equipamentos"),
                      ("Checklist", "/servicos/checklist")])]},
    {"key": "pdv", "name": "PDV Varejo", "href": "/pdv", "module": "mooduo_pos_retail",
     "prefixes": ("/pdv",), "menus": [
         ("Caixa", "/pdv"),
         ("Controle de caixa", "/pdv/controle"),
         ("Cadastros", [("Caixas", "/pdv/caixas")])]},
    {"key": "vendas", "name": "Vendas", "href": "/vendas", "module": "mooduo_fatura",
     "prefixes": ("/vendas", "/carrinhos", "/devolucao-venda"), "menus": [("Pedidos de venda", "/vendas"),
                                                    ("Entregas", "/carrinhos?f=entrega&app=vendas"),
                                                    ("Devolução de Venda", "/financeiro/movimentos?f=devolucoes_venda&app=vendas"),
                                                    ("Configurações", [("Configuração de etiqueta", "/cadastros/etiquetas")])]},
    {"key": "compras", "name": "Compras", "href": "/compras", "module": "mooduo_fatura",
     "prefixes": ("/compras", "/devolucao-compra"), "menus": [("Pedidos de compra", "/compras"),
                                        ("Recebimentos", "/carrinhos?f=recebimento&app=compras"),
                                        ("Devoluções de compra", "/financeiro/movimentos?f=devolucoes_compra&app=compras"),
                                        ("Configurações", [("Configuração de etiqueta", "/cadastros/etiquetas")])]},
    # Entregas (opcional, por empresa): com o app ligado, /carrinhos passa a ser dele e Entregas/Recebimentos saem de
    # Vendas e Compras (_entregas_assume_carrinhos). O prefixo /carrinhos não entra aqui: sem o app, a guarda de módulo
    # (que lê APPS) e o menu continuam tratando a lista como de Vendas.
    {"key": "entregas", "name": "Entregas", "href": "/entregas", "module": "mooduo_entregas", "prefixes": ("/entregas",),
     "menus": [("Todos", "/entregas"), ("Envios", "/entregas?f=entrega"), ("Recebimentos", "/entregas?f=recebimento"),
               ("Notas em conferência", "/entrada/conferencias/lista?f=est_aberta"),
               ("Configuração", [("Métodos de entrega", "/entregas/metodos"),
                                 ("Simular frete", "/entregas/simular"), ("Minha conta", "/entregas/minha-conta")])]},
    {"key": "catalogo", "name": "Catálogo", "href": "/produtos", "module": "mooduo_core",
     "prefixes": ("/produtos", "/catalogo"), "menus": [
         ("Produtos", "/produtos"), ("Cadastrar vários", "/produtos/lote"),
         ("Tabelas", [("Categorias", "/catalogo/categorias"), ("Tipos de produto", "/catalogo/tipos-produto"),
                      ("NCM", "/catalogo/ncm"), ("CEST", "/catalogo/cest"),
                      ("Grupos de tributação", "/catalogo/grupos-tributacao"), ("Fabricantes", "/catalogo/fabricantes"),
                      ("Marcas", "/catalogo/marcas"), ("Linhas", "/catalogo/linhas"),
                      ("Sublinhas", "/catalogo/sublinhas")])]},
    {"key": "contatos", "name": "Clientes", "href": "/clientes", "module": "mooduo_core",
     "prefixes": ("/clientes",), "menus": [
         ("Clientes", "/clientes"),
         ("Tabelas", [("Classes de cliente", "/clientes/classes"), ("Grupos de clientes", "/clientes/grupos"),
                      ("Classes fiscais", "/clientes/classes-fiscais"),
                      ("Países", "/clientes/paises"), ("Estados", "/clientes/estados"),
                      ("Cidades", "/clientes/cidades")]),
         ("Consulta na venda", "/clientes/consulta"),
         ("Atalhos", [("Pagamento à vista", "/clientes/a-vista"), ("Clientes avulsos", "/clientes/avulsos")])]},
    {"key": "financeiro", "name": "Financeiro", "href": "/financeiro/painel", "module": "mooduo_financeiro",
     "prefixes": ("/financeiro", "/infinitepay"), "menus": [
         ("Painel", "/financeiro/painel"),
         ("Operação", [("Faturas de cliente", "/financeiro/movimentos?f=vendas"),
                       ("Faturas de fornecedor", "/financeiro/movimentos?f=compras"),
                       ("Lançamentos", "/financeiro/movimentos?f=lancamentos"),
                       ("Itens de diário", "/financeiro/lancamentos"),
                       ("Comissões a faturar", "/financeiro/lancamentos?f=comissao"),
                       ("Débitos de comissão", "/financeiro/movimentos?f=debitos_comissao"),
                       ("Extrato bancário", "/financeiro/extratos-bancarios")]),
         ("Relatórios", [("DRE", "/financeiro/relatorios/dre"),
                         ("Balanço patrimonial", "/financeiro/relatorios/balanco"),
                         ("Livro de caixa", "/financeiro/relatorios/caixa"),
                         ("Balancetes", "/financeiro/relatorios/balancete"),
                         ("Livro razão", "/financeiro/relatorios/razao")]),
         ("Configurações", [("Grupo de Contas", "/financeiro/grupos"),
                            ("Bancos", "/financeiro/bancos"),
                            ("Contas bancárias", "/financeiro/contas-bancarias"),
                            # "Integrações bancárias" (/financeiro/conexoes-bancarias) e "Cobranças Pix" (/financeiro/cobrancas-pix)
                            # voltam ao menu quando as telas existirem: sem rota, o clique dava 404 (SM-47).
                            ("Conciliações", "/financeiro/conciliacoes"),
                            ("Diários", "/financeiro/diarios"),
                            ("Plano de Contas", "/financeiro/contas"),
                            ("Regras contábeis", "/financeiro/regras-contabeis")])]},
    # A Pagar e A Receber: telas próprias do app de contas (mooduo/web/contas_web.py), separadas do Financeiro, que
    # tem a ação de pagar e o boleto. ``module``: o Financeiro (módulo base, instalado em toda empresa), então os tiles e
    # as telas não dependem de nenhum opcional. ``acesso_de``: quem não vê o Financeiro não vê os tiles nem as telas.
    # ``prefixes``: a própria tela (não a do Financeiro), para o item ativo do menu. ``custom``: ícone de cor com
    # pictograma (o de app do Studio), porque _ui.html não tem ícone de app para contas a pagar/receber.
    {"key": "a_pagar", "name": "A Pagar", "href": "/contas/pagar", "module": "mooduo_financeiro",
     "prefixes": ("/contas/pagar",), "acesso_de": "financeiro", "menus": [], "custom": True, "icon": "banknote",
     "color": "#6D4AE0"},
    {"key": "a_receber", "name": "A Receber", "href": "/contas/receber", "module": "mooduo_financeiro",
     "prefixes": ("/contas/receber",), "acesso_de": "financeiro", "menus": [], "custom": True, "icon": "wallet",
     "color": "#6D4AE0"},
    {"key": "fiscal", "name": "Fiscal", "href": "/fiscal", "module": "mooduo_fiscal_br", "prefixes": ("/fiscal",),
     "menus": [("Documentos emitidos", "/fiscal?aba=documentos"), ("Notas pendentes", "/fiscal/pendentes"),
               ("Eventos", "/fiscal?aba=eventos"),
               ("Tentativas e rejeições", "/fiscal?aba=tentativas"),
               ("Habilitação das empresas", "/fiscal?aba=habilitacao"),
               ("SPED", "/fiscal/sped"), ("NFS-e do Portal", "/fiscal/nfse-portal")]},
    {"key": "frete", "name": "Frete", "href": "/frete/viagens", "module": "mooduo_frete", "prefixes": ("/frete",),
     "menus": [("Viagens (MDF-e)", "/frete/viagens"),
               ("Fichas de frete (CT-e)", "/frete/conhecimentos"),
               ("Cadastros", [("Frota", "/frete/veiculos"), ("Condutores", "/frete/condutores")]),
               ("Tabelas de frete", "/frete/tabelas"), ("Trechos (roteirização)", "/frete/trechos"),
               ("Praças de pedágio", "/frete/pracas"),
               ("Frete recebido (CT-e)", "/dfe?aba=cte"), ("Documentos fiscais emitidos", "/fiscal?aba=documentos")]},
    {"key": "site", "name": "Site", "href": "/site/sites", "module": "mooduo_website",
     "prefixes": ("/site", "/s/"), "menus": [("Sites", "/site/sites"), ("Meu site", "/site"), ("Mensagens", "/site/envios")]},
    # Chat interno da equipe (mooduo_mensagens): liga por empresa em Módulos por empresa ("Chat interno", segmentos.py).
    {"key": "chat", "name": "Chat", "href": "/chat", "module": "mooduo_mensagens", "prefixes": ("/chat",),
     "menus": [("Canais", "/chat"), ("Novo canal", "/chat/novo")]},
    # Ponto eletrônico (mooduo_ponto, instalado sob demanda): bater o ponto e ver as marcações.
    {"key": "ponto", "name": "Ponto", "href": "/ponto", "module": "mooduo_ponto",
     "prefixes": ("/ponto",),
     "menus": [("Bater ponto", "/ponto"), ("Registros de ponto", "/ponto/registros"),
               ("Configuração", [("Jornadas", "/ponto/cadastros/jornadas"), ("Vínculos", "/ponto/cadastros/vinculos")])]},
    {"key": "whatsapp", "name": "WhatsApp", "href": "/whatsapp/configuracoes", "module": "mooduo_whatsapp",
     "prefixes": ("/whatsapp/configuracoes", "/whatsapp/evolution"),
     "menus": [("Configurações do WhatsApp", "/whatsapp/configuracoes"), ("Evolution API", "/whatsapp/evolution")]},
    {"key": "apps", "name": "Apps", "href": "/modulos", "module": "mooduo_core",
     "prefixes": ("/modulos",), "menus": [("Módulos", "/modulos")]},   # Técnico fica em Configurações
    # Como Definições do Odoo: poucos itens na barra; o resto abre em lista sob o item. A barra só desenha um
    # nível de submenu, então Operação junta Pagamentos, Balanças e Sincronização numa lista só. Minha segurança
    # fica na página Configurações Gerais (bloco "Minha conta").
    {"key": "configuracoes", "name": "Configurações", "href": "/configuracoes", "module": "mooduo_settings",
     "prefixes": ("/configuracoes", "/studio"), "menus": [
         ("Configurações Gerais", "/configuracoes"),
         ("Usuários e Empresas", [("Usuários", "/configuracoes/usuarios"), ("Grupos de acesso", "/configuracoes/grupos"), ("Empresas", "/configuracoes/empresas"),
                                  ("Módulos por empresa", "/configuracoes/modulos-empresa")]),
         ("Operação", [("Formas de pagamento", "/configuracoes/formas-pagamento"),
                       ("Condições de pagamento", "/configuracoes/condicoes-pagamento"),
                       ("Balanças", "/configuracoes/balancas"),
                       ("Log de testes das balanças", "/configuracoes/balancas/log")]),
         ("Comunicação", [("Painel de e-mail", "/configuracoes/email"),
                          ("Servidor de e-mail", "/configuracoes/email/servidores"),
                          ("E-mails enviados", "/configuracoes/email/mensagens"),
                          ("Modelos de e-mail", "/configuracoes/email/modelos"),
                          ("Descadastros (LGPD)", "/configuracoes/email/descadastros")]),
         ("Técnico", [("Sequências", "/configuracoes/sequencias"),
                      ("Layout de documentos", "/configuracoes/layout"),
                      ("Modelos", "/configuracoes/tecnico/modelos"),
                      ("Campos", "/configuracoes/tecnico/campos"),
                      ("Visões", "/studio/visoes"),
                      ("Regras de registro", "/configuracoes/tecnico/regras"),
                      ("Direitos de acesso", "/configuracoes/tecnico/direitos"),
                      ("Ações do servidor", "/studio/acoes"),
                      ("Ações programadas", "/studio/agendadas"),
                      ("Regras de automação", "/studio/automacoes"),
                      ("Auditoria", "/studio/auditoria"),
                      ("Logs de erro", "/configuracoes/tecnico/logs")])]},
    # Treinamentos: catálogo privado, instalação e ativação explícitas por empresa.
    {"key": "treinamentos", "name": "Treinamentos", "href": "/treinamentos/cursos", "module": "mooduo_treinamentos",
     "prefixes": ("/treinamentos",), "custom": True, "icon": "file-text", "color": "#0B6E4F",
     "menus": [("Cursos", "/treinamentos/cursos")]},
    # Locação (opcional, por empresa): contratos, retirada e devolução com estoque; os cadastros de bens e cláusulas.
    # ``custom``: ícone de cor com pictograma (o de app do Studio), porque _ui.html não tem ícone de app para locação.
    {"key": "locacao", "name": "Locação", "href": "/locacao/contratos", "module": "mooduo_locacao", "prefixes": ("/locacao",),
     "custom": True, "icon": "file-text", "color": "#B45309",
     "menus": [("Contratos", "/locacao/contratos"), ("Disponibilidade", "/locacao/disponibilidade"),
               ("Bens locáveis", "/locacao/bens"),
               ("Cadastros", [("Tabela de preços", "/locacao/precos"), ("Modelos de contrato", "/locacao/modelos")])]},
    # Personalizador 3D (sob demanda, D13): catálogo; editor, projetos e administração nas etapas seguintes.
    {"key": "personalizador_3d", "name": "Personalizador 3D", "href": "/3d", "module": "mooduo_3d", "prefixes": ("/3d",),
     "menus": [("Projetos", "/3d"), ("Catálogo de modelos", "/3d/modelos")]},
    # Sincronização: sem ícone na grade; os itens entram no fim do grupo Operação de Configurações (``no_grupo``;
    # sem Operação à vista, ela nasce antes de Comunicação). A pílula do cabeçalho continua sendo a entrada do dia a dia.
    {"key": "sincronizacao", "name": "Sincronização", "href": "/sincronizacao", "module": "mooduo_sync",
     "prefixes": ("/sincronizacao",), "dentro_de": "configuracoes", "no_grupo": "Operação",
     "antes_de": "Comunicação",
     "menus": [("Sincronização pendente", "/sincronizacao?ver=pendentes"),
               ("Histórico de sincronização", "/sincronizacao?ver=todos")]},
    # Notas recebidas e Entrada de mercadoria: sem ícone na grade; os menus aparecem em Compras (``dentro_de``)
    {"key": "dfe", "name": "Notas recebidas", "href": "/dfe", "module": "mooduo_dfe", "prefixes": ("/dfe",),
     "dentro_de": "compras", "antes_de": "Devoluções de compra",
     "menus": [("NF-e recebidas", "/dfe?aba=nfe"), ("CT-e tomados", "/dfe?aba=cte"),
               ("Resumos e eventos", "/dfe?aba=resumos"), ("Erros", "/dfe?aba=erros")]},
    {"key": "entrada", "name": "Entrada de mercadoria", "href": "/entrada", "module": "mooduo_entrada",
     "prefixes": ("/entrada",), "dentro_de": "compras", "antes_de": "Devoluções de compra",
     "menus": [("Notas de entrada", "/entrada"), ("Conferências", "/entrada/conferencias/lista"),
               ("Contas a pagar", "/entrada/parcelas/lista"),
               ("Tabelas", [("CFOP", "/entrada/tabelas/cfops"),
                            ("CFOP de entrada", "/entrada/tabelas/cfop")])]},
    # Estoque: sem ícone na grade; Saldo e Movimentos aparecem no Catálogo (``dentro_de``, ver _apps_dentro_de_outro)
    {"key": "estoque", "name": "Estoque", "href": "/estoque", "module": "mooduo_estoque", "prefixes": ("/estoque",),
     "dentro_de": "catalogo",
     "menus": [("Saldo", "/estoque"), ("Movimentos", "/estoque/movimentos")]},
    {"key": "whatsapp_meta", "name": "WhatsApp", "href": "/whatsapp-meta",
     "module": "mooduo_whatsapp", "prefixes": ("/whatsapp-meta",),
     "menus": [("Modelos", "/whatsapp-meta/modelos"), ("Mensagens", "/whatsapp-meta/mensagens"), ("Contas", "/whatsapp-meta/contas")]},
    {"key": "mcp", "name": "Conexões MCP", "href": "/integracoes/mcp", "module": "mooduo_mcp",
     "prefixes": ("/integracoes/mcp",),
     "menus": [("Operação", [("Conexões", "/integracoes/mcp"),
                              ("Emitir token", "/integracoes/mcp/novo"),
                              ("Testar conexão", "/integracoes/mcp/testar"),
                              ("Requisições", "/integracoes/mcp/requisicoes")]),
               ("Configuração", [("Servidor", "/integracoes/mcp/servidor")])]},
]
# Menus que só administradores veem (as telas também recusam quem não é).
ADMIN_MENUS = {"Usuários e Empresas", "Comunicação", "Métodos de entrega"}
# Módulos técnicos: só quem o administrador marcou como desenvolvedor.
DEV_MENUS = {"Técnico"}
MODULE_APP = {a["module"]: a["key"] for a in APPS if not a.get("href")}
MODULE_APP.update({"mooduo_core": "catalogo", "mooduo_sync": "sincronizacao", "mooduo_pos_base": "pdv", "mooduo_ponto": "ponto",
                   "mooduo_pos_retail": "pdv", "mooduo_settings": "configuracoes", "mooduo_mcp": "mcp", "mooduo_whatsapp": "whatsapp_meta"})


def installed_modules(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state='installed'")}


def custom_apps(conn) -> list[dict]:
    """Apps dos módulos criados no Studio (instalados e marcados como aplicativo)."""
    try:
        rows = conn.execute(
            """SELECT m.name, m.display_name, m.icon, m.color,
                      (SELECT array_agg(sm.model || '|' || sm.label ORDER BY sm.sequence, sm.created_at)
                         FROM studio_model sm WHERE sm.module = m.name)
                 FROM studio_module m JOIN mooduo_module_state s ON s.name = m.name AND s.state = 'installed'
                WHERE m.application ORDER BY m.created_at""").fetchall()
    except psycopg.Error:
        return []
    out = []
    for name, label, icon, color, models in rows:
        models = [x.split("|", 1) for x in (models or [])]
        menus = [(lbl, f"/x/{mdl}") for mdl, lbl in models]
        out.append({"key": name, "name": label, "href": menus[0][1] if menus else f"/studio/modulos/{name}",
                    "module": name, "custom": True, "icon": icon, "color": color, "ready": True,
                    "prefixes": tuple(f"/x/{mdl}" for mdl, _l in models), "menus": menus or [("Módulo", f"/studio/modulos/{name}")]})
    return out


def apps_for(installed: set[str], conn=None) -> list[dict]:
    out = []
    for a in APPS:
        ready = bool(a.get("href")) and a["module"] in installed
        if a["key"] == "whatsapp_evolution" or (a["key"] == "whatsapp_meta" and not ready):
            continue
        if a['key'] == 'financeiro' and 'mooduo_infinitepay' in installed:
            a = {**a, 'menus': [*a['menus'], ('InfinitePay', [('Cobranças', '/infinitepay'),
                                                            ('Conta recebedora', '/infinitepay/contas')])]}
        out.append({**a, "ready": ready})
    if conn is not None:
        custom = custom_apps(conn)
        idx = next((i for i, a in enumerate(out) if a["key"] == "apps"), len(out))
        out[idx:idx] = custom
    return out


def current_app(path: str, apps: list[dict] | None = None) -> dict | None:
    for a in apps or APPS:
        if any(path.startswith(p) for p in a.get("prefixes", ())):
            return a
    return None


def url_with(request: Request, **changes) -> str:
    """URL da página atual trocando parâmetros (None remove; listas viram repetidos)."""
    params: dict[str, list[str]] = {}
    for k, v in request.query_params.multi_items():
        params.setdefault(k, []).append(v)
    for k, v in changes.items():
        if v is None or v == [] or v == "":
            params.pop(k, None)
        elif isinstance(v, (list, tuple, set)):
            params[k] = [str(x) for x in v]
        else:
            params[k] = [str(v)]
    if "offset" not in changes and any(k in changes for k in ("q", "f", "g")):
        params.pop("offset", None)
    from urllib.parse import urlencode

    qs = urlencode([(k, x) for k, vs in params.items() for x in vs])
    return request.url.path + ("?" + qs if qs else "")


def flat_menus(menus: list) -> list[tuple[str, str]]:
    """Menus com submenus (label, [(label, href)…]) viram uma lista simples."""
    out = []
    for label, href in menus:
        if isinstance(href, (list, tuple)):
            out += list(href)
        else:
            out.append((label, href))
    return out


# Menus que só redirecionam para a tela de outro app: o menu continua marcado nas páginas de destino
# (Pet shop › Pets abre /servicos/ativos; Banho e tosa abre /servicos). Sem isso, a ficha do pet e o atendimento
# marcavam sempre o primeiro menu.
MENU_ALIAS = {"/petshop/pets": ("/servicos/ativos",), "/petshop/atendimentos": ("/servicos",)}


def active_menu(request: Request, menus: list) -> str | None:
    """Item de menu do app que corresponde à página atual."""
    menus = flat_menus(menus)
    path, query = request.url.path, request.url.query
    best = None
    for _label, href in menus:
        hpath, _, hq = href.partition("?")
        if hpath == path and hq and hq in query:
            return href
        if (hpath == path or path in MENU_ALIAS.get(hpath, ())) and best is None:
            best = href
    if best:
        return best
    # Página de um registro (/fiscal/…): vale o caminho mais específico; se vários menus dividem o mesmo
    # caminho (só muda a aba), fica o primeiro — a seção principal do app.
    candidatos = []
    for _label, href in menus:
        hpath = href.partition("?")[0].rstrip("/") or "/"
        for alvo in (hpath, *MENU_ALIAS.get(hpath, ())):
            if path == alvo or path.startswith(alvo + "/"):
                candidatos.append((len(alvo), href))
    if not candidatos:
        return menus[0][1] if menus else None
    maior = max(n for n, _h in candidatos)
    for n, href in candidatos:
        if n == maior:
            return href
    return None


from ..addons.mooduo_settings.models import travada_pela_instalacao as _chave_travada  # noqa: E402
from ..seed import dica_de_login as _dica_de_login  # noqa: E402
from .login_google import configurado as _google_login_ativo  # noqa: E402

templates.env.globals.update(url_with=url_with, active_menu=active_menu, ADMIN_MENUS=ADMIN_MENUS, DEV_MENUS=DEV_MENUS,
                             itens_busca=itens_busca,   # busca de apps e menus da home (busca_menus.py)
                             dica_login_demo=_dica_de_login, chave_travada=_chave_travada,
                             google_login_ativo=_google_login_ativo)


def initials(nome: str) -> str:
    parts = [p for p in (nome or "?").split("(")[0].split() if p] or ["?"]
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


templates.env.filters["initials"] = initials


# ---------------------------------------------------------------------------
# Busca (search view): filtros, agrupamento, paginação
# ---------------------------------------------------------------------------
PAGE_SIZE = 80

# Filtros do mesmo grupo se somam com OU; grupos diferentes, com E (como no Odoo).
CADASTRO_FILTERS = {
    "minha": ("empresa", "Desta empresa", lambda ctx: Filter.eq("company_id", ctx["company_id"])),
    "compartilhados": ("empresa", "Compartilhados", lambda ctx: Filter.is_null("company_id")),
    "pendentes": ("nuvem", "Aguardando envio", lambda ctx: Filter.ne("sync_status", "synced")),
    "na_nuvem": ("nuvem", "Na nuvem", lambda ctx: Filter.eq("sync_status", "synced")),
}
CADASTRO_GROUPS = {"empresa": "Empresa", "nuvem": "Situação na nuvem"}


def build_filter(ctx: dict, selected: list[str], spec: dict):
    groups: dict[str, list] = {}
    for key in selected:
        if key in spec:
            g, _label, fn = spec[key]
            groups.setdefault(g, []).append(fn(ctx))
    nodes = [Filter.or_(*items) if len(items) > 1 else items[0] for items in groups.values()]
    return Filter.and_(*nodes) if nodes else Filter.TRUE


def company_label(rec, names: dict) -> str:
    if rec.shared:
        return "Todas as empresas"
    return names.get(rec.company_id, "Compartilhado com você")


def cadastro_group_key(rec, group: str, names: dict) -> str:
    if group == "empresa":
        return company_label(rec, names)
    return "Na nuvem" if rec.sync_status == "synced" else "Aguardando envio"


def run_search(ctx, env, model: str, text_filter, request: Request, q: str, f: list[str], g: str,
               offset: int) -> dict:
    dom = build_filter(ctx, f, CADASTRO_FILTERS)
    if text_filter is not None:
        dom = Filter.and_(dom, text_filter)
    Model_ = env[model]
    total = Model_.search_count(dom)
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    groups = None
    if g in CADASTRO_GROUPS:
        recs = Model_.search(dom, limit=1000)
        groups = {}
        for r in recs:
            groups.setdefault(cadastro_group_key(r, g, names), []).append(r)
        groups = sorted(groups.items())
        offset = 0
    else:
        offset = max(0, min(offset, max(total - 1, 0)))
        recs = Model_.search(dom, limit=PAGE_SIZE, offset=offset)
    facets = [{"label": CADASTRO_FILTERS[k][1], "kind": "filter", "remove": url_with(request, f=[x for x in f if x != k])}
              for k in f if k in CADASTRO_FILTERS]
    if g in CADASTRO_GROUPS:
        facets.append({"label": CADASTRO_GROUPS[g], "kind": "group", "remove": url_with(request, g=None)})
    if q:
        facets.insert(0, {"label": q, "kind": "text", "remove": url_with(request, q=None)})
    return {"records": recs, "groups": groups, "total": total, "offset": offset, "limit": PAGE_SIZE,
            "names": names, "facets": facets, "q": q, "f": f, "g": g,
            "filter_options": [(k, v[0], v[1]) for k, v in CADASTRO_FILTERS.items()],
            "group_options": list(CADASTRO_GROUPS.items())}


def eh_celular(request: Request) -> bool:
    """O navegador avisa pelo cookie ``o_cel`` (largura até 700 px) — o servidor não enxerga a tela."""
    return request.cookies.get("o_cel") == "1"


def pick_view(request: Request, view: str | None, key: str, default: str = "list", kanban_ok: bool = True) -> str:
    """Lembra a última visão escolhida (lista/kanban) por app, na sessão.

    No celular nunca há lista: é sempre kanban (quando a tela tem um) e a escolha guardada do computador não muda."""
    if not kanban_ok:
        return "list"                                  # sem kanban, a lista vira cartões pelo CSS
    if eh_celular(request):
        return "kanban"
    views = request.session.setdefault("views", {})
    if view in ("list", "kanban"):
        views[key] = view
        request.session["views"] = views
        return view
    return views.get(key, default)


# ---------------------------------------------------------------------------
# Histórico do registro (chatter): eventos da outbox com o que mudou
# ---------------------------------------------------------------------------
TRACKED = {
    "core.produto": [("nome", "Nome"), ("sku", "Código"), ("preco_base", "Preço de varejo"), ("uom", "Unidade"),
                     ("ncm_id", "NCM"), ("gtin", "Código de barras"), ("preco_atacado", "Preço de atacado"),
                     ("preco_promocao", "Preço promocional"), ("em_promocao", "Em promoção"),
                     ("grupo_tributacao_id", "Grupo de tributação"), ("inativo", "Inativo"), ("company_id", "Empresa")],
    "core.parceiro": [("nome", "Nome"), ("cpf_cnpj", "CPF/CNPJ"), ("telefone", "Telefone"),
                      ("email", "E-mail"), ("company_id", "Empresa")],
    "fin.movimento": [("estado", "Situação"), ("estornado", "Estornado"), ("narracao", "Notas")],
}


def tracked_fields(model: str) -> list[tuple[str, str]]:
    from ..orm import registry

    base = list(TRACKED.get(model, []))
    cls = registry.get(model)
    if model not in TRACKED and "x_name" in cls._fields:
        base.append(("x_name", "Nome"))
    base += [(n, f.string) for n, f in cls._fields.items() if f.custom and f.column]
    return base


def _model_field(model: str, fld: str):
    from ..orm import registry

    return registry.get(model)._fields.get(fld) if model in registry else None


def _log_value(env, model: str, fld: str, v):
    """Valor do histórico em português: R$, Sim/Não, rótulo da opção, nome do registro."""
    from ..orm import fields as F, registry

    f = registry.get(model)._fields.get(fld)
    if v in (None, "") or f is None:
        return v
    try:
        if isinstance(f, F.Boolean):
            return "Sim" if v else "Não"
        if isinstance(f, F.Monetary) or (isinstance(f, F.Numeric) and fld.startswith("preco")):
            return brl(v)
        if isinstance(f, F.Numeric):
            txt = format(Decimal(str(v)), "f")
            return (txt.rstrip("0").rstrip(".") if "." in txt else txt).replace(".", ",")
        if isinstance(f, F.Selection):
            return dict(f.selection).get(v, v)
        if isinstance(f, F.Many2one):
            rec = env[f.comodel].browse([v])
            return rec.display_name if rec else "(sem acesso)"
    except Exception:  # noqa: BLE001
        return v
    return v


def record_log(env, model: str, rid: uuid.UUID, names: dict) -> list[dict]:
    events = env["sync.outbox"].search(Filter.eq("aggregate_id", rid), order="seq", limit=200)
    out, prev = [], None
    for e in events:
        pl = e.payload or {}
        changes = []
        if prev is not None:
            for fld, label in tracked_fields(model):
                old, new = prev.get(fld), pl.get(fld)
                if isinstance(old, dict) or isinstance(new, dict):  # valor por empresa
                    key = str(env.company_id)
                    old, new = (old or {}).get(key) if isinstance(old, dict) else old, \
                        (new or {}).get(key) if isinstance(new, dict) else new
                if str(old or "") != str(new or ""):
                    if fld == "company_id":
                        old = "Todas as empresas" if not old else names.get(uuid.UUID(old), "Outra empresa")
                        new = "Todas as empresas" if not new else names.get(uuid.UUID(new), "Outra empresa")
                    else:
                        old, new = _log_value(env, model, fld, old), _log_value(env, model, fld, new)
                    changes.append({"label": label, "old": old or "—", "new": new or "—"})
            for fld, val in pl.items():  # grades: quantas linhas e se mudaram
                if isinstance(val, list) and val != prev.get(fld) and isinstance(prev.get(fld, []), list):
                    f = _model_field(model, fld)
                    if f is not None and f.ttype == "one2many":
                        n0, n1 = len(prev.get(fld) or []), len(val)
                        changes.append({"label": f.string, "old": plural(n0, "linha", "linhas") if n0 else "—",
                                        "new": plural(n1, "linha", "linhas") + ("" if n0 != n1 else " (alteradas)")})
        suffix = e.event_type.rsplit(".", 1)[-1]
        out.append({"title": EVENT_LABELS.get(e.event_type) or ACTION_LABELS.get(suffix, e.event_type), "when": e.created_at,
                    "status": e.status, "version": e.aggregate_version, "changes": changes,
                    "action": e.event_type.rsplit(".", 1)[-1]})
        prev = pl
    if "settings.justificativa" in env:
        for j in env["settings.justificativa"].search(Filter.and_(
                Filter.eq("modelo", model), Filter.eq("registro_id", rid)), order="criado_em", limit=50):
            rotulo = "Cancelamento" if j.acao == "cancelar" else "Estorno"
            out.append({"title": f"Justificativa do {rotulo.lower()}", "when": j.criado_em, "status": "local",
                        "version": "", "changes": [{"label": "Justificativa", "old": "—", "new": j.texto}],
                        "action": j.acao})
    out.sort(key=lambda e: e["when"] or "", reverse=True)
    return out


def neighbours(env, model: str, rid: uuid.UUID) -> dict:
    ids = env[model].search(limit=1000).ids
    if rid not in ids:
        return {"index": 0, "total": len(ids), "prev": None, "next": None}
    i = ids.index(rid)
    return {"index": i + 1, "total": len(ids), "prev": ids[i - 1] if i > 0 else ids[-1],
            "next": ids[i + 1] if i + 1 < len(ids) else ids[0]}


# ---------------------------------------------------------------------------
# Início (grade de apps)
# ---------------------------------------------------------------------------
@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)  # HEAD: sonda de disponibilidade (monitor, borda)
def home(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        n_prod = env["core.produto"].search_count()
        n_cli = env["core.parceiro"].search_count()
        n_shared = env["core.produto"].search_count(Filter.is_null("company_id"))
        mods = [r[0] for r in env.conn.execute(
            "SELECT name FROM mooduo_module_state WHERE state='installed' ORDER BY installed_at")]
    return render(request, "home.html", ctx, n_prod=n_prod, n_cli=n_cli, n_shared=n_shared, mods=mods)


@app.get("/busca/menus", response_class=HTMLResponse)
def busca_menus_paleta(request: Request):
    """Caixa de busca de apps e menus para as telas que não a trazem embutida (a home traz). O script global
    (home_busca.js) busca este trecho na primeira letra digitada. Não passa por ``render()`` (que mexe na sessão:
    aviso, módulo de origem); a lista sai do mesmo ``apps_visiveis`` + ``itens_busca`` da barra e da home."""
    ctx = load_context(request)
    apps = apps_visiveis(ctx)
    r = templates.TemplateResponse(request, "_busca_menus.html",
                                   {"request": request, "ctx": ctx, "apps": apps})
    r.headers["Cache-Control"] = "no-store"
    return r


# ---------------------------------------------------------------------------
# Produtos (app Catálogo)
# ---------------------------------------------------------------------------
@app.get("/catalogo")
def catalogo_inicio():
    """O app Catálogo usa o prefixo /catalogo; a tela inicial é a lista de produtos."""
    return RedirectResponse("/produtos", status_code=303)


@app.get("/produtos/lote", response_class=HTMLResponse)
def produto_lote_page(request: Request):
    ctx = load_context(request)
    return render(request, "produto_lote.html", ctx, texto="")


@app.post("/produtos/lote")
def produto_lote(request: Request, texto: str = Form("")):
    ctx = load_context(request)
    try:
        rows = []
        for i, line in enumerate([ln for ln in texto.splitlines() if ln.strip()], start=1):
            parts = [p.strip() for p in line.split(";")]
            if len(parts) < 3:
                raise ValueError(f"Linha {i}: use o formato SKU; Nome; Preço.")
            rows.append({"sku": parts[0].upper(), "nome": parts[1], "preco_base": parse_price(parts[2]),
                         "_ncm": only_digits(parts[3]) if len(parts) > 3 else None, "_linha": i})
        if not rows:
            raise ValueError("Cole pelo menos uma linha no formato SKU; Nome; Preço.")
        with env_of(ctx) as env:
            for r in rows:  # o NCM só pode ser um código já cadastrado na tabela NCM
                code, linha = r.pop("_ncm"), r.pop("_linha")
                if code:
                    ncm = env["fiscal.ncm"].search(Filter.eq("codigo", code), limit=1)
                    if not ncm:
                        raise ValueError(f"Linha {linha}: o NCM {code} não está cadastrado. "
                                         "Cadastre em Catálogo › Tabelas › NCM.")
                    r["ncm_id"] = ncm.id
            env["core.produto"].create_batch(rows)
    except Exception as exc:  # noqa: BLE001
        return render(request, "produto_lote.html", ctx, texto=texto,
                      error=friendly_error(exc) + " Nada foi salvo.")
    toast(request, "success", f"{plural(len(rows), 'produto salvo', 'produtos salvos')} de uma vez.")
    return RedirectResponse("/produtos", status_code=303)



# ---------------------------------------------------------------------------
# Sincronização (outbox)
# ---------------------------------------------------------------------------
SYNC_GROUPS = {"empresa": "Empresa", "situacao": "Situação", "tipo": "Tipo de registro"}


@app.get("/sincronizacao", response_class=HTMLResponse)
def sincronizacao(request: Request, ver: str = "pendentes", g: str = "", q: str = ""):
    ctx = load_context(request)
    q = q.strip()
    with env_of(ctx) as env:
        dom = Filter.in_("status", ["pending", "sending"]) if ver == "pendentes" else Filter.TRUE
        events = list(env["sync.outbox"].search(dom, limit=200))
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    if q:
        ql = q.lower()
        events = [e for e in events if ql in str((e.payload or {}).get("nome", "")).lower()
                  or ql in str((e.payload or {}).get("sku", "")).lower()
                  or ql in EVENT_LABELS.get(e.event_type, e.event_type).lower()]
    from .busca import Busca

    bc = Busca(request, events, textos=lambda e: "", livre=True, reservados=list(SYNC_GROUPS),
               extrator=lambda e: {"empresa": names.get(e.company_id, str(e.company_id)),
                                   "situacao": STATUS_LABELS.get(e.status, e.status),
                                   "tipo": EVENT_LABELS.get(e.event_type, e.event_type),
                                   "produto": (e.payload or {}).get("nome"), "sku": (e.payload or {}).get("sku"),
                                   "tentativas": e.attempts})
    events = bc.rows
    groups = bc.groups if (g and g not in SYNC_GROUPS) else None
    if g in SYNC_GROUPS:
        groups = {}
        for e in events:
            if g == "empresa":
                k = names.get(e.company_id, str(e.company_id))
            elif g == "situacao":
                k = STATUS_LABELS.get(e.status, e.status)
            else:
                k = "Produtos" if e.aggregate_type == "core.produto" else "Clientes"
            groups.setdefault(k, []).append(e)
        groups = sorted(groups.items())
    facets = []
    if q:
        facets.append({"label": q, "kind": "text", "remove": url_with(request, q=None)})
    if ver == "pendentes":
        facets.append({"label": "Aguardando envio", "kind": "filter", "remove": url_with(request, ver="todos")})
    if g in SYNC_GROUPS:
        facets.append({"label": SYNC_GROUPS[g], "kind": "group", "remove": url_with(request, g=None)})
    facets.extend(bc.facets)
    return render(request, "sincronizacao.html", ctx, busca=bc, events=events, groups=groups, ver=ver, names=names,
                  relay=relay_state, cloud_url=relay_config()["cloud_url"], facets=facets, q=q, g=g,
                  group_options=list(SYNC_GROUPS.items()), total=len(events))


@app.post("/sincronizacao/enviar")
def sincronizar_agora(request: Request):
    load_context(request)
    res = run_relay()
    if res.get("erro"):
        toast(request, "info", "Operando local: sem conexão com a nuvem agora. Seus dados estão salvos aqui e "
                                "serão enviados sozinhos quando a conexão voltar.")
    elif res["enviados"] == 0:
        toast(request, "success", "Nada para enviar: tudo já está na nuvem.")
    else:
        ok = res["acked"] + res["duplicate"]
        msg = f"{plural(ok, 'registro enviado', 'registros enviados')} para a nuvem."
        if res["rejected"]:
            toast(request, "error", msg + f" {res['rejected']} recusado(s): veja os detalhes abaixo.")
        else:
            toast(request, "success", msg)
    return RedirectResponse("/sincronizacao", status_code=303)


# ---------------------------------------------------------------------------
# Módulos (app Apps)
# ---------------------------------------------------------------------------
@app.get("/modulos", response_class=HTMLResponse)
def modulos(request: Request, view: str | None = None, f: str = "", q: str = ""):
    ctx = load_context(request)
    with db.init_pool().connection() as conn:
        try:
            from ..addons.mooduo_studio.models import data_manifests, data_modules

            extra = data_manifests(conn)
            meta = {m["name"]: m for m in data_modules(conn)}
        except Exception:  # noqa: BLE001
            extra, meta = {}, {}
        mods = module_overview(conn, settings.addons_path, extra)
        for m in mods:
            if m["name"] in meta:
                m.update(data=True, icon=meta[m["name"]]["icon"], color=meta[m["name"]]["color"])
    q = q.strip()
    if f == "ativos":
        mods_v = [m for m in mods if m["state"] == "installed"]
    elif f == "em_breve":
        mods_v = [m for m in mods if m["state"] != "installed"]
    else:
        mods_v = mods
    if q:
        mods_v = [m for m in mods_v if q.lower() in (m["display_name"] + " " + m["name"] + " " + (m["summary"] or "")).lower()]
    from .busca import Busca

    bc = Busca(request, mods_v, textos=lambda m: "", livre=True, reservados=["_"],
               extrator=lambda m: {"nome": m.get("display_name"), "modulo": m.get("name"), "resumo": m.get("summary"),
                                   "estado": m.get("state")})
    bc.grupo_campos = []                                       # kanban de módulos não agrupa
    mods_v = bc.rows
    facets = list(bc.facets)
    if q:
        facets.append({"label": q, "kind": "text", "remove": url_with(request, q=None)})
    if f in ("ativos", "em_breve"):
        facets.append({"label": "Ativos" if f == "ativos" else "Em breve", "kind": "filter",
                       "remove": url_with(request, f=None)})
    return render(request, "modulos.html", ctx, busca=bc, mods=mods_v, all_mods=mods, view=pick_view(request, view, "modulos", "kanban"),
                  facets=facets, f=f, q=q, module_app=MODULE_APP)


# ---------------------------------------------------------------------------
# Configurações (app Configurações — padrão res.config.settings)
# ---------------------------------------------------------------------------
SEGMENTOS = {"varejo": "Varejo", "restaurante": "Restaurante", "servicos": "Serviços"}


def _settings_page(request: Request, ctx: dict, submitted: dict | None = None, errors: dict | None = None,
                   secao: str | None = None):
    from ..addons.mooduo_settings.models import get_values_info, load_registry

    with db.init_pool().connection() as conn:
        installed = installed_modules(conn)
    sections = load_registry(settings.addons_path, installed)
    # WhatsApp mora dentro do próprio módulo (/whatsapp/configuracoes), não na tela geral.
    sections = [s for s in sections if (s.key == secao if secao else s.key != 'whatsapp')]
    keys = [d.key for s in sections if s.installed for g in s.groups for d in g.settings]
    with env_of(ctx) as env:
        info = get_values_info(env, keys)
        values = {k: v["value"] for k, v in info.items()}
        herdados = {k: v["from"] for k, v in info.items() if v["source"] == "herdado"}
        comp = env.conn.execute(
            "SELECT razao_social, coalesce(nome_fantasia, razao_social), cnpj, segmento, uf FROM core_company WHERE id=%s",
            (ctx["company_id"],)).fetchone()
        users = env.conn.execute(
            """SELECT u.nome, u.login, u.is_admin, u.is_developer,
                      array_agg(coalesce(c.nome_fantasia, c.razao_social) ORDER BY c.razao_social)
                 FROM core_user u JOIN core_user_company uc ON uc.user_id = u.id JOIN core_company c ON c.id = uc.company_id
                WHERE u.ativo AND u.id IN (SELECT user_id FROM core_user_company WHERE company_id = ANY(%s))
                GROUP BY u.id ORDER BY u.is_admin DESC, u.nome""",
            (list(ctx["all_company_ids"]),)).fetchall()
    for s in sections:
        for g in s.groups:
            for d in g.settings:
                if not s.installed:
                    values[d.key] = d.default_value()
                if submitted and d.key in submitted:
                    values[d.key] = submitted[d.key]
    from ..addons.mooduo_core.models import format_cnpj

    company = {"razao_social": comp[0], "nome": comp[1], "cnpj": format_cnpj(comp[2]),
               "segmento": SEGMENTOS.get(comp[3], comp[3]), "uf": comp[4]}
    conta_opcoes = {}
    tipos = {t for s in sections if s.installed for g in s.groups for d in g.settings if d.type == "conta" for t in d.tipos}
    if tipos:
        with env_of(ctx) as env:
            contas = [c for c in env["fin.conta"].search(Filter.in_("tipo", sorted(tipos)), order="codigo", limit=3000)
                      if not c.obsoleta]
        conta_opcoes = {d.key: [(str(c.id), f"{c.codigo} {c.nome}") for c in contas if c.tipo in d.tipos]
                        for s in sections if s.installed for g in s.groups for d in g.settings if d.type == "conta"}
    return render(request, "configuracoes.html", ctx, sections=sections, values=values, company=company, conta_opcoes=conta_opcoes,
                  users=[{"nome": u[0], "login": u[1], "is_admin": u[2], "is_developer": u[3], "empresas": u[4]}
                         for u in users],
                  herdados=herdados, can_edit=ctx["user"]["is_admin"], errors=errors or {},
                  settings_action="/whatsapp/configuracoes" if secao == "whatsapp" else "/configuracoes",
                  settings_title="WhatsApp" if secao == "whatsapp" else "Configurações")


@app.get("/configuracoes", response_class=HTMLResponse)
def configuracoes(request: Request):
    ctx = load_context(request)
    return _settings_page(request, ctx)


@app.get("/whatsapp/configuracoes", response_class=HTMLResponse)
def whatsapp_configuracoes(request: Request):
    """Configurações do WhatsApp dentro do próprio módulo (mesmos campos e valores da tela geral)."""
    ctx = load_context(request)
    return _settings_page(request, ctx, secao="whatsapp")


@app.post("/configuracoes")
@app.post("/whatsapp/configuracoes")
async def configuracoes_salvar(request: Request):
    from ..addons.mooduo_settings.models import load_registry, set_values

    ctx = load_context(request)
    destino = "/whatsapp/configuracoes" if request.url.path.startswith("/whatsapp") else "/configuracoes"
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores podem alterar as configurações. Peça a um deles.")
        return RedirectResponse(destino, status_code=303)
    form = await request.form()
    with db.init_pool().connection() as conn:
        installed = installed_modules(conn)
    defs = {d.key: d for s in load_registry(settings.addons_path, installed) if s.installed
            for g in s.groups for d in g.settings}
    parsed, errors, raw = {}, {}, {}
    for key in form.getlist("__keys"):
        d = defs.get(key)
        if d is None:
            continue
        val = form.get(key)
        raw[key] = d.parse(val) if d.type == "bool" else val
        try:
            parsed[key] = d.parse(val)
        except ValueError as exc:
            errors[key] = str(exc)
    if errors:
        return _settings_page(request, ctx, submitted=raw, errors=errors,
                              secao="whatsapp" if destino.startswith("/whatsapp") else None)
    try:
        with env_of(ctx) as env:
            changed = set_values(env, parsed)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(destino, status_code=303)
    if changed:
        toast(request, "success", f"Configurações salvas ({plural(len(changed), 'alteração', 'alterações')}).")
    else:
        toast(request, "success", "Nada mudou: as configurações já estavam assim.")
    return RedirectResponse(destino, status_code=303)


@app.post("/configuracoes/desenvolvedor")
async def desenvolvedor_salvar(request: Request):
    """O próprio desenvolvedor liga ou desliga a baratinha. Fica salvo no usuário."""
    ctx = load_context(request)
    if not ctx["user"].get("is_developer"):
        toast(request, "error", "Só desenvolvedores ligam o modo desenvolvedor. Peça a um administrador.")
        return RedirectResponse("/configuracoes", status_code=303)
    form = await request.form()
    ligado = "1" in form.getlist("developer_mode")
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("UPDATE core_user SET developer_mode=%s WHERE id=%s AND is_developer",
                         (ligado, ctx["user"]["id"]))
    if ligado:
        request.session["debug"] = "1"
        toast(request, "success", "Modo desenvolvedor ligado. A baratinha aparece em todas as telas.")
    else:
        request.session.pop("debug", None)
        toast(request, "success", "Modo desenvolvedor desligado.")
    return RedirectResponse("/configuracoes", status_code=303)


@app.get("/configuracoes/layout", response_class=HTMLResponse)
def layout_documento(request: Request):
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores podem alterar o layout dos documentos. Peça a um deles.")
        return RedirectResponse("/configuracoes", status_code=303)
    from ..addons.mooduo_settings.relatorio import PREVIA_CORPO, artigo, layout_efetivo, layouts

    with env_of(ctx) as env:
        lay = layout_efetivo(env)
    return render(request, "layout_documento.html", ctx, lay=lay, layouts=layouts(), previa=artigo(lay, PREVIA_CORPO))


@app.post("/configuracoes/layout")
async def layout_documento_salvar(request: Request):
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores podem alterar o layout dos documentos. Peça a um deles.")
        return RedirectResponse("/configuracoes", status_code=303)
    form = await request.form()
    vals = {
        "report_layout": form.get("report_layout") or None,
        "report_cor_primaria": form.get("report_cor_primaria"),
        "report_cor_secundaria": form.get("report_cor_secundaria"),
        "report_slogan": form.get("report_slogan") or "",
        "report_rodape": form.get("report_rodape") or "",
    }
    try:
        with env_of(ctx) as env:
            env["core.company"].browse([ctx["company_id"]]).write(vals)
    except Exception as exc:  # noqa: BLE001
        from ..addons.mooduo_settings.relatorio import PREVIA_CORPO, artigo, layout_efetivo, layouts

        with env_of(ctx) as env:
            lay = layout_efetivo(env)
        for k, attr in (("report_layout", "layout"), ("report_cor_primaria", "cor_primaria"),
                        ("report_cor_secundaria", "cor_secundaria"), ("report_slogan", "slogan"),
                        ("report_rodape", "rodape")):
            if vals.get(k) not in (None, ""):
                lay[attr] = vals[k]
        if vals.get("report_layout"):
            lay["layout"] = vals["report_layout"]
        return render(request, "layout_documento.html", ctx, lay=lay, layouts=layouts(),
                      previa=artigo(lay, PREVIA_CORPO), erro=friendly_error(exc))
    toast(request, "success", "Layout dos documentos salvo.")
    return RedirectResponse("/configuracoes/layout", status_code=303)


# ---------------------------------------------------------------------------
# Saúde e API JSON
# ---------------------------------------------------------------------------
@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    t0 = time.perf_counter()
    try:
        with db.init_pool().connection() as conn:
            pg = conn.execute("SHOW server_version").fetchone()[0]
            mods = conn.execute("SELECT count(*) FROM mooduo_module_state WHERE state='installed'").fetchone()[0]
            node = conn.execute("SELECT nome, tag FROM core_node LIMIT 1").fetchone()
        return {"status": "ok", "version": __version__, "postgres": pg, "modules_installed": mods,
                "node": {"nome": node[0], "tag": node[1]} if node else None,
                "relay": {"last_error": relay_state["last_error"]},
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
    except psycopg.Error as exc:
        return JSONResponse({"status": "error", "detail": str(exc)}, status_code=503)


def _jsonable(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        d = {}
        for k, v in r.items():
            if isinstance(v, (bytes, memoryview)):
                v = bytes(v).hex()
            elif isinstance(v, (uuid.UUID, Decimal)):
                v = str(v)
            elif hasattr(v, "isoformat"):
                v = v.isoformat()
            d[k] = v
        out.append(d)
    return out


@app.get("/api/sync-status")
def api_sync_status(request: Request):
    return sync_status(load_context(request))


@app.get("/api/outbox")
def api_outbox(request: Request, status: str = "pending", limit: int = 100):
    ctx = load_context(request)
    with env_of(ctx) as env:
        from ..orm.operacoes import modo_lab

        if modo_lab(env.conn):
            # Eventos brutos podem conter custos de modelos não revisados.
            # Esta é a rota de diagnóstico para usuário, não o transporte sync.
            raise AccessError("A consulta de eventos brutos está indisponível no laboratório de permissões.")
        dom = Filter.TRUE if status == "all" else Filter.eq("status", status)
        return {"events": _jsonable(env["sync.outbox"].search(dom, limit=min(limit, 500)).read())}


@app.get("/api/produtos")
def api_produtos(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        return {"produtos": _jsonable(env["core.produto"].search().read())}


@app.post("/api/produtos")
async def api_produtos_criar(request: Request):
    """Criação em lote: corpo = lista de produtos. Tudo ou nada."""
    ctx = load_context(request)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(422, "envie uma lista de produtos em JSON válido") from None
    if not isinstance(body, list):
        raise HTTPException(422, "envie uma lista de produtos")
    try:
        with env_of(ctx) as env:
            rs = env["core.produto"].create_batch(body)
            return JSONResponse({"criados": _jsonable(rs.read())}, status_code=201)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, friendly_error(exc)) from exc


@app.get("/api/modulos")
def api_modulos(request: Request):
    """Módulos e estado (tela Apps). Só com login: a lista mostra versões e o que está instalado."""
    load_context(request)
    with db.init_pool().connection() as conn:
        return {"modulos": module_overview(conn, settings.addons_path)}


# ---------------------------------------------------------------------------
# Telas genéricas (Produtos, Clientes, modelos do Studio) e o Studio
# ---------------------------------------------------------------------------
from .records import router as _records_router  # noqa: E402
from .studio_web import router as _studio_router  # noqa: E402
from .pdv_api import router as _pdv_router  # noqa: E402
from .tecnico_web import router as _tecnico_router  # noqa: E402
from .clientes_web import router as _clientes_router  # noqa: E402
from .br_api import router as _br_router  # noqa: E402
from .dfe_web import router as _dfe_router  # noqa: E402
from .relatorios_listas import router as _relatorios_listas_router  # noqa: E402
from .fiscal_web import router as _fiscal_router  # noqa: E402
from .escrituracao_web import router as _escrituracao_router  # noqa: E402
from .nfse_portal_web import router as _nfse_portal_router  # noqa: E402
from .pdv_nfce_web import router as _pdv_nfce_router  # noqa: E402
from .fiscal_nfse_web import router as _fiscal_nfse_router  # noqa: E402
from .entrada_web import router as _entrada_router  # noqa: E402
from .fatura_web import router as _fatura_router  # noqa: E402
from .devolucao_web import router as _devolucao_router  # noqa: E402
from .financeiro_web import router as _financeiro_router  # noqa: E402
from .contas_web import router as _contas_router  # noqa: E402
from .extrato_web import router as _extrato_router  # noqa: E402
from .grupos_web import router as _grupos_router  # noqa: E402
from .automacao_web import router as _automacao_router  # noqa: E402
from .logs_web import router as _logs_router  # noqa: E402
from .modulos_empresa_web import router as _modulos_empresa_router  # noqa: E402
from .devmenu_web import router as _devmenu_router  # noqa: E402
from .busca_web import router as _busca_router  # noqa: E402
from .email_web import router as _email_router  # noqa: E402
from .doisfatores import router as _2fa_router  # noqa: E402
from .login_google import router as _google_router  # noqa: E402
from .balancas_web import router as _balancas_router  # noqa: E402
from .mcp_web import router as _mcp_router  # noqa: E402

app.include_router(_clientes_router)
app.include_router(_2fa_router)
app.include_router(_google_router)
app.include_router(_grupos_router)
app.include_router(_records_router)
from .painel_modulos import router as _paineis_router  # noqa: E402

app.include_router(_paineis_router)
app.include_router(_studio_router)
app.include_router(_automacao_router)
app.include_router(_tecnico_router)
app.include_router(_br_router)
app.include_router(_dfe_router)
app.include_router(_relatorios_listas_router)
app.include_router(_escrituracao_router)
app.include_router(_nfse_portal_router)
app.include_router(_pdv_nfce_router)
app.include_router(_fiscal_nfse_router)
app.include_router(_fiscal_router)
app.include_router(_entrada_router)
app.include_router(_fatura_router)
app.include_router(_devolucao_router)
app.include_router(_financeiro_router)
app.include_router(_contas_router)
app.include_router(_extrato_router)
app.include_router(_logs_router)
app.include_router(_modulos_empresa_router)
app.include_router(_devmenu_router)
app.include_router(_busca_router)
app.include_router(_email_router)
app.include_router(_pdv_router)
app.include_router(_balancas_router)
app.include_router(_mcp_router)


# ---------------------------------------------------------------------------
# Módulos sob demanda (como o Odoo): só existem para quem clicou em Instalar em Apps. Sem instalar, o código nem é carregado.
# ---------------------------------------------------------------------------
ROTAS_SOB_DEMANDA = {
    "mooduo_infinitepay": ["infinitepay_web"],
    "mooduo_service": ["servico_web", "aprovacao_web", "agenda_web", "execucao_web", "api_servicos", "mensagens_web", "acesso_web", "salao_balcao_web", "salao_horario_web", "salao_ficha_web"],
    "mooduo_pos_restaurant": ["restaurante_web"],
    "mooduo_pos_retail": ["pdv_web", "pdv_caixas_web", "caixa_controle_web"],
    "mooduo_frete": ["frete_web", "frete_logistica_web"],
    "mooduo_estoque": ["estoque_web"],
    "mooduo_salao": ["salao_web"],                          # painel inicial do salão (/salao)
    "mooduo_barbearia": ["barbearia_web"],                  # painel inicial da barbearia (/barbearia)
    "mooduo_oficina": ["oficina_web"],                      # painel inicial da oficina (/oficina); veículos nas telas genéricas
    "mooduo_refrigeracao": ["refrigeracao_web"],            # painel inicial da refrigeração (/refrigeracao)
    "mooduo_petshop": ["petshop_web"],                       # telas de pacotes: as genéricas (records); o guarda vale pelo prefixo /petshop
    "mooduo_website": ["site_web"],
    "mooduo_ecommerce": ["ecommerce_web", "ecommerce_pagamentos_web", "ecommerce_mercadopago_web", "ecommerce_config_web", "ecommerce_avaliacoes_web"],
    "mooduo_loja_roupas": ["loja_web"],                     # guarda de instalação; a da empresa é o ramo (guarda_modulos)
    "mooduo_entregas": ["entregas_web"],                    # painel (/entregas) e registro por item
    "mooduo_locacao": ["locacao_web", "locacao_assinatura_web"],                      # contratos, retirada e devolução, disponibilidade (/locacao)
    "mooduo_mensagens": ["chat_web"],                       # app Chat (canais); desligado na empresa: guarda_modulos dá 404
    "mooduo_ponto": ["ponto_web", "ponto_cadastros_web"],   # tela de ponto (/ponto) e cadastros de jornada e vínculo
    "mooduo_mcp": ["mcp_web"],
    "mooduo_treinamentos": ["treinamentos_web"],
    "mooduo_3d": ["m3d_web"],                               # Personalizador 3D (/3d), D13
    "mooduo_whatsapp": ["whatsapp_meta_web"],
}
_rotas_carregadas: set[str] = set()
_modulos_ativos: set[str] | None = None            # None: sem banco para consultar, tudo vale (ferramentas, documentação)


def _exigir_modulo(modulo: str):
    def _guarda():
        if _modulos_ativos is not None and modulo not in _modulos_ativos:
            raise HTTPException(404, "Módulo não instalado")
    return _guarda


def atualizar_modulos_ativos(conn=None) -> set[str] | None:
    """Relê quais módulos estão instalados (a guarda das rotas sob demanda usa esta lista)."""
    global _modulos_ativos
    try:
        if conn is None:
            with db.init_pool().connection() as c:
                _modulos_ativos = {r[0] for r in c.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
        else:
            _modulos_ativos = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    except Exception:  # noqa: BLE001 — sem banco ou sem a tabela
        _modulos_ativos = None
    return _modulos_ativos


def carregar_rotas(modulo: str) -> int:
    """Importa e liga as rotas do módulo (uma vez só). Devolve quantos roteadores entraram agora."""
    import importlib

    novos = 0
    for nome in ROTAS_SOB_DEMANDA.get(modulo, []):
        if nome in _rotas_carregadas:
            continue
        mod = importlib.import_module(f"mooduo.web.{nome}")
        app.include_router(mod.router, dependencies=[Depends(_exigir_modulo(modulo))])
        _rotas_carregadas.add(nome)
        novos += 1
    return novos


def carregar_rotas_instaladas() -> None:
    ativos = atualizar_modulos_ativos()
    for modulo in ROTAS_SOB_DEMANDA:
        if ativos is None or modulo in ativos:
            carregar_rotas(modulo)


carregar_rotas_instaladas()
_ativos_lidos_em = [0.0]


@app.middleware("http")
async def _modulo_fora_do_ar(request: Request, call_next):
    """Módulo sob demanda não instalado não existe: qualquer endereço dos aplicativos dele responde 404.

    A lista é relida a cada poucos segundos, então vale também com mais de um processo no ar (quem instala em um, os outros
    acompanham) e as rotas de um módulo recém-instalado entram sozinhas."""
    if time.monotonic() - _ativos_lidos_em[0] > 5:
        _ativos_lidos_em[0] = time.monotonic()
        if atualizar_modulos_ativos() is not None:
            for modulo in ROTAS_SOB_DEMANDA:
                if modulo in _modulos_ativos:
                    carregar_rotas(modulo)
    if _modulos_ativos is not None:
        caminho = request.url.path
        for a in APPS:
            m = a.get("module")
            if m in ROTAS_SOB_DEMANDA and m not in _modulos_ativos and any(
                    caminho == pre or caminho.startswith(pre + "/") for pre in a.get("prefixes", ())):
                from .errors import error_page

                return HTMLResponse(error_page("-", 404), status_code=404)
    return await call_next(request)


# módulo de ramo → (atividade da empresa, valor de servicos.tipo_padrao)
RAMOS_DOS_MODULOS = {"mooduo_salao": ("servicos.salao", "salao"), "mooduo_barbearia": ("servicos.barbearia", "barbearia"),
                     "mooduo_oficina": ("varejo.oficina", "oficina"),
                     "mooduo_refrigeracao": ("varejo.refrigeracao", "refrigeracao")}

def ligar_na_empresa_ativa(conn, company_id, modulos) -> list[str]:
    """Quem instala em Apps está numa empresa: os opcionais recém-instalados que essa empresa ainda tem desligados
    (fora do ramo ou ``so_a_mao``) ligam nela. Sem isso o redirecionamento para o app recém-instalado dava 404
    (``guarda_modulos``) até alguém ligar o módulo em Configurações › Módulos da empresa.

    Empresa ainda não configurada (vê o que está instalado) passa a ter o estado gravado igual ao que já via, mais os
    novos. Devolve os módulos ligados agora."""
    from ..addons.mooduo_core import segmentos as _seg

    if not company_id:
        return []
    novos = [m for m in modulos if m in _seg.OPCIONAIS]
    if not novos:
        return []
    fora = _seg.desligados(conn, company_id) if _seg.estado(conn, company_id) is not None else {
        m for m in _seg.OPCIONAIS if not _seg.ligado_sem_configuracao(m, installed_modules(conn))}
    ligar = [m for m in novos if m in fora]
    if not ligar:
        return []
    atual = _seg.estado(conn, company_id)
    if atual is None:
        instalados = installed_modules(conn)
        atual = {m: _seg.ligado_sem_configuracao(m, instalados) for m in _seg.OPCIONAIS}
    with conn.transaction():
        _seg.ajustar(conn, company_id, {m for m, ligado in atual.items() if ligado} | set(ligar))
    _seg.limpar_cache()
    return ligar


def configurar_empresas_do_ramo(modulo: str) -> list:
    """Depois de instalar um módulo de ramo: cada empresa ativa daquele ramo ganha ``servicos.tipo_padrao`` (se vazio)
    e os tipos de serviço do ramo. Idempotente. Devolve os ids das empresas atendidas."""
    from ..addons.mooduo_core import segmentos as _seg
    from ..addons.mooduo_service.servico import garantir_tipos
    from ..addons.mooduo_settings.models import get_value, set_values

    atividade, ramo_codigo = RAMOS_DOS_MODULOS[modulo]
    with db.init_pool().connection() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM core_company WHERE atividade = %s AND ativo", (atividade,)).fetchall()]
    for cid in ids:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            if not (get_value(env, "servicos.tipo_padrao") or ""):
                set_values(env, {"servicos.tipo_padrao": ramo_codigo})
            garantir_tipos(env)
    _seg.limpar_cache()
    return ids


@app.post("/modulos/{name}/instalar")
def modulo_instalar(request: Request, name: str):
    """Instalar em Apps: o módulo e o que ele precisa (migrações, estado, rotas, grupos de acesso). Só administrador."""
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores instalam módulos.")
        return RedirectResponse("/modulos", status_code=303)
    from ..modules.installer import instalar_modulo

    try:
        with db.connect(settings) as conn:
            novos = instalar_modulo(conn, settings.addons_path, name)
            atualizar_modulos_ativos(conn)
        for n in novos:
            carregar_rotas(n)
        with db.init_pool().connection() as conn:
            _garantir_grupos_de_acesso(conn)
    except Exception as exc:  # noqa: BLE001
        log.warning("instalação de %s falhou", name, exc_info=True)
        toast(request, "error", str(exc) if isinstance(exc, ValueError) else "Não foi possível instalar o módulo. O erro foi registrado.")
        return RedirectResponse("/modulos", status_code=303)
    try:
        with db.init_pool().connection() as conn:
            ligar_na_empresa_ativa(conn, ctx.get("company_id"), list(novos) or [name])
    except Exception:  # noqa: BLE001 — a instalação já está feita; o módulo pode ser ligado em Módulos da empresa
        log.warning("módulo %s não ligado na empresa ativa", name, exc_info=True)
    with db.init_pool().connection() as conn:
        rotulos = {m["name"]: m["display_name"] for m in module_overview(conn, settings.addons_path)}
    nomes = ", ".join(rotulos.get(n, n) for n in novos) or rotulos.get(name, name)
    if name in RAMOS_DOS_MODULOS:                      # salão/barbearia/oficina: as empresas do ramo recebem o ramo e os tipos
        try:
            configurar_empresas_do_ramo(name)
        except Exception:  # noqa: BLE001 — a instalação já está feita; os tipos saem ao abrir o Serviços
            log.warning("ramo de %s não configurado", name, exc_info=True)
    if name == "mooduo_petshop":                       # ramo vazio vira pet shop: a empresa usa os menus de banho e tosa
        try:
            with env_of(ctx) as env:
                from ..addons.mooduo_settings.models import set_values

                if not company_setting(ctx, "servicos.tipo_padrao"):
                    set_values(env, {"servicos.tipo_padrao": "petshop"})
        except Exception:  # noqa: BLE001 — a instalação já está feita; o ramo pode ser ajustado em Configurações
            log.warning("ramo do pet shop não definido", exc_info=True)
    toast(request, "success", f"Instalado: {nomes}.")
    alvo = next((a for a in APPS if a.get("module") == name and a.get("href")), None)
    return RedirectResponse(alvo["href"] if alvo else "/modulos", status_code=303)


@app.post("/modulos/{name}/desinstalar")
def modulo_desinstalar(request: Request, name: str):
    """Desinstalar: o módulo e os que dependem dele saem do ar; os dados ficam guardados para quando voltar."""
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores desinstalam módulos.")
        return RedirectResponse("/modulos", status_code=303)
    from ..modules.installer import desinstalar_modulo

    try:
        with db.connect(settings) as conn:
            saem = desinstalar_modulo(conn, settings.addons_path, name)
            atualizar_modulos_ativos(conn)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, ValueError) else "Não foi possível desinstalar o módulo.")
        return RedirectResponse("/modulos", status_code=303)
    toast(request, "success", "Desinstalado: " + ", ".join(saem) + ". Os dados continuam guardados.")
    return RedirectResponse("/modulos", status_code=303)


@app.middleware("http")
async def _site_por_host(request: Request, call_next):
    """Domínio do site (loja.sites.mooduo.app ou domínio verificado) abre a página publicada."""
    path = request.scope.get("path") or "/"
    if not path.startswith(("/static", "/design", "/s/")):
        from .site_web import chave_do_host

        chave = chave_do_host(request.url.hostname or "")
        if chave:
            novo = "/s/" + chave + ("" if path == "/" else path)
            request.scope["path"] = novo
            request.scope["raw_path"] = novo.encode()
    return await call_next(request)
