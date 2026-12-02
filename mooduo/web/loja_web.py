"""Loja de roupas: telas de Modelos, Variações, o painel de estoque, o histórico de compras do cliente e os relatórios.

Modelos e Variações usam as telas genéricas de cadastro (records: lista, formulário, busca com ?f=) com as visões de
``mooduo_loja_roupas/views``. O painel é próprio, como o do Estoque: o saldo é conta sobre os movimentos. A regra de
saldo, de mínimo e de geração das variações fica no serviço do módulo; aqui só se chama. Histórico e relatórios (Fase C)
são consultas de ``mooduo_loja_roupas.relatorios`` e só abrem para quem vê as vendas (``acesso.pode_ver_vendas``).

Só existe com o módulo instalado (guarda de ``carregar_rotas``) e ligado para a empresa ativa: o ramo
"Varejo › Loja de roupas" liga o módulo (``mooduo_core/segmentos.py``, guarda em ``web/guarda_modulos.py``).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from mooduo import clock

from ..addons.mooduo_loja_roupas import relatorios as REL
from ..addons.mooduo_loja_roupas import servico as LOJA
from ..addons.mooduo_loja_roupas import vendas as VEN
from ..addons.mooduo_loja_roupas.acesso import exigir_vendas
from ..orm import Filter
from .records import CONFIG, _aux, bulk_archive, form_create, form_new, form_open, form_save, list_page

router = APIRouter()

BASE = "/loja-roupas"
MODELOS = BASE + "/modelos"
VARIACOES = BASE + "/variacoes"
ESTOQUE = BASE + "/estoque"
CLIENTES = BASE + "/clientes"
RELATORIOS = BASE + "/relatorios"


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
        toast(request, "success", f"{criadas} variação(ões) criada(s)" + (f"; {existentes} já existia(m)." if existentes else "."))
    else:
        toast(request, "info", f"Nenhuma variação nova: as {existentes} combinações da grade já existem.")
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
                        "baixo": v.id in baixos}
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
            empresa = REL.nome_da_empresa(env)
        except REL.RelatorioErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse(CLIENTES, status_code=303)
    return render(request, "loja_cliente_compras.html", ctx, hist=hist, empresa=empresa, clientes_url=CLIENTES,
                  variacoes_url=VARIACOES)


# --------------------------------------------------------------------------- relatórios (Fase C)
@router.get(RELATORIOS, response_class=HTMLResponse)
def relatorios(request: Request, inicio: str = "", fim: str = "", modelo: str = ""):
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
        except REL.RelatorioErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse(RELATORIOS, status_code=303)
        modelos = [{"id": m.id, "nome": m.display_name} for m in env["loja.modelo"].search(Filter.TRUE, limit=2000)]
        alertas = len(LOJA.variacoes_abaixo_do_minimo(env))
    return render(request, "loja_relatorios.html", ctx, doc=doc, modelos=modelos, modelo=str(modelo_id or ""),
                  base=RELATORIOS, estoque_url=ESTOQUE, variacoes_url=VARIACOES, alertas=alertas)


# --------------------------------------------------------------------------- condicional e orçamento (vendas)
CONDICIONAIS = BASE + "/condicionais"
ORCAMENTOS = BASE + "/orcamentos"
FILTROS_CONDICIONAL = [("", "Ativas"), ("vencidas", "Vencidas"), ("hoje", "Vencem hoje"),
                       ("parciais", "Parciais"), ("encerradas", "Encerradas")]
CHAVES_CONDICIONAL = {"": {"ativa", "vencida", "hoje", "parcial"}, "vencidas": {"vencida"}, "hoje": {"hoje"},
                      "parciais": {"parcial"}, "encerradas": {"encerrada"}}
FILTROS_ORCAMENTO = [("", "Todos"), ("rascunho", "Rascunho"), ("enviado", "Enviado"), ("aprovado", "Aprovado"),
                     ("recusado", "Recusado"), ("expirado", "Expirado"), ("convertido", "Convertido")]


def _id(valor) -> uuid.UUID | None:
    """Id vindo de formulário: vazio vira None; código inválido vira aviso, não erro 500."""
    if not valor:
        return None
    try:
        return uuid.UUID(str(valor))
    except ValueError as exc:
        raise LOJA.LojaErro("Escolha de novo: um dos itens veio com código inválido.") from exc


def _data(valor) -> dt.date | None:
    if not valor:
        return None
    try:
        return dt.date.fromisoformat(str(valor))
    except ValueError as exc:
        raise LOJA.LojaErro("Data inválida. Use o calendário.") from exc


def _caixas_abertos(env) -> list[dict]:
    """Caixas de venda com sessão aberta: onde a venda da condicional ou do orçamento pode ser cobrada."""
    from mooduo.addons.mooduo_pos_base import caixa as _C
    from mooduo.addons.mooduo_pos_retail import servico as PDV

    out = []
    for c in env["fin.caixa"].search(Filter.eq("ativo", True), limit=200):
        try:
            if not _C.capacidades(c)["vende"]:
                continue
            PDV.sessao_aberta_do_caixa(env, c.id)
        except ValueError:
            continue
        out.append({"id": str(c.id), "nome": c.display_name})
    return out


def _nomes_clientes(env, ids) -> dict:
    ids = list({i for i in ids if i})
    if not ids:
        return {}
    return {p.id: p.display_name for p in env["core.parceiro"].browse(ids)}


async def _acao_venda(request: Request, fn, ok_destino, ok_msg, erro_destino: str):
    """Roda ``fn(env, form)`` na empresa ativa. Regra violada vira aviso na tela; sucesso segue para ``ok_destino``."""
    env_of, load_context, _render, toast, friendly_error = _web()
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            exigir_vendas(env)
            r = fn(env, form)
    except Exception as exc:  # noqa: BLE001 — regra de negócio vira aviso; o resto passa pela mensagem amigável
        toast(request, "error", str(exc) if isinstance(exc, ValueError) else friendly_error(exc))
        return RedirectResponse(erro_destino, status_code=303)
    toast(request, "success", ok_msg(r) if callable(ok_msg) else ok_msg)
    return RedirectResponse(ok_destino(r) if callable(ok_destino) else ok_destino, status_code=303)


# --------------------------------------------------------------------------- condicional
@router.get(CONDICIONAIS, response_class=HTMLResponse)
def condicionais(request: Request, f: str = "", q: str = ""):
    env_of, load_context, render, _toast, _fe = _web()
    ctx = load_context(request)
    linhas, kpi, contagem, hoje = [], {}, {}, None
    with env_of(ctx) as env:
        exigir_vendas(env)
        if env.company_id:
            VEN.sincronizar_conversoes(env)
            hoje = clock.hoje(env)
            conds = list(env["loja.condicional"].search(Filter.TRUE, limit=2000))
            itens_por: dict = {}
            if conds:
                for it in env["loja.condicional_item"].search(Filter.in_("condicional_id", [c.id for c in conds]),
                                                              limit=20000):
                    itens_por.setdefault(it.condicional_id, []).append(it)
            nomes = _nomes_clientes(env, [c.cliente_id for c in conds])
            termo = q.strip().lower()
            for c in conds:
                itens = itens_por.get(c.id, [])
                est = VEN.estado_condicional(c, itens, hoje)
                abertas = [i for i in itens if i.situacao == "aberta"]
                linha = {"id": str(c.id), "numero": c.numero, "cliente": nomes.get(c.cliente_id, "—"),
                         "saida": c.data_saida, "prazo": c.prazo, "estado": est,
                         "pecas": sum((Decimal(str(i.quantidade)) for i in abertas), Decimal("0")),
                         "valor": sum((Decimal(str(i.preco)) * Decimal(str(i.quantidade)) for i in abertas),
                                      Decimal("0"))}
                for chave, _rot in FILTROS_CONDICIONAL:
                    if est["chave"] in CHAVES_CONDICIONAL[chave]:
                        contagem[chave] = contagem.get(chave, 0) + 1
                if termo and termo not in f"{linha['numero']} {linha['cliente']}".lower():
                    continue
                linhas.append(linha)
            ativas = [l for l in linhas if l["estado"]["chave"] in CHAVES_CONDICIONAL[""]]
            kpi = {"ativas": len(ativas), "pecas": sum((l["pecas"] for l in ativas), Decimal("0")),
                   "vencidas": contagem.get("vencidas", 0), "hoje": contagem.get("hoje", 0),
                   "valor": sum((l["valor"] for l in ativas), Decimal("0"))}
            if f not in CHAVES_CONDICIONAL:
                f = ""
            linhas = [l for l in linhas if l["estado"]["chave"] in CHAVES_CONDICIONAL[f]]
            linhas.sort(key=lambda l: (l["prazo"], l["numero"]))
    return render(request, "loja_condicionais.html", ctx, linhas=linhas, kpi=kpi, f=f, q=q, contagem=contagem,
                  filtros=FILTROS_CONDICIONAL, base=CONDICIONAIS, nova_url=CONDICIONAIS + "/nova", hoje=hoje)


@router.get(CONDICIONAIS + "/nova", response_class=HTMLResponse)
def condicional_nova(request: Request, q: str = ""):
    env_of, load_context, render, toast, _fe = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        exigir_vendas(env)
        if env.company_id is None:
            toast(request, "error", "Escolha a empresa: a condicional é da empresa.")
            return RedirectResponse(CONDICIONAIS, status_code=303)
        hoje = clock.hoje(env)
        clientes = [{"id": str(p.id), "nome": p.display_name}
                    for p in env["core.parceiro"].search(Filter.TRUE, order="nome", limit=2000)]
        variacoes = list(env["loja.variacao"].search(Filter.eq("company_id", env.company_id), limit=5000))
        produtos = {p.id: p for p in env["core.produto"].browse([v.produto_id for v in variacoes])}
        modelos = {m.id: m.nome for m in env["loja.modelo"].browse(list({v.modelo_id for v in variacoes}))}
        livres = VEN.disponiveis(env, [v.produto_id for v in variacoes])
        termos = q.lower().split()
        pecas = []
        for v in variacoes:
            p = produtos.get(v.produto_id)
            if p is None or not p.ativo or livres.get(str(v.produto_id), 0) < 1:
                continue
            texto = f"{p.sku} {modelos.get(v.modelo_id, '')} {v.cor} {v.tamanho}".lower()
            if termos and not all(t in texto for t in termos):
                continue
            pecas.append({"id": str(v.id), "sku": p.sku,
                          "descricao": f"{modelos.get(v.modelo_id, '')} {v.cor} / {v.tamanho}"})
        pecas.sort(key=lambda x: x["sku"])
    return render(request, "loja_condicional_nova.html", ctx, clientes=clientes, pecas=pecas, q=q,
                  prazo_padrao=(hoje + dt.timedelta(days=3)).isoformat(), hoje_iso=hoje.isoformat(),
                  base=CONDICIONAIS)


@router.post(CONDICIONAIS)
async def condicional_criar(request: Request):
    def fn(env, form):
        cond = VEN.criar_condicional(
            env, cliente_id=_id(form.get("cliente_id")), prazo=_data(form.get("prazo")),
            variacao_ids=[_id(v) for v in form.getlist("variacao_ids")], observacao=form.get("observacao"))
        return cond.id

    return await _acao_venda(request, fn, lambda rid: f"{CONDICIONAIS}/{rid}",
                             "Condicional registrada. As peças saíram do disponível para venda.",
                             CONDICIONAIS + "/nova")


@router.get(CONDICIONAIS + "/{rid:uuid}", response_class=HTMLResponse)
def condicional_abrir(request: Request, rid: uuid.UUID):
    env_of, load_context, render, toast, _fe = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        exigir_vendas(env)
        VEN.sincronizar_conversoes(env)
        cond = env["loja.condicional"].browse([rid]) if env.company_id else None
        if not cond:
            toast(request, "error", "Condicional não encontrada nesta empresa.")
            return RedirectResponse(CONDICIONAIS, status_code=303)
        hoje = clock.hoje(env)
        itens = list(env["loja.condicional_item"].search(Filter.eq("condicional_id", cond.id), limit=1000))
        est = VEN.estado_condicional(cond, itens, hoje)
        cliente = _nomes_clientes(env, [cond.cliente_id]).get(cond.cliente_id, "—")
        linhas = [{"id": str(i.id), "descricao": i.descricao, "quantidade": Decimal(str(i.quantidade)),
                   "preco": Decimal(str(i.preco)), "situacao": i.situacao, "venda_id": i.venda_id,
                   "baixa_em": i.baixa_em} for i in itens]
        caixas = _caixas_abertos(env)
        doc = {"id": str(cond.id), "numero": cond.numero, "cliente": cliente, "saida": cond.data_saida,
               "prazo": cond.prazo, "observacao": cond.observacao}
    return render(request, "loja_condicional.html", ctx, c=doc, linhas=linhas, est=est, caixas=caixas,
                  hoje=hoje, base=CONDICIONAIS)


@router.post(CONDICIONAIS + "/{rid:uuid}/devolver")
async def condicional_devolver(request: Request, rid: uuid.UUID):
    def fn(env, form):
        total = bool(form.get("total"))
        ids = None if total else [_id(i) for i in form.getlist("item_ids")]
        return VEN.devolver(env, rid, ids)

    return await _acao_venda(request, fn, f"{CONDICIONAIS}/{rid}",
                             lambda n: f"Devolução registrada: {n} peça(s) voltaram ao disponível para venda.",
                             f"{CONDICIONAIS}/{rid}")


@router.post(CONDICIONAIS + "/{rid:uuid}/converter")
async def condicional_converter(request: Request, rid: uuid.UUID):
    def fn(env, form):
        ids = [_id(i) for i in form.getlist("item_ids")] or None
        return VEN.converter_condicional(env, rid, _id(form.get("caixa_id")), ids)

    return await _acao_venda(
        request, fn, lambda r: f"/pdv/caixa/{r['caixa_id']}",
        lambda r: f"{r['pecas']} peça(s) foram para a venda do caixa. Finalize o pagamento no PDV.",
        f"{CONDICIONAIS}/{rid}")


# --------------------------------------------------------------------------- orçamento
@router.get(ORCAMENTOS, response_class=HTMLResponse)
def orcamentos(request: Request, f: str = "", q: str = ""):
    env_of, load_context, render, _toast, _fe = _web()
    ctx = load_context(request)
    linhas, contagem, hoje = [], {}, None
    with env_of(ctx) as env:
        exigir_vendas(env)
        if env.company_id:
            hoje = clock.hoje(env)
            orcs = list(env["loja.orcamento"].search(Filter.TRUE, limit=2000))
            itens_por: dict = {}
            if orcs:
                for it in env["loja.orcamento_item"].search(Filter.in_("orcamento_id", [o.id for o in orcs]),
                                                            limit=20000):
                    itens_por.setdefault(it.orcamento_id, []).append(it)
            nomes = _nomes_clientes(env, [o.cliente_id for o in orcs])
            termo = q.strip().lower()
            for o in orcs:
                sit = VEN.situacao_orcamento(o, hoje)
                itens = itens_por.get(o.id, [])
                linha = {"id": str(o.id), "numero": o.numero, "cliente": nomes.get(o.cliente_id) or "Sem cliente",
                         "validade": o.validade, "situacao": sit,
                         "total": sum((Decimal(str(i.preco)) * Decimal(str(i.quantidade)) for i in itens), Decimal("0"))}
                contagem[sit] = contagem.get(sit, 0) + 1
                if termo and termo not in f"{linha['numero']} {linha['cliente']}".lower():
                    continue
                if f and sit != f:
                    continue
                linhas.append(linha)
            linhas.sort(key=lambda l: (l["validade"], l["numero"]), reverse=True)
    return render(request, "loja_orcamentos.html", ctx, linhas=linhas, f=f, q=q, contagem=contagem,
                  filtros=FILTROS_ORCAMENTO, base=ORCAMENTOS, nova_url=ORCAMENTOS + "/novo", hoje=hoje)


@router.get(ORCAMENTOS + "/novo", response_class=HTMLResponse)
def orcamento_novo(request: Request, q: str = ""):
    env_of, load_context, render, toast, _fe = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        exigir_vendas(env)
        if env.company_id is None:
            toast(request, "error", "Escolha a empresa: o orçamento é da empresa.")
            return RedirectResponse(ORCAMENTOS, status_code=303)
        hoje = clock.hoje(env)
        clientes = [{"id": str(p.id), "nome": p.display_name}
                    for p in env["core.parceiro"].search(Filter.TRUE, order="nome", limit=2000)]
        variacoes = list(env["loja.variacao"].search(Filter.eq("company_id", env.company_id), limit=5000))
        produtos = {p.id: p for p in env["core.produto"].browse([v.produto_id for v in variacoes])}
        modelos = {m.id: m.nome for m in env["loja.modelo"].browse(list({v.modelo_id for v in variacoes}))}
        termos = q.lower().split()
        pecas = []
        for v in variacoes:
            p = produtos.get(v.produto_id)
            if p is None or not p.ativo:
                continue
            texto = f"{p.sku} {modelos.get(v.modelo_id, '')} {v.cor} {v.tamanho}".lower()
            if termos and not all(t in texto for t in termos):
                continue
            pecas.append({"id": str(v.id), "sku": p.sku,
                          "descricao": f"{modelos.get(v.modelo_id, '')} {v.cor} / {v.tamanho}",
                          "preco": Decimal(str(p.preco_base or 0))})
        pecas.sort(key=lambda x: x["sku"])
    return render(request, "loja_orcamento_novo.html", ctx, clientes=clientes, pecas=pecas, q=q,
                  validade_padrao=(hoje + dt.timedelta(days=7)).isoformat(), hoje_iso=hoje.isoformat(),
                  base=ORCAMENTOS)


@router.post(ORCAMENTOS)
async def orcamento_criar(request: Request):
    def fn(env, form):
        linhas = []
        for v in form.getlist("variacao_ids"):
            vid = _id(v)
            preco = (form.get(f"preco_{vid}") or "").strip().replace(",", ".")
            linhas.append({"variacao_id": vid, "quantidade": 1, "preco": preco})
        orc = VEN.criar_orcamento(env, cliente_id=_id(form.get("cliente_id")), validade=_data(form.get("validade")),
                                  linhas=linhas, observacao=form.get("observacao"))
        return orc.id

    return await _acao_venda(request, fn, lambda rid: f"{ORCAMENTOS}/{rid}",
                             "Orçamento salvo como rascunho. Envie quando estiver pronto.", ORCAMENTOS + "/novo")


@router.get(ORCAMENTOS + "/{rid:uuid}", response_class=HTMLResponse)
def orcamento_abrir(request: Request, rid: uuid.UUID):
    env_of, load_context, render, toast, _fe = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        exigir_vendas(env)
        orc = env["loja.orcamento"].browse([rid]) if env.company_id else None
        if not orc:
            toast(request, "error", "Orçamento não encontrado nesta empresa.")
            return RedirectResponse(ORCAMENTOS, status_code=303)
        hoje = clock.hoje(env)
        itens = list(env["loja.orcamento_item"].search(Filter.eq("orcamento_id", orc.id), limit=1000))
        sit = VEN.situacao_orcamento(orc, hoje)
        cliente = _nomes_clientes(env, [orc.cliente_id]).get(orc.cliente_id) if orc.cliente_id else "Sem cliente"
        linhas = [{"descricao": i.descricao, "quantidade": Decimal(str(i.quantidade)), "preco": Decimal(str(i.preco)),
                   "total": Decimal(str(i.preco)) * Decimal(str(i.quantidade))} for i in itens]
        total = sum((l["total"] for l in linhas), Decimal("0"))
        doc = {"id": str(orc.id), "numero": orc.numero, "cliente": cliente, "validade": orc.validade,
               "situacao": sit, "motivo_recusa": orc.motivo_recusa, "venda_id": orc.venda_id,
               "observacao": orc.observacao}
        caixas = _caixas_abertos(env)
    return render(request, "loja_orcamento.html", ctx, o=doc, linhas=linhas, total=total, caixas=caixas,
                  hoje=hoje, base=ORCAMENTOS)


@router.post(ORCAMENTOS + "/{rid:uuid}/enviar")
async def orcamento_enviar(request: Request, rid: uuid.UUID):
    def fn(env, form):
        VEN.enviar_orcamento(env, rid)

    return await _acao_venda(request, fn, f"{ORCAMENTOS}/{rid}", "Orçamento marcado como enviado.",
                             f"{ORCAMENTOS}/{rid}")


@router.post(ORCAMENTOS + "/{rid:uuid}/aprovar")
async def orcamento_aprovar(request: Request, rid: uuid.UUID):
    def fn(env, form):
        VEN.aprovar_orcamento(env, rid)

    return await _acao_venda(request, fn, f"{ORCAMENTOS}/{rid}", "Orçamento aprovado pela cliente.",
                             f"{ORCAMENTOS}/{rid}")


@router.post(ORCAMENTOS + "/{rid:uuid}/recusar")
async def orcamento_recusar(request: Request, rid: uuid.UUID):
    def fn(env, form):
        VEN.recusar_orcamento(env, rid, form.get("motivo"))

    return await _acao_venda(request, fn, f"{ORCAMENTOS}/{rid}", "Orçamento recusado.", f"{ORCAMENTOS}/{rid}")


@router.post(ORCAMENTOS + "/{rid:uuid}/validade")
async def orcamento_validade(request: Request, rid: uuid.UUID):
    def fn(env, form):
        VEN.definir_validade(env, rid, _data(form.get("validade")))

    return await _acao_venda(request, fn, f"{ORCAMENTOS}/{rid}", "Validade do orçamento atualizada.",
                             f"{ORCAMENTOS}/{rid}")


@router.post(ORCAMENTOS + "/{rid:uuid}/converter")
async def orcamento_converter(request: Request, rid: uuid.UUID):
    def fn(env, form):
        return VEN.converter_orcamento(env, rid, _id(form.get("caixa_id")))

    return await _acao_venda(request, fn, lambda r: f"/pdv/caixa/{r['caixa_id']}",
                             "Peças do orçamento foram para a venda do caixa. Finalize o pagamento no PDV.",
                             f"{ORCAMENTOS}/{rid}")
