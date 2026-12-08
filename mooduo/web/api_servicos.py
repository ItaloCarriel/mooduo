"""API JSON do técnico (app de campo): OS do dia, checklist, situação, horas, fotos e assinatura.

Autenticação por token (``Authorization: Bearer mdu_…``), que se pede em ``POST /api/v1/servicos/login``. O técnico só
enxerga as OS dele. Toda escrita aceita ``Idempotency-Key``: repetir a mesma chave devolve a mesma resposta, para o app
reenviar sem medo depois de ficar offline.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import db
from ..addons.mooduo_service import acesso as AC
from ..addons.mooduo_service import execucao as EX
from ..addons.mooduo_service import servico as S
from ..orm import Filter
from ..security import verify_password
from . import limite_login as _lim

router = APIRouter(prefix="/api/v1/servicos")


class _Negado(Exception):
    def __init__(self, status: int, mensagem: str):
        self.status, self.mensagem = status, mensagem


def _erro(status: int, mensagem: str) -> JSONResponse:
    return JSONResponse({"ok": False, "erro": mensagem}, status_code=status)


def _iso(v):
    if v is None or not hasattr(v, "isoformat"):
        return v
    import datetime as dt

    return v.isoformat(timespec="seconds") if isinstance(v, dt.datetime) else v.isoformat()


def _autenticar(request: Request) -> dict:
    cab = request.headers.get("authorization", "")
    token = cab[7:].strip() if cab.lower().startswith("bearer ") else ""
    with db.init_pool().connection() as conn:
        dados = AC.resolver_token(conn, token)
    if not dados:
        raise _Negado(401, "Token inválido ou vencido. Entre de novo.")
    return dados


def _env(dados: dict):
    return db.pooled_env(user_id=dados["user_id"], company_id=dados["empresa_id"], company_ids=[dados["empresa_id"]])


def _acessa(env, dados: dict, ordem_id) -> None:
    if dados["papel"] == "tecnico" and not AC.tecnico_pode(env, dados["tecnico_id"], ordem_id):
        raise _Negado(404, "OS não encontrada.")


def _ordem(env, dados: dict, oid: uuid.UUID):
    ordem = env["svc.ordem"].browse([oid])
    if not ordem:
        raise _Negado(404, "OS não encontrada.")
    _acessa(env, dados, oid)
    return ordem


def _resumo(env, o) -> dict:
    sit = env["svc.situacao"].browse([o.situacao_id]) if o.situacao_id else None
    return {"id": str(o.id), "numero": o.nome, "cliente": o.cliente_nome, "ativo": o.equipamento,
            "defeito": o.defeito, "estado": o.estado, "situacao": sit.nome if sit else None,
            "situacao_id": str(sit.id) if sit else None, "previsao": _iso(o.previsao_entrega)}


def _detalhe(env, o, dados: dict) -> dict:
    out = _resumo(env, o)
    ver_preco = dados["papel"] != "tecnico"                       # o técnico não vê valores
    out["itens"] = [
        {"id": str(i.id), "tipo": i.tipo, "descricao": i.descricao or i.codigo, "quantidade": str(i.quantidade),
         **({"preco": str(i.preco_unitario), "subtotal": str(i.subtotal)} if ver_preco else {})}
        for i in env["svc.item"].search(Filter.eq("ordem_id", o.id), order="sequencia, id", limit=300)]
    out["checklist"] = [{"id": str(c.id), "descricao": c.descricao, "grupo": c.grupo, "feito": bool(c.feito)}
                        for c in env["svc.ordem_check"].search(Filter.eq("ordem_id", o.id), order="grupo, descricao", limit=500)]
    out["apontamentos"] = [{"id": str(a.id), "inicio": _iso(a.inicio), "fim": _iso(a.fim), "minutos": a.minutos}
                           for a in env["svc.apontamento"].search(Filter.eq("ordem_id", o.id), limit=200)]
    out["anexos"] = [{"id": str(a.id), "tipo": a.tipo, "legenda": a.legenda, "mime": a.mime, "url": f"/servicos/anexos/{a.id}/arquivo"}
                     for a in env["svc.anexo"].search(Filter.eq("ordem_id", o.id), order="criado_em, id", limit=300)]
    out["proximas_situacoes"] = [{"id": str(d.id), "nome": d.nome} for d in S.destinos(env, o.situacao_id)]
    out["horas"] = str(o.horas) if o.horas is not None else None
    return out


def _idempotente(request: Request, dados: dict, executar):
    """Roda ``executar()`` e guarda a resposta pela Idempotency-Key; a mesma chave repete a resposta guardada."""
    chave = (request.headers.get("idempotency-key") or "").strip()[:120]
    if chave:
        with db.init_pool().connection() as conn:
            guardada = conn.execute("SELECT status, resposta FROM svc_idempotencia WHERE token_id = %s AND chave = %s",
                                    (dados["token_id"], chave)).fetchone()
        if guardada:
            return JSONResponse(guardada[1], status_code=guardada[0], headers={"Idempotent-Replay": "true"})
    try:
        corpo, status = executar(), 200
    except S.OsErro as exc:
        corpo, status = {"ok": False, "erro": str(exc)}, 422
    except _Negado as exc:
        return _erro(exc.status, exc.mensagem)
    if chave and status == 200:
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("""INSERT INTO svc_idempotencia (token_id, chave, status, resposta) VALUES (%s, %s, %s, %s::jsonb)
                                ON CONFLICT DO NOTHING""", (dados["token_id"], chave, status, json.dumps(corpo)))
    return JSONResponse(corpo, status_code=status)


# ------------------------------------------------------------------ sessão
@router.post("/login")
async def login(request: Request):
    try:
        corpo = await request.json()
    except Exception:  # noqa: BLE001
        corpo = {}
    login_, senha = str(corpo.get("login") or "").strip().lower(), str(corpo.get("senha") or "")
    ip = _lim.ip_do_cliente(request)
    espera = _lim.segundos_bloqueado(ip, login_)
    if espera:
        return JSONResponse({"ok": False, "erro": _lim.mensagem(espera)}, status_code=429,
                            headers={"Retry-After": str(espera)})
    with db.init_pool().connection() as conn:
        linha = conn.execute("SELECT id, password_hash, company_id, is_admin FROM core_user WHERE login = %s AND ativo",
                             (login_,)).fetchone()
        if not linha or not verify_password(senha, linha[1]):
            _lim.registrar_falha(ip, login_)
            return _erro(401, "Usuário ou senha incorretos.")
        _lim.registrar_sucesso(login_)
        papel, tecnico_id = AC.papel_do_usuario(conn, linha[0], linha[2], bool(linha[3]))
        token, expira = AC.criar_token(conn, linha[0], linha[2], str(corpo.get("dispositivo") or ""))
    return JSONResponse({"ok": True, "token": token, "expira_em": expira, "papel": papel,
                         "tecnico_id": str(tecnico_id) if tecnico_id else None})


@router.post("/logout")
def logout(request: Request):
    try:
        dados = _autenticar(request)
    except _Negado as exc:
        return _erro(exc.status, exc.mensagem)
    with db.init_pool().connection() as conn:
        AC.revogar_token(conn, dados["token_id"])
    return {"ok": True}


# ------------------------------------------------------------------ leitura
@router.get("/minhas-os")
def minhas_os(request: Request):
    try:
        dados = _autenticar(request)
    except _Negado as exc:
        return _erro(exc.status, exc.mensagem)
    with _env(dados) as env:
        dom = Filter.eq("estado", "aberta")
        if dados["papel"] == "tecnico":
            dom = Filter.and_(dom, AC.ordens_do_tecnico(env, dados["tecnico_id"]))
        lista = [_resumo(env, o) for o in env["svc.ordem"].search(dom, order="previsao_entrega, nome", limit=300)]
        ags = []
        if dados["tecnico_id"]:
            for a in env["svc.agendamento"].search(Filter.and_(Filter.eq("tecnico_id", dados["tecnico_id"]),
                                                              Filter.in_("estado", ["agendado", "chegou"])),
                                                    order="inicio", limit=100):
                ags.append({"id": str(a.id), "titulo": a.titulo, "inicio": _iso(a.inicio), "fim": _iso(a.fim),
                            "estado": a.estado, "os_id": str(a.ordem_id) if a.ordem_id else None})
    return {"ok": True, "os": lista, "agenda": ags}


@router.get("/os/{oid}")
def detalhe(request: Request, oid: uuid.UUID):
    try:
        dados = _autenticar(request)
        with _env(dados) as env:
            return {"ok": True, "os": _detalhe(env, _ordem(env, dados, oid), dados)}
    except _Negado as exc:
        return _erro(exc.status, exc.mensagem)


# ------------------------------------------------------------------ escrita (idempotente)
def _escrever(request: Request, oid: uuid.UUID, fn):
    try:
        dados = _autenticar(request)
    except _Negado as exc:
        return _erro(exc.status, exc.mensagem)

    def executar():
        with _env(dados) as env:
            ordem = _ordem(env, dados, oid)
            fn(env, ordem, dados)
            return {"ok": True, "os": _detalhe(env, env["svc.ordem"].browse([oid]), dados)}

    return _idempotente(request, dados, executar)


@router.post("/os/{oid}/situacao")
async def situacao(request: Request, oid: uuid.UUID):
    corpo = await request.json()
    try:
        sid = uuid.UUID(str(corpo.get("situacao_id")))
    except ValueError:
        return _erro(422, "Informe situacao_id.")
    return _escrever(request, oid, lambda env, o, d: S.mudar_situacao(env, o, sid))


@router.post("/os/{oid}/checklist/{item}")
async def checklist(request: Request, oid: uuid.UUID, item: uuid.UUID):
    corpo = await request.json()
    feito = bool(corpo.get("feito", True))

    def marcar(env, ordem, dados):
        S._exigir_aberta(ordem)
        c = env["svc.ordem_check"].browse([item])
        if not c or c.ordem_id != ordem.id:
            raise S.OsErro("Item do checklist não encontrado nesta OS.")
        c.write({"feito": feito})

    return _escrever(request, oid, marcar)


@router.post("/os/{oid}/apontamentos/iniciar")
def apontar_iniciar(request: Request, oid: uuid.UUID):
    def iniciar(env, ordem, dados):
        EX.iniciar_apontamento(env, ordem, dados["tecnico_id"] if dados["papel"] == "tecnico" else None)

    return _escrever(request, oid, iniciar)


@router.post("/os/{oid}/apontamentos/parar")
def apontar_parar(request: Request, oid: uuid.UUID):
    return _escrever(request, oid, lambda env, o, d: EX.parar_apontamento(env, o))


@router.post("/os/{oid}/anexos")
async def anexo(request: Request, oid: uuid.UUID):
    form = await request.form()
    arq = form.get("arquivo")
    if arq is None or not hasattr(arq, "read"):
        return _erro(422, "Envie o arquivo no campo arquivo.")
    dados_arq = await arq.read()
    tipo, legenda = (form.get("tipo") or "foto"), (form.get("legenda") or "")
    return _escrever(request, oid, lambda env, o, d: EX.adicionar_anexo(
        env, o, dados_arq, nome=getattr(arq, "filename", "") or "", tipo=tipo, legenda=legenda))


@router.post("/os/{oid}/assinatura")
async def assinatura(request: Request, oid: uuid.UUID):
    corpo = await request.json()
    cabeca, _, resto = str(corpo.get("imagem") or "").partition(",")
    try:
        png = base64.b64decode(resto, validate=True) if cabeca.startswith("data:image/png") else b""
    except (binascii.Error, ValueError):
        png = b""
    return _escrever(request, oid, lambda env, o, d: EX.registrar_assinatura(env, o, png, str(corpo.get("nome") or "")))
