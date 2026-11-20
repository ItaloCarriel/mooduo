"""Frete: telas de frota, condutores e viagens, e as ações do MDF-e (emitir, encerrar, cancelar).

As telas de cadastro e a lista/ficha da viagem são as genéricas do sistema (``records``), configuradas aqui. As ações
passam por ``mooduo_frete.servico``, que usa o emissor fiscal com todas as travas (empresa habilitada, certificado,
ambiente). O erro é capturado DENTRO da transação para a rejeição ficar gravada na viagem e no histórico fiscal.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_frete import models as _models  # noqa: F401  (registra os modelos no ORM)
from ..addons.mooduo_fiscal_br import models as _fiscal_models  # noqa: F401
from .records import CONFIG, _fin, _routes

router = APIRouter()

CONFIG["frete.viagem"] = _fin(
    "/frete/viagens", "Viagens", "viagem", "viagens", "Nova viagem", female=True, app="frete", no_archive=True,
    empty_text="A viagem reúne veículo, condutor e os documentos (NF-e/CT-e) que seguem nele. O MDF-e sai dela.",
    stages=[("rascunho", "Rascunho"), ("emitida", "Em viagem"), ("encerrada", "Encerrada"), ("cancelada", "Cancelada")])
CONFIG["frete.veiculo"] = _fin(
    "/frete/veiculos", "Frota", "veículo", "veículos", "Cadastrar veículo", app="frete", active_field="ativo",
    empty_text="Placa, tara, capacidade, carroceria e proprietário. O veículo de terceiro leva o proprietário e o RNTRC.")
CONFIG["frete.condutor"] = _fin(
    "/frete/condutores", "Condutores", "condutor", "condutores", "Cadastrar condutor", app="frete", active_field="ativo",
    empty_text="Nome e CPF de quem dirige. O MDF-e aceita até 10 condutores.")
for _m in ("frete.viagem", "frete.veiculo", "frete.condutor"):
    _routes(_m, CONFIG[_m]["base"])


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def botoes(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    base = f"/frete/viagens/{rec.id}"
    out = []
    if rec.estado == "rascunho":
        out.append({"url": base + "/emitir-mdfe", "label": "Emitir MDF-e", "primary": True,
                    "confirm": "Assina e envia o MDF-e à SEFAZ. Confira documentos, veículo, condutor, CIOT e pedágio.",
                    "confirm_title": "Emitir o MDF-e desta viagem?"})
    elif rec.estado == "emitida":
        out.append({"url": base + "/encerrar", "label": "Encerrar viagem", "primary": True, "method": "get"})
        out.append({"url": base + "/cancelar", "label": "Cancelar MDF-e", "method": "get"})
    if getattr(rec, "mdfe_chave", None):
        out.append({"url": f"/fiscal?aba=documentos&q={rec.mdfe_chave}", "label": "Ver no Fiscal", "method": "get"})
    return out


CONFIG["frete.viagem"]["flow_buttons"] = botoes


def _executar(request: Request, rid, fn, ok: str, *, volta: str | None = None):
    """Roda ``fn(env)``; erro de negócio vira aviso e a transação (com a rejeição gravada) é confirmada."""
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
    from ..addons.mooduo_frete.servico import FreteErro

    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    destino = volta or f"/frete/viagens/{rid}"
    erro = None
    with env_of(ctx) as env:
        if not env["frete.viagem"].browse([rid]):
            erro = "Viagem não encontrada nesta empresa."
        else:
            try:
                fn(env)
            except (FreteErro, ErroFiscal, ErroCertificado, NotImplementedError, ValueError) as exc:
                codigo = getattr(exc, "cstat", None)
                erro = f"{'Rejeição ' + str(codigo) + ': ' if codigo else ''}{getattr(exc, 'motivo', None) or exc}"
    if erro:
        toast(request, "error", erro)
    else:
        toast(request, "success", ok)
    return RedirectResponse(destino, status_code=303)


@router.post("/frete/viagens/{rid}/emitir-mdfe")
def emitir_mdfe(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_frete import servico as frete

    def fn(env):
        frete.emitir_viagem(env, rid, permitir_producao=fiscal.ambiente_configurado(env) == 1)

    return _executar(request, rid, fn, "MDF-e autorizado. A viagem está em andamento.")


def _pagina(request: Request, rid, *, titulo: str, rotulo: str, acao: str, campos: list[dict], aviso: str = ""):
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        v = env["frete.viagem"].browse([rid])
        if not v:
            return RedirectResponse("/frete/viagens", status_code=303)
        nome, chave, estado = v.nome, v.mdfe_chave, v.estado
    if estado != "emitida":
        return RedirectResponse(f"/frete/viagens/{rid}", status_code=303)
    return render(request, "frete_acao.html", ctx, titulo=titulo, rotulo=rotulo, acao=acao, campos=campos,
                  aviso=aviso, rid=rid, viagem=nome, chave=chave)


@router.get("/frete/viagens/{rid}/encerrar", response_class=HTMLResponse)
def encerrar_form(request: Request, rid: uuid.UUID):
    return _pagina(request, rid, titulo="Encerrar a viagem", rotulo="Encerrar MDF-e", acao="encerrar",
                   aviso="O encerramento é definitivo. Informe onde a viagem terminou; em branco, vale o município da "
                         "última descarga.",
                   campos=[{"nome": "cod_municipio", "rotulo": "Código IBGE do município de encerramento",
                            "dica": "7 números (opcional)", "tipo": "text"}])


@router.post("/frete/viagens/{rid}/encerrar")
async def encerrar(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_frete import servico as frete

    form = await request.form()
    ibge = str(form.get("cod_municipio") or "").strip() or None
    return _executar(request, rid, lambda env: frete.encerrar_viagem(env, rid, cod_municipio=ibge),
                     "MDF-e encerrado. A viagem foi concluída.")


@router.get("/frete/viagens/{rid}/cancelar", response_class=HTMLResponse)
def cancelar_form(request: Request, rid: uuid.UUID):
    return _pagina(request, rid, titulo="Cancelar o MDF-e", rotulo="Cancelar MDF-e", acao="cancelar",
                   aviso="O cancelamento só é aceito pela SEFAZ no prazo legal (até 24 h da autorização) e sem "
                         "documento em circulação. Não dá para desfazer.",
                   campos=[{"nome": "justificativa", "rotulo": "Justificativa (15 a 255 caracteres)", "tipo": "textarea",
                            "obrigatorio": True}])


@router.post("/frete/viagens/{rid}/cancelar")
async def cancelar(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_frete import servico as frete

    form = await request.form()
    just = str(form.get("justificativa") or "")
    return _executar(request, rid, lambda env: frete.cancelar_viagem(env, rid, just), "MDF-e cancelado.")
