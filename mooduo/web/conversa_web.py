"""Conversa da O.S. (módulo Mensagens): mensagens, notas internas, anexos, seguidores e o histórico de alterações.

Entra pelo roteador de ``servico_web`` (o registro de rotas sob demanda em ``app.py`` fica para o M1b). Sem o módulo
``mooduo_mensagens`` instalado, todo endereço daqui responde 404. Sem acesso ao registro dono do fio: 403 (AccessError)."""

from __future__ import annotations

import datetime as dt
import html
import uuid
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..orm import AccessError

router = APIRouter()

MODELO = "svc.ordem"
_LIMITE_LEITURA = 20 * 1024 * 1024 + 1          # lê no máximo isto de cada arquivo (o limite real vem da configuração)
FILTROS = [("tudo", "Tudo"), ("mensagens", "Mensagens"), ("notas", "Notas internas"), ("alteracoes", "Alterações"),
           ("sistema", "Sistema")]


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _mods():
    from ..addons.mooduo_mensagens import acesso as AC
    from ..addons.mooduo_mensagens import servico as SV

    return AC, SV


def _exigir_instalado(env) -> None:
    try:
        from ..addons.mooduo_mensagens.acesso import instalado
    except ImportError:                                        # pragma: no cover — código do módulo ausente
        raise HTTPException(404, "Módulo não instalado") from None
    if not instalado(env):
        raise HTTPException(404, "Módulo não instalado")


def _erro(friendly_error, exc) -> str:
    from ..addons.mooduo_mensagens.acesso import MensagensErro
    from ..addons.mooduo_service.servico import OsErro

    if isinstance(exc, (MensagensErro, OsErro, AccessError)):
        return str(exc)
    return friendly_error(exc)


def _volta(form, padrao: str) -> str:
    """Só volta para dentro dos Serviços (nada de redirecionar para fora)."""
    v = str(form.get("volta") or "") if form is not None else ""
    return v if v.startswith("/servicos") and "//" not in v and "\\" not in v else padrao


_MAX_ARQUIVOS = 10


async def _arquivos(form) -> list[tuple[str, bytes]]:
    enviados = [f for f in form.getlist("arquivo") if hasattr(f, "read") and getattr(f, "filename", "")]
    if len(enviados) > _MAX_ARQUIVOS:
        from ..addons.mooduo_mensagens.acesso import MensagensErro

        raise MensagensErro(f"Envie no máximo {_MAX_ARQUIVOS} arquivos de uma vez.")
    return [(f.filename, await f.read(_LIMITE_LEITURA)) for f in enviados]


async def _ler_arquivos(request, form, volta: str):
    """(arquivos, None) ou ([], resposta de volta com o aviso)."""
    from ..addons.mooduo_mensagens.acesso import MensagensErro

    try:
        return await _arquivos(form), None
    except MensagensErro as exc:
        _web()[4](request, "error", str(exc))
        return [], RedirectResponse(volta, status_code=303)


def _uuid(txt):
    try:
        return uuid.UUID(str(txt)) if txt else None
    except (TypeError, ValueError):
        return None


def usuarios(env) -> list[dict]:
    """Quem pode ser responsável: usuários ativos com acesso à empresa ativa."""
    return [{"id": r[0], "nome": r[1]} for r in env.conn.execute(
        """SELECT u.id, COALESCE(NULLIF(u.nome, ''), u.login) FROM core_user u
            WHERE u.ativo AND (u.is_admin OR EXISTS (SELECT 1 FROM core_user_company c
                                                     WHERE c.user_id = u.id AND c.company_id = %s))
            ORDER BY 2""", (env.company_id,)).fetchall()]


def _acao(request: Request, volta: str, fn, ok):
    """POST padrão: confere o módulo, roda ``fn(env)`` e volta com aviso de sucesso ou do erro."""
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_instalado(env)
            res = fn(env)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(volta, status_code=303)
    texto = ok(res) if callable(ok) else ok
    if texto:
        toast(request, "success", texto)
    return RedirectResponse(volta, status_code=303)


# ------------------------------------------------------------------ página da conversa
_MUITO_ANTES = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def _alteracoes(env, rid) -> list[dict]:
    """Histórico de alterações da O.S. que já existe (``record_log``, lido da outbox), no mesmo formato das mensagens."""
    from .app import record_log

    nomes = dict(env.conn.execute("SELECT id, nome_fantasia FROM core_company").fetchall())
    out = []
    for e in record_log(env, MODELO, rid, nomes):
        out.append({"id": None, "classe": "alteracao", "tipo": "alteracao", "interno": True, "autor": "", "corpo": e["title"],
                    "quando": e["when"], "anexos": [], "changes": e["changes"], "migrada": False, "direcao": "interna",
                    "canal": None, "status_entrega": None, "destino": None})
    return out


def _tipo_msg(m: dict) -> str:
    if m["tipo"] == "nota":
        return "nota"
    if m["tipo"] in ("sistema", "alteracao"):
        return "sistema"
    if m["tipo"] == "atividade_concluida":
        return "atividade"
    return "mensagem"


@router.get("/servicos/{rid}/conversa", response_class=HTMLResponse)
def conversa(request: Request, rid: uuid.UUID, filtro: str = "tudo"):
    env_of, _fe, load_context, render, _toast = _web()
    AC, SV = _mods()
    ctx = load_context(request)
    filtro = filtro if filtro in dict(FILTROS) else "tudo"
    with env_of(ctx) as env:
        _exigir_instalado(env)
        ordem = AC.registro(env, MODELO, rid, "read")              # 403 sem acesso; técnico só nas dele
        SV.garantir_legado(env, MODELO, rid)                        # histórico antigo (svc.evento/svc.anexo) no fio
        msgs = [] if filtro == "alteracoes" else SV.mensagens(env, MODELO, rid, filtro=filtro)
        for m in msgs:
            m["classe"] = _tipo_msg(m)
        alteracoes = _alteracoes(env, rid)                          # vazio se o cadastro não publica na outbox
        if filtro in ("tudo", "alteracoes"):
            msgs = sorted(msgs + alteracoes, key=lambda m: m["quando"] or _MUITO_ANTES, reverse=True)
        filtros = [f for f in FILTROS if f[0] != "alteracoes" or alteracoes or filtro == "alteracoes"]
        pode_escrever = AC.pode(env, MODELO, rid, "write")
        pode_nota = AC.pode(env, MODELO, rid, AC.perm_nota(env))
        segs = SV.seguidores(env, MODELO, rid)
        info = {"id": ordem.id, "nome": ordem.nome or "", "cliente": getattr(ordem, "cliente_nome", "") or "",
                "destino": SV.destino_do_registro(env, ordem) or ""}
        from ..views import ramo_do_env

        pet = ramo_do_env(env) in ("petshop", "salao", "barbearia")
        from ..addons.mooduo_mensagens import armazenamento as ARM

        dados = dict(
            os=info, msgs=msgs, filtro=filtro, filtros=filtros, seguidores=segs,
            eu_sigo=any(s["usuario_id"] == env.user_id for s in segs),
            usuarios=usuarios(env) if pode_escrever else [],
            pode_escrever=pode_escrever, pode_nota=pode_nota,
            eu=env.user_id, limite_mb=ARM.limite_bytes(env) // (1024 * 1024), pet=pet)
    return render(request, "servicos_conversa.html", ctx, **dados)


@router.post("/servicos/{rid}/conversa/nota")
async def conversa_nota(request: Request, rid: uuid.UUID):
    form = await request.form()
    arquivos, erro = await _ler_arquivos(request, form, f"/servicos/{rid}/conversa")
    if erro:
        return erro
    corpo = str(form.get("corpo") or "")
    _AC, SV = _mods()
    return _acao(request, f"/servicos/{rid}/conversa", lambda env: SV.nota(env, MODELO, rid, corpo, anexos=arquivos),
                 "Nota registrada.")


@router.post("/servicos/{rid}/conversa/mensagem")
async def conversa_mensagem(request: Request, rid: uuid.UUID):
    form = await request.form()
    arquivos, erro = await _ler_arquivos(request, form, f"/servicos/{rid}/conversa")
    if erro:
        return erro
    corpo = str(form.get("corpo") or "")
    _AC, SV = _mods()
    return _acao(request, f"/servicos/{rid}/conversa", lambda env: SV.postar(env, MODELO, rid, corpo, anexos=arquivos),
                 "Mensagem registrada. O envio real (e-mail/WhatsApp) entra no M2 — por enquanto fica no canal simulado.")


@router.post("/servicos/{rid}/conversa/seguir")
async def conversa_seguir(request: Request, rid: uuid.UUID):
    form = await request.form()
    ids = [u for u in (_uuid(x) for x in form.getlist("usuario_id")) if u] or None
    _AC, SV = _mods()
    return _acao(request, f"/servicos/{rid}/conversa", lambda env: SV.seguir(env, MODELO, rid, ids),
                 lambda n: "Seguidor incluído." if ids else "Agora você segue esta OS.")


@router.post("/servicos/{rid}/conversa/deixar")
async def conversa_deixar(request: Request, rid: uuid.UUID):
    form = await request.form()
    uid = _uuid(form.get("usuario_id"))
    _AC, SV = _mods()
    return _acao(request, f"/servicos/{rid}/conversa", lambda env: SV.deixar_de_seguir(env, MODELO, rid, uid),
                 "Seguidor removido.")


@router.get("/servicos/conversa/anexos/{aid}")
def conversa_anexo(request: Request, aid: uuid.UUID, baixar: int = 0):
    env_of, _fe, load_context, _render, _toast = _web()
    _AC, SV = _mods()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_instalado(env)
        achado = SV.anexo_para_baixar(env, aid)                    # None: não existe ou sem acesso ao registro
    if not achado:
        return Response(status_code=404)
    dados, mime, nome = achado
    inline = mime.startswith("image/") or mime == "application/pdf"
    disp = "attachment" if baixar or not inline else "inline"
    seguro = nome.replace("\\", "_").replace("/", "_").replace('"', "")
    return Response(dados, media_type=mime, headers={
        "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox",
        "Content-Disposition": f"{disp}; filename=\"{html.escape(seguro, quote=True)}\"; filename*=UTF-8''{quote(seguro)}"})
