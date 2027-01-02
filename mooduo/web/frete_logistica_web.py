"""Frete: telas e API da logística — tabela de frete, trechos, praças de pedágio, roteirização, cotação, vale-pedágio
e rastreamento da viagem.

As regras estão em ``mooduo_frete.logistica``. Aqui ficam só as telas (``records``), as ações da viagem (``_executar``,
que mostra a mensagem de erro e grava o que precisa) e os endpoints JSON.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..addons.mooduo_frete import logistica as L
from .custo_frete_lab import revisao_frete
from .frete_web import _executar, _web
from .records import CONFIG, _fin, _routes

router = APIRouter()

CONFIG["frete.tabela"] = _fin(
    "/frete/tabelas", "Tabelas de frete", "tabela", "tabelas", "Nova tabela", female=True, app="frete",
    active_field="ativo",
    empty_text="Valor fixo, R$ por kg e R$ por km por origem e destino. Uma tabela geral ou uma por cliente.")
CONFIG["frete.trecho"] = _fin(
    "/frete/trechos", "Trechos", "trecho", "trechos", "Cadastrar trecho", app="frete", no_archive=True,
    empty_text="Distância e tempo entre duas cidades. A roteirização ordena as paradas com estes trechos.")
CONFIG["frete.praca"] = _fin(
    "/frete/pracas", "Praças de pedágio", "praça", "praças", "Cadastrar praça", female=True, app="frete",
    active_field="ativo",
    empty_text="Tarifa de cada praça conforme a tabela oficial vigente. O pedágio da viagem soma as praças da rota.")
for _m in ("frete.tabela", "frete.trecho", "frete.praca"):
    _routes(_m, CONFIG[_m]["base"])


# --------------------------------------------------------------------------- ações da viagem
def _vale_operadora(env) -> str:
    from ..addons.mooduo_settings.models import get_value

    return str(get_value(env, "frete.vale_operadora") or "").strip()


@router.post("/frete/viagens/{rid}/calcular-pedagio", dependencies=[Depends(revisao_frete)])
def calcular_pedagio(request: Request, rid: uuid.UUID):
    def fn(env):
        L.estimar_pedagio(env, rid)

    return _executar(request, rid, fn, "Pedágio calculado. Veja o valor na viagem.")


@router.post("/frete/viagens/{rid}/comprar-vale-pedagio", dependencies=[Depends(revisao_frete)])
def comprar_vale_pedagio(request: Request, rid: uuid.UUID):
    def fn(env):
        codigo = _vale_operadora(env)
        if not codigo:
            raise L.OperadoraNaoConfigurada("Escolha a operadora em Configurações › Frete › Vale-pedágio.")
        L.comprar_vale(env, rid, codigo)

    return _executar(request, rid, fn, "Vale-pedágio comprado. O valor já vai para o MDF-e.")


# --------------------------------------------------------------------------- JSON
def _json_erro(status: int, mensagem: str):
    return JSONResponse({"ok": False, "erro": mensagem}, status_code=status)


def _env_do_token(request: Request):
    """Ambiente da empresa do token ``Authorization: Bearer`` (o mesmo token da API de serviços), ou None."""
    from .. import db
    from ..addons.mooduo_service import acesso as AC

    cab = request.headers.get("authorization", "")
    token = cab[7:].strip() if cab.lower().startswith("bearer ") else ""
    with db.init_pool().connection() as conn:
        dados = AC.resolver_token(conn, token)
    if not dados:
        return None
    return db.pooled_env(user_id=dados["user_id"], company_id=dados["empresa_id"], company_ids=[dados["empresa_id"]])


@router.post("/api/v1/frete/rastreio")
async def rastreio_api(request: Request):
    """Registra uma posição. O rastreador informa a placa (viagem em andamento) ou o ``viagem_id``."""
    try:
        corpo = await request.json()
    except Exception:  # noqa: BLE001
        return _json_erro(400, "Envie o corpo em JSON.")
    if not isinstance(corpo, dict):
        return _json_erro(400, "Envie um objeto JSON.")
    cm = _env_do_token(request)
    if cm is None:
        return _json_erro(401, "Token inválido ou vencido.")
    with cm as env:
        try:
            viagem_id = corpo.get("viagem_id")
            if not viagem_id:
                viagem = L.viagem_em_andamento_da_placa(env, str(corpo.get("placa") or ""))
                if not viagem:
                    return _json_erro(404, "Nenhuma viagem em andamento para esta placa.")
                viagem_id = viagem.id
            r = L.registrar_posicao(env, uuid.UUID(str(viagem_id)), latitude=corpo.get("latitude"),
                                    longitude=corpo.get("longitude"), momento=corpo.get("momento"),
                                    velocidade=corpo.get("velocidade"), evento=corpo.get("evento"),
                                    descricao=str(corpo.get("descricao") or ""),
                                    origem=str(corpo.get("origem") or "rastreador"))
        except (L.LogisticaErro, ValueError) as exc:
            return _json_erro(422, str(exc))
    return {"ok": True, **r}


@router.get("/api/v1/frete/viagens/{rid}/posicoes")
def posicoes_api(request: Request, rid: uuid.UUID):
    from ..orm import Filter

    cm = _env_do_token(request)
    if cm is None:
        return _json_erro(401, "Token inválido ou vencido.")
    with cm as env:
        linhas = env["frete.posicao"].search(Filter.eq("viagem_id", rid), order="momento desc", limit=100)
        posicoes = [{"momento": p.momento.isoformat() if p.momento else None, "latitude": str(p.latitude),
                     "longitude": str(p.longitude),
                     "velocidade": str(p.velocidade) if p.velocidade is not None else None,
                     "evento": p.evento, "descricao": p.descricao or "", "origem": p.origem} for p in linhas]
    return {"ok": True, "posicoes": posicoes}


@router.get("/frete/api/roteirizar")
def api_roteirizar(request: Request, origem: uuid.UUID, paradas: str):
    """Ordena as paradas (ids de cidade separados por vírgula) pelos trechos cadastrados."""
    env_of, _fe, load_context, _render, _toast = _web()
    ids = [p.strip() for p in paradas.split(",") if p.strip()]
    try:
        with env_of(load_context(request)) as env:
            rota = L.roteirizar(str(origem), ids, L.trechos_da_empresa(env))
    except L.LogisticaErro as exc:
        return _json_erro(422, str(exc))
    return {"ok": True, "ordem": rota.ordem, "km": str(rota.km), "horas": str(rota.horas),
            "completa": rota.completa, "faltantes": [list(f) for f in rota.faltantes]}


@router.get("/frete/api/cotar", dependencies=[Depends(revisao_frete)])
def api_cotar(request: Request, tabela: uuid.UUID, peso: str = "0", origem: uuid.UUID | None = None,
              destino: uuid.UUID | None = None, uf: str | None = None, km: str | None = None):
    """Valor do frete pela tabela. Sem ``km``, usa o trecho origem→destino cadastrado."""
    env_of, _fe, load_context, _render, _toast = _web()
    try:
        with env_of(load_context(request)) as env:
            linha = L.escolher_linha(L.linhas_da_tabela(env, tabela), str(origem) if origem else None,
                                     str(destino) if destino else None, uf)
            if linha is None:
                raise L.LogisticaErro("Nenhuma linha da tabela atende esta origem e este destino.")
            distancia = km
            if distancia is None and origem and destino:
                trecho = L._trecho(L.trechos_da_empresa(env), str(origem), str(destino))   # vale nos dois sentidos
                distancia = str(trecho[0]) if trecho else None
            if distancia is None:
                raise L.LogisticaErro("Informe a distância (km) ou cadastre o trecho.")
            valor = L.precificar(linha, peso, distancia)
    except L.LogisticaErro as exc:
        return _json_erro(422, str(exc))
    return {"ok": True, "valor": str(valor), "km": str(distancia)}
