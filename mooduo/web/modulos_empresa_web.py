"""Configurações › Usuários e Empresas › Módulos por empresa.

O ramo de atividade do cadastro liga os módulos da empresa (``mooduo_core/segmentos.py``); aqui o administrador
vê o que está ligado, por quê, e liga ou desliga os extras de cada empresa. Desligar nunca apaga dados.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_core import segmentos as S
from .app import db, installed_modules, load_context, render, settings, toast

router = APIRouter()
BASE = "/configuracoes/modulos-empresa"
log = logging.getLogger("mooduo.modulos")


def instalar_pendentes(modulos=None) -> list[str]:
    """Instala no banco os módulos que alguma empresa ligou e ainda não estão instalados (e liga as rotas deles)."""
    from ..modules.installer import instalar_modulo
    from .app import _garantir_grupos_de_acesso, atualizar_modulos_ativos, carregar_rotas

    pedidos = set(modulos if modulos is not None else S.pendentes_instalar)
    S.pendentes_instalar.difference_update(pedidos)
    feitos: list[str] = []
    if not pedidos:
        return feitos
    from ..modules.manifest import load_manifests

    existentes = set(load_manifests(settings.addons_path))
    with db.connect(settings) as conn:
        ja = installed_modules(conn)
        for m in sorted(pedidos):
            if m in ja or m not in existentes:
                continue
            try:
                feitos += instalar_modulo(conn, settings.addons_path, m)
            except Exception:  # noqa: BLE001 — o ramo fica gravado; a instalação pode ser feita em Apps
                log.warning("instalação de %s pedida pelo ramo da empresa falhou", m, exc_info=True)
        atualizar_modulos_ativos(conn)
    for n in feitos:
        carregar_rotas(n)
    if feitos:
        with db.init_pool().connection() as conn:
            _garantir_grupos_de_acesso(conn)
    return feitos


def depois_de_salvar_empresa(request: Request) -> tuple[str, str] | None:
    """Chamado pela tela da empresa depois de salvar: instala o que o ramo pediu e devolve o aviso para o toast."""
    aviso = S.pegar_aviso()
    try:
        instalar_pendentes()
    except Exception:  # noqa: BLE001
        log.warning("instalação dos módulos do ramo falhou", exc_info=True)
    if not aviso:
        return None
    return ("warning" if "Continuam ligados" in aviso else "info"), aviso


def _empresas(conn, ids) -> list[dict]:
    rows = conn.execute(
        """SELECT id, coalesce(nome_fantasia, razao_social), atividade, segmento FROM core_company
            WHERE id = ANY(%s) AND ativo ORDER BY 2""", (list(ids),)).fetchall()
    return [{"id": r[0], "nome": r[1], "ramo": S.atividade_efetiva(r[2], r[3]),
             "ramo_rotulo": S.ATIVIDADE[S.atividade_efetiva(r[2], r[3])]["rotulo"]} for r in rows]


@router.get(BASE, response_class=HTMLResponse)
def tela(request: Request, empresa: str = ""):
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores ajustam os módulos das empresas. Peça a um deles.")
        return RedirectResponse("/configuracoes", status_code=303)
    try:
        alvo_id = uuid.UUID(empresa) if empresa else ctx["company_id"]
    except ValueError:
        alvo_id = ctx["company_id"]
    if alvo_id not in ctx["all_company_ids"]:
        alvo_id = ctx["company_id"]
    from ..modules.manifest import load_manifests

    existentes = set(load_manifests(settings.addons_path))
    with db.init_pool().connection() as conn:
        empresas = _empresas(conn, ctx["all_company_ids"])
        alvo = next((e for e in empresas if e["id"] == alvo_id), empresas[0] if empresas else None)
        instalados = installed_modules(conn)
        est = S.estado(conn, alvo["id"]) if alvo else None
        do_ramo = set(S.modulos_da_atividade(alvo["ramo"])) if alvo else set()
        origens = {m: o for m, o in conn.execute(
            "SELECT module, origem FROM core_company_module WHERE company_id = %s", (alvo["id"],)).fetchall()} if alvo else {}
        with conn.transaction():
            linhas = []
            for m, d in S.OPCIONAIS.items():
                if m not in existentes:
                    continue
                ligado = S.ligado_sem_configuracao(m, instalados) if est is None else est.get(m, False)
                linhas.append({"modulo": m, "rotulo": d["rotulo"], "descricao": d["descricao"], "ligado": ligado,
                               "do_ramo": m in do_ramo, "instalado": m in instalados,
                               "dados": S.tem_dados(conn, alvo["id"], m) if m in instalados else False,
                               "origem": origens.get(m), "depende": [S.OPCIONAIS[x]["rotulo"] for x in d.get("depende", [])]})
    faltando = [S.OPCIONAIS[m]["rotulo"] for m in sorted(do_ramo) if m not in existentes]
    return render(request, "modulos_empresa.html", ctx, empresas=empresas, alvo=alvo, linhas=linhas,
                  configurada=est is not None, faltando=faltando, base=BASE)


@router.post(BASE)
async def salvar(request: Request):
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores ajustam os módulos das empresas. Peça a um deles.")
        return RedirectResponse("/configuracoes", status_code=303)
    form = await request.form()
    try:
        cid = uuid.UUID(str(form.get("empresa", "")))
    except ValueError:
        cid = None
    if cid not in ctx["all_company_ids"]:
        toast(request, "error", "Escolha uma das suas empresas.")
        return RedirectResponse(BASE, status_code=303)
    acao = str(form.get("acao", "salvar"))
    with db.init_pool().connection() as conn:
        with conn.transaction():
            if acao == "reaplicar":
                res = S.aplicar_ramo(conn, cid, manter_manuais=False)
                texto = S.texto_do_resultado(res) or "Os módulos já estavam de acordo com o ramo."
                kind = "warning" if res["mantidos"] else "success"
            else:
                res = S.ajustar(conn, cid, {str(x) for x in form.getlist("ligado")})
                partes = []
                if res["ligados"]:
                    partes.append("Ligados: " + S.rotulos(res["ligados"]) + ".")
                if res["desligados"]:
                    partes.append("Desligados: " + S.rotulos(res["desligados"]) + ".")
                if res["com_dados"]:
                    partes.append("Os dados de " + S.rotulos(res["com_dados"])
                                  + " continuam guardados e voltam se o módulo for ligado de novo.")
                texto = " ".join(partes) or "Nada mudou."
                kind = "warning" if res["com_dados"] else "success"
    if res.get("instalar"):
        instalar_pendentes(res["instalar"])
    S.limpar_cache()
    toast(request, kind, texto)
    return RedirectResponse(f"{BASE}?empresa={cid}", status_code=303)
