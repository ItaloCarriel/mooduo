"""Loja de roupas: telas de Modelos, Variações, o painel de estoque, o histórico de compras do cliente e os relatórios.

Modelos e Variações usam as telas genéricas de cadastro (records: lista, formulário, busca com ?f=) com as visões de
``mooduo_loja_roupas/views``. O painel é próprio, como o do Estoque: o saldo é conta sobre os movimentos. A regra de
saldo, de mínimo e de geração das variações fica no serviço do módulo; aqui só se chama. Histórico e relatórios (Fase C)
são consultas de ``mooduo_loja_roupas.relatorios`` e só abrem para quem vê as vendas (``acesso.pode_ver_vendas``).

Só existe com o módulo instalado (guarda de ``carregar_rotas``) e ligado para a empresa ativa: o ramo
"Varejo › Loja de roupas" liga o módulo (``mooduo_core/segmentos.py``, guarda em ``web/guarda_modulos.py``).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_loja_roupas import relatorios as REL
from ..addons.mooduo_loja_roupas import servico as LOJA
from ..addons.mooduo_loja_roupas.acesso import exigir_vendas
from ..orm import Filter
from .painel_lista_origem import url_moda
from .records import CONFIG, _aux, bulk_archive, form_create, form_new, form_open, form_save, list_page

router = APIRouter()

BASE = "/loja-roupas"
MODELOS = BASE + "/modelos"
VARIACOES = BASE + "/variacoes"
ESTOQUE = BASE + "/estoque"
CLIENTES = BASE + "/clientes"
RELATORIOS = BASE + "/relatorios"


def _doc(valor) -> str:
    """CPF/CNPJ com pontuação; vazio ou só zeros (consumidor final) vira vazio, e a tela mostra um traço."""
    from ..addons.mooduo_core.models import format_doc

    d = "".join(ch for ch in str(valor or "") if ch.isdigit())
    return "" if not d.strip("0") else format_doc(d)


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, load_context, render, toast, friendly_error


# --------------------------------------------------------------------------- configuração das telas genéricas
def _botoes_modelo(rec) -> list[dict]:
    n = rec.env["loja.variacao"].search_count(Filter.and_(Filter.eq("modelo_id", rec.id),
                                                          Filter.eq("company_id", rec.env.company_id)))
    return [{"url": f"{MODELOS}/{rec.id}/gerar-variacoes", "label": "Gerar variações", "primary": True,
             "confirm": "Cria uma variação (com produto e SKU próprios nesta empresa) para cada cor × tamanho da grade "
                        "que ainda não existe. As que já existem ficam como estão.",
             "confirm_title": "Gerar as variações da grade?"},
            {"url": f"{VARIACOES}?modelo={rec.id}", "label": f"Variações ({n})", "method": "get"}]


def _modelo_da_url(request: Request):
    try:
        return uuid.UUID(request.query_params.get("modelo") or "")
    except ValueError:
        return None


def _dominio_variacoes(request: Request, env):
    """?modelo=<id> (botão do modelo) e o filtro Abaixo do mínimo, cuja regra é a do serviço (saldo ≤ mínimo)."""
    dom = Filter.TRUE
    modelo = _modelo_da_url(request)
    if modelo:
        dom = Filter.eq("modelo_id", modelo)
    if "abaixo_minimo" in request.query_params.getlist("f"):
        ids = [r["variacao_id"] for r in LOJA.variacoes_abaixo_do_minimo(env, modelo_id=modelo)] if env.company_id else []
        dom = Filter.and_(dom, Filter.in_("id", ids))
    return dom


CONFIG["loja.modelo"] = {
    **_aux(MODELOS, "Modelos", "modelo", "modelos", "Cadastrar modelo",
           empty_text="O modelo é o produto-pai: categoria, NCM, preço e a grade de cores e tamanhos. "
                      "Depois, Gerar variações cria um produto com SKU para cada combinação."),
    "app": "loja_roupas", "view_key": "loja_modelos", "flow_buttons": _botoes_modelo,
    "archive_one": "some das listas; as variações e os produtos dele continuam salvos.",
    "archive_many": "Os modelos selecionados somem das listas; as variações e os produtos continuam salvos.",
}
CONFIG["loja.variacao"] = {
    **_aux(VARIACOES, "Variações", "variação", "variações", "Gerar pelo modelo", female=True,
           empty_text="As variações nascem do modelo: abra um modelo e use Gerar variações."),
    "app": "loja_roupas", "view_key": "loja_variacoes", "extra_domain": _dominio_variacoes, "female": True,
    "create_choices": [("Gerar pelo modelo", MODELOS)],
    "archive_one": "some das listas; o produto e o histórico de estoque continuam salvos.",
    "archive_many": "As variações selecionadas somem das listas; os produtos e o estoque continuam salvos.",
}


# --------------------------------------------------------------------------- rotas genéricas sob /loja-roupas
def _rotas(model: str, base: str, *, cria: bool = True) -> None:
    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def novo(request: Request):
        if not cria:
            return RedirectResponse(MODELOS, status_code=303)
        return form_new(request, model)

    async def criar(request: Request):
        if not cria:
            return RedirectResponse(MODELOS, status_code=303)
        return await form_create(request, model)

    async def arquivar_lote(request: Request):
        form = await request.form()
        return bulk_archive(request, model, form.getlist("ids"), form.get("back") or base)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    async def arquivar(request: Request, rid: uuid.UUID):
        return bulk_archive(request, model, [str(rid)], base)

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base, criar, methods=["POST"])
    router.add_api_route(base + "/arquivar", arquivar_lote, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}/arquivar", arquivar, methods=["POST"])


@router.get(BASE)
def inicio():
    return RedirectResponse(MODELOS, status_code=303)


@router.post(MODELOS + "/{rid:uuid}/gerar-variacoes")
def gerar_variacoes(request: Request, rid: uuid.UUID):
    env_of, load_context, _render, toast, friendly_error = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            r = LOJA.gerar_variacoes(env, rid)
            criadas, existentes = len(r["criadas"]), len(r["existentes"])
    except Exception as exc:  # noqa: BLE001 — erro de regra (grade vazia, sem empresa) vira aviso na tela
        toast(request, "error", str(exc) if isinstance(exc, LOJA.LojaErro) else friendly_error(exc))
        return RedirectResponse(f"{MODELOS}/{rid}", status_code=303)
    if criadas:
        toast(request, "success", (f"{criadas} variação criada" if criadas == 1 else f"{criadas} variações criadas")
              + (f"; {existentes} já existia." if existentes == 1 else f"; {existentes} já existiam." if existentes else "."))
    else:
        toast(request, "info", "Nenhuma variação nova: "
                   + ("a única combinação da grade já existe." if existentes == 1 else f"as {existentes} combinações da grade já existem."))
    return RedirectResponse(f"{VARIACOES}?modelo={rid}", status_code=303)


_rotas("loja.modelo", MODELOS)
_rotas("loja.variacao", VARIACOES, cria=False)


# --------------------------------------------------------------------------- painel de estoque
@router.get(ESTOQUE, response_class=HTMLResponse)
def estoque(request: Request, q: str = "", f: str = ""):
    env_of, load_context, render, _toast, _fe = _web()
    ctx = load_context(request)
    itens, alertas = [], []
    with env_of(ctx) as env:
        if env.company_id:
            alertas = LOJA.variacoes_abaixo_do_minimo(env)
            baixos = {a["variacao_id"] for a in alertas}
            variacoes = env["loja.variacao"].search(Filter.eq("company_id", env.company_id), limit=5000)
            modelos = {m.id: m.display_name for m in env["loja.modelo"].browse(list({v.modelo_id for v in variacoes}))}
            termos = q.lower().split()
            for v in variacoes:
                row = v._records[0]
                item = {"id": v.id, "sku": row.get("sku") or "", "modelo": modelos.get(v.modelo_id, ""), "cor": v.cor,
                        "tamanho": v.tamanho, "saldo": row.get("saldo"), "minimo": row.get("estoque_minimo"),
                        "baixo": v.id in baixos, "negativo": (row.get("saldo") or 0) < 0}
                texto = " ".join(str(item[k]) for k in ("sku", "modelo", "cor", "tamanho")).lower()
                if termos and not all(t in texto for t in termos):
                    continue
                if f == "baixo" and not item["baixo"]:
                    continue
                itens.append(item)
    return render(request, "loja_estoque.html", ctx, itens=itens, alertas=alertas, q=q, f=f, base=ESTOQUE,
                  variacoes_url=VARIACOES)


# --------------------------------------------------------------------------- clientes e histórico de compras (Fase C)
@router.get(CLIENTES, response_class=HTMLResponse)
def clientes(request: Request, q: str = ""):
    env_of, load_context, render, _toast, _fe = _web()
    ctx = load_context(request)
    itens, empresa = [], ""
    with env_of(ctx) as env:
        exigir_vendas(env)
        if env.company_id:
            itens = REL.clientes_com_compras(env, q)
            for c in itens:
                c["cpf_cnpj"] = _doc(c.get("cpf_cnpj"))
            empresa = REL.nome_da_empresa(env)
    return render(request, "loja_clientes.html", ctx, itens=itens, q=q, base=CLIENTES, empresa=empresa)


@router.get(CLIENTES + "/{pid:uuid}/compras", response_class=HTMLResponse)
def compras_do_cliente(request: Request, pid: uuid.UUID):
    env_of, load_context, render, toast, _fe = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        exigir_vendas(env)
        try:
            hist = REL.historico_do_cliente(env, pid)
            hist["cliente"]["cpf_cnpj"] = _doc(hist["cliente"].get("cpf_cnpj"))
            empresa = REL.nome_da_empresa(env)
        except REL.RelatorioErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse(CLIENTES, status_code=303)
    return render(request, "loja_cliente_compras.html", ctx, hist=hist, empresa=empresa, clientes_url=CLIENTES,
                  variacoes_url=VARIACOES)


# --------------------------------------------------------------------------- relatórios (Fase C)
@router.get(RELATORIOS, response_class=HTMLResponse)
def relatorios(request: Request, inicio: str = "", fim: str = "", modelo: str = "", classe: str = "",
               detalhes: str = "", offset: int = 0):
    from urllib.parse import urlencode

    from .app import url_with
    env_of, load_context, render, toast, _fe = _web()
    ctx = load_context(request)
    modelo_id = _modelo_da_url(request)
    with env_of(ctx) as env:
        exigir_vendas(env)
        if env.company_id is None:
            toast(request, "error", "Escolha a empresa: as vendas e o estoque são de cada empresa.")
            return RedirectResponse(MODELOS, status_code=303)
        try:
            doc = REL.resumo_vendas(env, inicio, fim, modelo_id)
            documentos = REL._documentos_vendidos(env, doc["inicio"], doc["fim"], modelo_id) if detalhes == "vendas" else []
            pode_abrir_fatura = env.acesso.pode("fin.movimento", "read")
        except REL.RelatorioErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse(RELATORIOS, status_code=303)
        modelos = [{"id": m.id, "nome": m.display_name} for m in env["loja.modelo"].search(Filter.TRUE, limit=2000)]
        alertas = len(LOJA.variacoes_abaixo_do_minimo(env))
    parametros = {"inicio": doc["inicio"].isoformat(), "fim": doc["fim"].isoformat(),
                  "modelo": str(modelo_id or "")}

    def alvo(**outros):
        return RELATORIOS + "?" + urlencode({**parametros, **outros})

    def lista_variacoes(classe=""):
        return url_moda("variacoes", doc["inicio"], doc["fim"], modelo_id, classe)

    lista_vendas_url = url_moda("vendas", doc["inicio"], doc["fim"], modelo_id) if pode_abrir_fatura else (
        alvo(detalhes="vendas") + "#documentos-loja"
    )
    classe = classe if classe in ("A", "B", "C") else ""
    linhas = [r for r in doc["linhas"] if not classe or r["classe"] == classe]
    pagina = 50
    offset = max(0, min(offset, ((len(documentos) - 1) // pagina) * pagina)) if documentos else 0
    return render(request, "loja_relatorios.html", ctx, doc=doc, modelos=modelos, modelo=str(modelo_id or ""),
                  base=RELATORIOS, estoque_url=ESTOQUE, variacoes_url=VARIACOES, alertas=alertas, classe=classe,
                  linhas=linhas, alvo=alvo, modo_vendas=detalhes == "vendas", documentos=documentos[offset:offset+pagina],
                  pode_abrir_fatura=pode_abrir_fatura, lista_variacoes=lista_variacoes,
                  lista_vendas_url=lista_vendas_url,
                  anterior=url_with(request, offset=max(offset - pagina, 0)) if offset else None,
                  proxima=url_with(request, offset=offset + pagina) if offset + pagina < len(documentos) else None)
