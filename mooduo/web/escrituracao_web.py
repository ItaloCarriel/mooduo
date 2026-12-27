"""Tela do SPED, dentro do Fiscal. O TXT sai sem assinatura: quem assina e transmite é o PVA."""

from __future__ import annotations

import calendar
import os
import uuid
from datetime import date

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..addons.mooduo_escrituracao.models import FINALIDADES, TIPOS
from ..addons.mooduo_escrituracao.servico import EscrituracaoErro, gerar
from ..orm import Filter
from .app import env_of, load_context, render, toast
from .records import CONFIG, _fin, _routes

def _revisao_sped(request: Request):
    # O TXT e o relatório contêm dados fiscais e pessoais. Não permitir
    # o acesso pelas telas que leem atributos brutos durante o laboratório.
    if os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") == "1":
        from ..orm.custo_entrada_lab import exigir_web

        with env_of(load_context(request)) as env:
            exigir_web(env, "escrituracao.geracao")


router = APIRouter(dependencies=[Depends(_revisao_sped)])
CONFIG["escrituracao.geracao"] = _fin(
    "/fiscal/sped/geracoes", "Gerações de SPED", "geração", "gerações", "Gerar arquivo", female=True, app="fiscal",
    no_archive=True, default_view="kanban",
    empty_text="Cada arquivo gerado fica registrado aqui, com o relatório do que impediu o TXT. O arquivo nasce em Fiscal > SPED.",
    stages=[("invalido", "Inválido"), ("gerado", "Gerado")])
CONFIG["escrituracao.contabilista"] = _fin(
    "/fiscal/sped/contabilistas", "Contabilista", "contabilista", "contabilistas", "Cadastrar contabilista", app="fiscal",
    no_archive=True, empty_text="O registro 0100 do SPED sai daqui: nome, CPF e CRC. Um contabilista por empresa.")


def botoes(rec) -> list[dict]:
    if rec and rec.id and rec.status == "gerado":
        return [{"url": f"/fiscal/sped/{rec.id}/txt", "label": "Baixar TXT", "primary": True, "method": "get"}]
    return []


CONFIG["escrituracao.geracao"]["flow_buttons"] = botoes


def _so_leitura(request: Request, ctx: dict):
    """A geração nasce em Fiscal > SPED, nunca pelo botão Novo da lista."""
    base = CONFIG["escrituracao.geracao"]["base"]
    if request.url.path.endswith("/novo") or (request.method == "POST" and request.url.path == base):
        return RedirectResponse("/fiscal/sped", status_code=303)
    return None


CONFIG["escrituracao.geracao"]["bloqueio"] = _so_leitura


for _m in ("escrituracao.geracao", "escrituracao.contabilista"):
    _routes(_m, CONFIG[_m]["base"])
ROTULO = dict(TIPOS)
ROTULO_FIN = dict(FINALIDADES)


def _mes(texto: str) -> tuple[date, date] | None:
    partes = (texto or "").split("-")
    if len(partes) != 2 or not all(p.isdigit() for p in partes):
        return None
    ano, mes = int(partes[0]), int(partes[1])
    if not 2000 <= ano <= 2100 or not 1 <= mes <= 12:
        return None
    return date(ano, mes, 1), date(ano, mes, calendar.monthrange(ano, mes)[1])


def _historico(env) -> list[dict]:
    saida = []
    for rec in env["escrituracao.geracao"].search(Filter.TRUE, limit=30):
        rel = rec.relatorio or {}
        if not isinstance(rel, dict):
            rel = {}
        saida.append({
            "id": rec.id, "tipo": ROTULO.get(rec.tipo, rec.tipo), "dt_ini": rec.dt_ini, "dt_fin": rec.dt_fin,
            "finalidade": ROTULO_FIN.get(rec.finalidade, rec.finalidade), "status": rec.status,
            "sha256": rec.sha256 or "", "erros": rel.get("erros") or [], "avisos": rel.get("avisos") or [],
        })
    return saida


def _contabilista(env) -> dict:
    rec = env["escrituracao.contabilista"].search(Filter.TRUE, limit=1)
    if not rec:
        return {}
    return {k: getattr(rec, k) or "" for k in (
        "nome", "cpf", "crc", "email", "fone", "cnpj", "cep", "logradouro", "numero", "complemento", "bairro",
        "municipio_ibge")}


@router.get("/fiscal/sped", response_class=HTMLResponse)
def sped(request: Request):
    ctx = load_context(request)
    hoje = date.today()
    with env_of(ctx) as env:
        return render(request, "escrituracao.html", ctx, tipos=TIPOS, finalidades=FINALIDADES,
                      contabilista=_contabilista(env), historico=_historico(env),
                      competencia=f"{hoje.year:04d}-{hoje.month:02d}",
                      varias=len(ctx["company_ids"]) != 1 or ctx["company_id"] is None)


@router.post("/fiscal/sped/contabilista")
def salvar_contabilista(
    request: Request, nome: str = Form(""), cpf: str = Form(""), crc: str = Form(""), email: str = Form(""),
    fone: str = Form(""), cnpj: str = Form(""), cep: str = Form(""), logradouro: str = Form(""),
    numero: str = Form(""), complemento: str = Form(""), bairro: str = Form(""), municipio_ibge: str = Form(""),
):
    ctx = load_context(request)
    vals = {"nome": nome.strip(), "cpf": cpf.strip(), "crc": crc.strip(), "email": email.strip(),
            "fone": fone.strip(), "cnpj": cnpj.strip(), "cep": cep.strip(), "logradouro": logradouro.strip(),
            "numero": numero.strip(), "complemento": complemento.strip(), "bairro": bairro.strip(),
            "municipio_ibge": municipio_ibge.strip()}
    if not (vals["nome"] and vals["cpf"] and vals["crc"]):
        toast(request, "error", "O contabilista precisa de nome, CPF e CRC.")
        return RedirectResponse("/fiscal/sped", status_code=303)
    if len(ctx["company_ids"]) != 1:
        toast(request, "error", "Escolha uma empresa. Com várias empresas na tela o arquivo não é gerado.")
        return RedirectResponse("/fiscal/sped", status_code=303)
    with env_of(ctx) as env:
        rec = env["escrituracao.contabilista"].search(Filter.TRUE, limit=1)
        if rec:
            rec.write(vals)
        else:
            env["escrituracao.contabilista"].create(vals)
    toast(request, "success", "Contabilista salvo.")
    return RedirectResponse("/fiscal/sped", status_code=303)


@router.post("/fiscal/sped")
def gerar_sped(request: Request, tipo: str = Form("icms_ipi"), competencia: str = Form(""),
               finalidade: str = Form("original")):
    ctx = load_context(request)
    periodo = _mes(competencia)
    if periodo is None:
        toast(request, "error", "Informe o mês da escrituração.")
        return RedirectResponse("/fiscal/sped", status_code=303)
    try:
        with env_of(ctx) as env:
            geracao = gerar(env, tipo=tipo, ini=periodo[0], fim=periodo[1], finalidade=finalidade)
    except EscrituracaoErro as exc:
        toast(request, "error", str(exc))
        return RedirectResponse("/fiscal/sped", status_code=303)
    rel = geracao.relatorio or {}
    erros = rel.get("erros") if isinstance(rel, dict) else None
    if geracao.status == "gerado":
        toast(request, "success", "TXT gerado. Ele não vai assinado: o PVA valida, assina e transmite.")
    else:
        toast(request, "error", (erros or ["A escrituração não foi gerada."])[0])
    return RedirectResponse("/fiscal/sped", status_code=303)


@router.get("/fiscal/sped/{geracao_id}/txt")
def baixar(request: Request, geracao_id: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["escrituracao.geracao"].browse([geracao_id])
        if not rec or rec.status != "gerado" or not rec.txt:
            return Response("Arquivo não encontrado.", status_code=404)
        nome = f"EFD_{rec.tipo}_{rec.dt_ini}.txt"
        return Response(
            rec.txt.encode("latin-1", errors="replace"),
            media_type="text/plain; charset=iso-8859-1",
            headers={"Content-Disposition": f'attachment; filename="{nome}"'},
        )
