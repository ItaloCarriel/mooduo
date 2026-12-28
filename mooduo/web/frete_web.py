"""Frete: telas de frota, condutores e viagens, e as ações do MDF-e (emitir, encerrar, cancelar).

As telas de cadastro e a lista/ficha da viagem são as genéricas do sistema (``records``), configuradas aqui. As ações
passam por ``mooduo_frete.servico``, que usa o emissor fiscal com todas as travas (empresa habilitada, certificado,
ambiente). O erro é capturado DENTRO da transação para a rejeição ficar gravada na viagem e no histórico fiscal.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_frete import models as _models  # noqa: F401  (registra os modelos no ORM)
from ..addons.mooduo_fiscal_br import models as _fiscal_models  # noqa: F401
from .custo_frete_lab import em_revisao_registro, revisao_frete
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


def botao_imprimir(rec, chave, rotulo: str) -> dict | None:
    """Botão do documento auxiliar (DAMDFE, DACTE) do documento já autorizado, aberto no PDF do Fiscal."""
    if not chave or em_revisao_registro(rec):
        return None
    from ..orm import Filter

    emitido = rec.env["fiscal.emitido"].search(Filter.eq("chave", chave), limit=1)
    if emitido and emitido.xml_autorizado and emitido.situacao in ("autorizada", "cancelada"):
        return {"url": f"/fiscal/{emitido.id}/danfe", "label": f"Imprimir {rotulo}", "method": "get"}
    return None


def botoes(rec) -> list[dict]:
    if not rec or not rec.id or em_revisao_registro(rec):
        return []
    base = f"/frete/viagens/{rec.id}"
    out = []
    if rec.estado == "rascunho":
        out.append({"url": base + "/emitir-mdfe", "label": "Emitir MDF-e", "primary": True,
                    "confirm": "Assina e envia o MDF-e à SEFAZ. Confira documentos, veículo, condutor, CIOT e pedágio.",
                    "confirm_title": "Emitir o MDF-e desta viagem?"})
    if rec.estado == "rascunho" and rec.tp_emit != "2" and not rec.ciot:
        out.append({"url": base + "/gerar-ciot", "label": "Gerar CIOT",
                    "confirm": "Pede à ANTT um identificador de CIOT para esta empresa. O serviço só existe em produção: "
                               "o identificador é real.",
                    "confirm_title": "Gerar o identificador do CIOT?"})
    if rec.estado == "rascunho" and rec.tp_emit != "2" and rec.ciot and rec.ciot_estado != "declarado":
        out.append({"url": base + "/declarar-ciot", "label": "Declarar CIOT",
                    "confirm": "Envia a operação à ANTT (API de integração). O CIOT precisa existir antes do MDF-e.",
                    "confirm_title": "Declarar o CIOT à ANTT?"})
    if rec.estado != "rascunho" and rec.ciot_estado == "declarado":
        out.append({"url": base + "/encerrar-ciot", "label": "Encerrar CIOT",
                    "confirm": "Declara à ANTT que a operação de transporte chegou ao fim.",
                    "confirm_title": "Encerrar o CIOT?"})
    if rec.estado == "emitida":
        out.append({"url": base + "/encerrar", "label": "Encerrar viagem", "primary": True, "method": "get"})
        out.append({"url": base + "/cancelar", "label": "Cancelar MDF-e", "method": "get"})
    imprimir = botao_imprimir(rec, getattr(rec, "mdfe_chave", None), "DAMDFE")
    if imprimir:
        out.append(imprimir)
    if getattr(rec, "mdfe_chave", None):
        out.append({"url": f"/fiscal?aba=documentos&q={rec.mdfe_chave}", "label": "Ver no Fiscal", "method": "get"})
    return out


def botoes_com_logistica(rec) -> list[dict]:
    """Botões da viagem, mais os da logística (pedágio), que dependem das praças gravadas."""
    from ..orm import Filter

    out = botoes(rec)
    if not rec or not rec.id or em_revisao_registro(rec) or rec.estado not in ("rascunho", "emitida"):
        return out
    base = f"/frete/viagens/{rec.id}"
    if rec.env["frete.viagem_praca"].search_count(Filter.eq("viagem_id", rec.id)):
        out.append({"url": base + "/calcular-pedagio", "label": "Calcular pedágio", "method": "post"})
        vale = rec.env["frete.vale_pedagio"].search(Filter.eq("viagem_id", rec.id), limit=1)
        if vale and vale.situacao != "comprado" and rec.estado == "rascunho":   # depois do MDF-e o vale não grava
            out.append({"url": base + "/comprar-vale-pedagio", "label": "Comprar vale-pedágio",
                        "confirm": "Compra o vale-pedágio na operadora configurada (cobrança real). Confira praças e valor.",
                        "confirm_title": "Comprar o vale-pedágio desta viagem?"})
    return out


CONFIG["frete.viagem"]["flow_buttons"] = botoes_com_logistica


def _executar(request: Request, rid, fn, ok: str, *, volta: str | None = None, modelo: str = "frete.viagem",
              base: str = "/frete/viagens"):
    """Roda ``fn(env)``; erro de negócio vira aviso e a transação (com a rejeição gravada) é confirmada."""
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
    from ..addons.mooduo_frete.servico import FreteErro

    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    destino = volta or f"{base}/{rid}"
    erro = None
    with env_of(ctx) as env:
        if not env[modelo].browse([rid]):
            erro = "Registro não encontrado nesta empresa."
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


@router.post("/frete/viagens/{rid}/emitir-mdfe", dependencies=[Depends(revisao_frete)])
def emitir_mdfe(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_frete import servico as frete

    def fn(env):
        frete.emitir_viagem(env, rid, permitir_producao=fiscal.ambiente_configurado(env) == 1)

    return _executar(request, rid, fn, "MDF-e autorizado. A viagem está em andamento.")


def _pagina(request: Request, rid, *, titulo: str, rotulo: str, acao: str, campos: list[dict], aviso: str = "",
            cte: bool = False):
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    base = "/frete/conhecimentos" if cte else "/frete/viagens"
    with env_of(ctx) as env:
        v = env["frete.conhecimento" if cte else "frete.viagem"].browse([rid])
        if not v:
            return RedirectResponse(base, status_code=303)
        nome, chave, estado = v.nome, (v.cte_chave if cte else v.mdfe_chave), v.estado
    if estado != ("emitido" if cte else "emitida"):
        return RedirectResponse(f"{base}/{rid}", status_code=303)
    return render(request, "frete_acao.html", ctx, titulo=titulo, rotulo=rotulo, acao=acao, campos=campos,
                  aviso=aviso, rid=rid, viagem=nome, chave=chave, base=base, base_lista=base,
                  lista="Fichas de frete (CT-e)" if cte else "Viagens")


@router.get("/frete/viagens/{rid}/encerrar", response_class=HTMLResponse, dependencies=[Depends(revisao_frete)])
def encerrar_form(request: Request, rid: uuid.UUID):
    return _pagina(request, rid, titulo="Encerrar a viagem", rotulo="Encerrar MDF-e", acao="encerrar",
                   aviso="O encerramento é definitivo. Informe onde a viagem terminou; em branco, vale o município da "
                         "última descarga.",
                   campos=[{"nome": "cod_municipio", "rotulo": "Código IBGE do município de encerramento",
                            "dica": "7 números (opcional)", "tipo": "text"}])


@router.post("/frete/viagens/{rid}/encerrar", dependencies=[Depends(revisao_frete)])
async def encerrar(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_frete import servico as frete

    form = await request.form()
    ibge = str(form.get("cod_municipio") or "").strip() or None
    return _executar(request, rid, lambda env: frete.encerrar_viagem(env, rid, cod_municipio=ibge),
                     "MDF-e encerrado. A viagem foi concluída.")


@router.get("/frete/viagens/{rid}/cancelar", response_class=HTMLResponse, dependencies=[Depends(revisao_frete)])
def cancelar_form(request: Request, rid: uuid.UUID):
    return _pagina(request, rid, titulo="Cancelar o MDF-e", rotulo="Cancelar MDF-e", acao="cancelar",
                   aviso="O cancelamento só é aceito pela SEFAZ no prazo legal (até 24 h da autorização) e sem "
                         "documento em circulação. Não dá para desfazer.",
                   campos=[{"nome": "justificativa", "rotulo": "Justificativa (15 a 255 caracteres)", "tipo": "textarea",
                            "obrigatorio": True}])


@router.post("/frete/viagens/{rid}/cancelar", dependencies=[Depends(revisao_frete)])
async def cancelar(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_frete import servico as frete

    form = await request.form()
    just = str(form.get("justificativa") or "")
    return _executar(request, rid, lambda env: frete.cancelar_viagem(env, rid, just), "MDF-e cancelado.")


# --------------------------------------------------------------------------- CT-e: ficha de frete da fatura
CONFIG["frete.conhecimento"] = _fin(
    "/frete/conhecimentos", "Fichas de frete (CT-e)", "ficha de frete", "fichas de frete", "Nova ficha", female=True,
    app="frete", no_archive=True,
    empty_text="O CT-e sai da fatura de cliente: abra a fatura e use Ficha de frete (CT-e).",
    stages=[("rascunho", "Rascunho"), ("emitido", "CT-e emitido"), ("cancelado", "Cancelado")])
_routes("frete.conhecimento", "/frete/conhecimentos")


def botoes_ficha(rec) -> list[dict]:
    if not rec or not rec.id or em_revisao_registro(rec):
        return []
    base = f"/frete/conhecimentos/{rec.id}"
    out = []
    if rec.estado == "rascunho":
        out.append({"url": base + "/emitir-cte", "label": "Emitir CT-e", "primary": True,
                    "confirm": "Assina e envia o CT-e à SEFAZ. Confira partes, carga, NF-e, ICMS e RNTRC.",
                    "confirm_title": "Emitir o CT-e?"})
    elif rec.estado == "emitido":
        out.append({"url": base + "/cancelar", "label": "Cancelar CT-e", "method": "get"})
    if rec.movimento_id:
        out.append({"url": f"/financeiro/movimentos/{rec.movimento_id}", "label": "Abrir fatura", "method": "get"})
    if getattr(rec, "carrinho_id", None):
        out.append({"url": f"/carrinhos/{rec.carrinho_id}", "label": "Abrir carrinho", "method": "get"})
    imprimir = botao_imprimir(rec, getattr(rec, "cte_chave", None), "DACTE")
    if imprimir:
        out.append(imprimir)
    if getattr(rec, "cte_chave", None):
        out.append({"url": f"/fiscal?aba=documentos&q={rec.cte_chave}", "label": "Ver no Fiscal", "method": "get"})
    return out


CONFIG["frete.conhecimento"]["flow_buttons"] = botoes_ficha


@router.get("/frete/fatura/{rid}", dependencies=[Depends(revisao_frete)])
def ficha_da_fatura(request: Request, rid: uuid.UUID):
    """Abre (ou cria, já com os dados da fatura) a ficha de frete do CT-e."""
    from ..addons.mooduo_frete.servico import FreteErro, ficha_da_fatura as abrir

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            ficha = abrir(env, rid)
            destino = f"/frete/conhecimentos/{ficha.id}"
    except FreteErro as exc:
        toast(request, "error", str(exc))
        destino = f"/financeiro/movimentos/{rid}"
    return RedirectResponse(destino, status_code=303)


@router.get("/frete/carrinho/{rid}", dependencies=[Depends(revisao_frete)])
def ficha_do_carrinho(request: Request, rid: uuid.UUID):
    """Abre (ou cria, já com os dados do carrinho) a ficha de frete do CT-e."""
    from ..addons.mooduo_frete.servico import FreteErro, ficha_do_carrinho as abrir

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            ficha = abrir(env, rid)
            destino = f"/frete/conhecimentos/{ficha.id}"
    except FreteErro as exc:
        toast(request, "error", str(exc))
        destino = f"/carrinhos/{rid}"
    return RedirectResponse(destino, status_code=303)


@router.post("/frete/conhecimentos/{rid}/emitir-cte", dependencies=[Depends(revisao_frete)])
def emitir_cte(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_frete import servico as frete

    def fn(env):
        frete.emitir_conhecimento(env, rid, permitir_producao=fiscal.ambiente_configurado(env) == 1)

    return _executar(request, rid, fn, "CT-e autorizado.", modelo="frete.conhecimento", base="/frete/conhecimentos")


@router.get("/frete/conhecimentos/{rid}/cancelar", response_class=HTMLResponse, dependencies=[Depends(revisao_frete)])
def cancelar_cte_form(request: Request, rid: uuid.UUID):
    return _pagina(request, rid, titulo="Cancelar o CT-e", rotulo="Cancelar CT-e", acao="cancelar", cte=True,
                   aviso="O cancelamento só é aceito pela SEFAZ no prazo e nas condições legais. Não dá para desfazer.",
                   campos=[{"nome": "justificativa", "rotulo": "Justificativa (15 a 255 caracteres)", "tipo": "textarea",
                            "obrigatorio": True}])


@router.post("/frete/conhecimentos/{rid}/cancelar", dependencies=[Depends(revisao_frete)])
async def cancelar_cte(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_frete import servico as frete

    form = await request.form()
    just = str(form.get("justificativa") or "")
    return _executar(request, rid, lambda env: frete.cancelar_conhecimento(env, rid, just), "CT-e cancelado.",
                     modelo="frete.conhecimento", base="/frete/conhecimentos")


# Botão na fatura de cliente: abre a ficha de frete do CT-e (empresa habilitada e módulo instalado)
from . import fatura_web as _fatura_web  # noqa: E402,F401

_botoes_fatura = CONFIG["fin.movimento"].get("flow_buttons")


def _botoes_fatura_com_cte(rec):
    out = list(_botoes_fatura(rec)) if _botoes_fatura else []
    if rec and em_revisao_registro(rec):
        return out
    try:
        from .app import installed_modules

        if (rec.tipo == "venda" and rec.estado in ("rascunho", "lancado") and not rec.estornado and not rec.estorno_de
                and "mooduo_frete" in installed_modules(rec.env.conn)):
            from ..addons.mooduo_fiscal_br import servico as fiscal

            if fiscal.habilitado(rec.env, "cte"):
                out.append({"url": f"/frete/fatura/{rec.id}", "label": "Ficha de frete (CT-e)", "method": "get"})
    except Exception:  # noqa: BLE001 — o botão extra nunca derruba a fatura
        pass
    return out


CONFIG["fin.movimento"]["flow_buttons"] = _botoes_fatura_com_cte


# --------------------------------------------------------------------------- CIOT (API da ANTT)
def _ciot_acao(request: Request, rid, fn_nome: str, ok: str, **kw):
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_frete import servico as frete

    def fn(env):
        getattr(frete, fn_nome)(env, rid, permitir_producao=fiscal.ambiente_configurado(env) == 1, **kw)

    return _executar(request, rid, fn, ok)


@router.post("/frete/viagens/{rid}/declarar-ciot", dependencies=[Depends(revisao_frete)])
def declarar_ciot(request: Request, rid: uuid.UUID):
    return _ciot_acao(request, rid, "declarar_ciot", "CIOT declarado à ANTT.")


@router.post("/frete/viagens/{rid}/encerrar-ciot", dependencies=[Depends(revisao_frete)])
def encerrar_ciot(request: Request, rid: uuid.UUID):
    return _ciot_acao(request, rid, "encerrar_ciot", "CIOT encerrado na ANTT.")


# Botão no carrinho (pedido de frete) de uma venda: abre a ficha de frete do CT-e
_botoes_carrinho = CONFIG["ped.carrinho"].get("flow_buttons")


def _botoes_carrinho_com_cte(rec):
    out = list(_botoes_carrinho(rec)) if _botoes_carrinho else []
    if rec and em_revisao_registro(rec):
        return out
    try:
        if rec and rec.id and rec.tipo == "entrega" and rec.estado != "cancelado" and rec.frete_modalidade != "9":
            from ..addons.mooduo_fiscal_br import servico as fiscal

            if fiscal.habilitado(rec.env, "cte"):
                out.append({"url": f"/frete/carrinho/{rec.id}", "label": "Ficha de frete (CT-e)", "method": "get"})
    except Exception:  # noqa: BLE001 — o botão extra nunca derruba o carrinho
        pass
    return out


CONFIG["ped.carrinho"]["flow_buttons"] = _botoes_carrinho_com_cte


@router.post("/frete/viagens/{rid}/gerar-ciot", dependencies=[Depends(revisao_frete)])
def gerar_ciot(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_frete import servico as frete

    return _executar(request, rid, lambda env: frete.gerar_ciot_id(env, rid),
                     "CIOT gerado pela ANTT. Informe os dados da operação e use Declarar CIOT.")


@router.post("/frete/api/preencher", dependencies=[Depends(revisao_frete)])
async def api_preencher(request: Request):
    """Sugestões para o formulário quando um campo é escolhido (ver static/frete.js). Não grava nada."""
    from fastapi.responses import JSONResponse

    from ..addons.mooduo_frete import servico as frete

    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)          # login antes de qualquer coisa: anônimo volta para /login (303)
    try:
        corpo = await request.json()
    except ValueError:
        raise HTTPException(422, "envie um corpo JSON válido") from None
    if not isinstance(corpo, dict):
        raise HTTPException(422, "envie um corpo JSON válido")
    modelo = str(corpo.get("modelo") or "")
    if modelo not in frete.OBSERVADOS:
        return JSONResponse({"preencher": {}})
    with env_of(ctx) as env:
        dados = frete.sugestoes(env, modelo, str(corpo.get("campo") or ""), corpo.get("valor"), corpo.get("atuais") or {})
    return JSONResponse({"preencher": dados})
