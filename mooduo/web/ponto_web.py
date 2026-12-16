"""Tela de ponto (``/ponto``): bater o próprio ponto com foto e GPS, ver os registros e abrir a foto de cada um.

Só existe com o módulo ``mooduo_ponto`` instalado. Quem bate é sempre o usuário logado (o cadastro vem de
``core_user.parceiro_id``); não há como marcar por outro funcionário nesta fase.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response

from ..addons.mooduo_ponto import servico as P
from .app import env_of, fmt_dt, load_context, render

router = APIRouter()


@router.get("/ponto")
def tela_ponto(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        linhas = env.conn.execute(
            """SELECT m.nsr, m.momento, m.origem, m.latitude, m.longitude, m.precisao_m
                 FROM ponto_marcacao m
                 JOIN core_user u ON u.parceiro_id = m.parceiro_id AND u.id = %s
                WHERE m.company_id = %s
                ORDER BY m.nsr DESC LIMIT 50""",
            (ctx["user"]["id"], ctx["company_id"]),
        ).fetchall()
    registros = [{"nsr": n, "momento": fmt_dt(m), "origem": o, "latitude": la, "longitude": lo, "precisao": p}
                 for n, m, o, la, lo, p in linhas]
    return render(request, "ponto.html", ctx, registros=registros)


@router.post("/ponto/marcar")
def marcar(request: Request, dados: dict = Body(...)):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            resultado = P.registrar(
                env,
                foto_data_url=dados.get("foto"),
                latitude=dados.get("latitude"),
                longitude=dados.get("longitude"),
                precisao=dados.get("precisao"),
                origem="web",
                ip=request.client.host if request.client else None,
            )
    except P.PontoErro as erro:
        return JSONResponse({"erro": str(erro)}, status_code=400)
    return {"nsr": resultado["nsr"], "momento": resultado["momento"].isoformat()}


@router.get("/ponto/foto/{nsr}")
def foto(request: Request, nsr: int):
    """Foto do próprio registro (comprovante). Outro funcionário, ou NSR de outra empresa, recebe 404."""
    ctx = load_context(request)
    with env_of(ctx) as env:
        row = env.conn.execute(
            """SELECT m.foto, m.foto_mime FROM ponto_marcacao m
                 JOIN core_user u ON u.parceiro_id = m.parceiro_id AND u.id = %s
                WHERE m.company_id = %s AND m.nsr = %s""",
            (ctx["user"]["id"], ctx["company_id"], nsr),
        ).fetchone()
    if row is None:
        return Response(status_code=404)
    return Response(content=bytes(row[0]), media_type=row[1], headers={"Cache-Control": "private, no-store"})
