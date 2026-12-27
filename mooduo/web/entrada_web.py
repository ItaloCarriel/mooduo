"""Entrada de mercadoria por NF-e: lista das entradas, a nota (itens, fornecedor, opções e confirmação), o item
(vínculo, conversão, preço e dados adicionais), a conferência e as contas a pagar."""

from __future__ import annotations

import os
import uuid
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_entrada import conferencia as C
from ..addons.mooduo_entrada import importacao as I
from ..addons.mooduo_entrada.models import ESTADOS_CONFERENCIA, ESTADOS_NOTA
from ..orm import Filter
from ..orm.custo_entrada_lab import exigir_web
from ..orm.operacoes import modo_lab
from .app import env_of, friendly_error, load_context, plural, render, toast
from .busca import Busca

def _revisao_entrada(request: Request):
    # Evita abrir uma segunda sessão no modo legado.
    if os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") == "1":
        with env_of(load_context(request)) as env:
            if request.method == "GET" and request.scope["route"].path == "/entrada":
                modo_lab(env.conn)  # valida banco de teste antes da exceção de leitura
                return
            exigir_web(env, "entrada.nota")


# Inclui ações registradas dinamicamente e modais, antes de seus handlers:
# até mesmo o GET da nota rascunho pode recalcular e alterar o estoque/custo.
# Só a lista GET, revisada abaixo, pode passar pela fronteira do laboratório.
router = APIRouter(dependencies=[Depends(_revisao_entrada)])
ROTULO_ESTADO = dict(ESTADOS_NOTA)
TONS = {"rascunho": "wait", "confirmada": "ok", "estornada": "err", "cancelada": "muted"}
TONS_CONF = {"aberta": "wait", "conferida": "ok", "devolvida": "err", "estornada": "err", "cancelada": "muted"}


def _historico(n: dict, ctes: list) -> list[dict]:
    """Histórico lateral da entrada: o que já aconteceu com a nota, do mais novo para o mais antigo."""
    out = []
    if n.get("confirmado_em"):
        out.append({"titulo": "Entrada confirmada", "quando": n["confirmado_em"], "tom": "ok",
                    "detalhe": "Estoque, custo, conferência e parcelas gravados."})
    if n.get("estado") in ("estornada", "cancelada"):
        out.append({"titulo": "Entrada estornada" if n["estado"] == "estornada" else "Entrada cancelada",
                    "quando": n.get("confirmado_em") or n.get("criado_em"), "tom": "err", "detalhe": ""})
    if n.get("frete_conferido") and ctes:
        total = sum((c["valor"] for c in ctes), Decimal("0"))
        out.append({"titulo": "Frete do CT-e conferido", "quando": None, "tom": "", "detalhe": f"R$ {total:,.2f}"
                    .replace(",", "X").replace(".", ",").replace("X", ".")})
    if n.get("criado_em"):
        out.append({"titulo": "Entrada aberta a partir da NF-e", "quando": n["criado_em"], "tom": "", "detalhe": ""})
    return out


REGIMES_ROTULO = [("simples", "Simples Nacional"), ("simples_excesso", "Simples Nacional (excesso de sublimite)"),
                  ("normal", "Lucro presumido ou real"), ("mei", "MEI")]


class _RelMeta:
    """O que o campo de busca (many2one) pede ao formulário: se cria na hora e o endereço do cadastro."""

    def rel_meta(self, model: str) -> dict:
        from .records import meta_relacao

        return meta_relacao(model)


def _dec(v, omissao=None):
    try:
        return Decimal(str(v).replace(".", "").replace(",", ".")) if "," in str(v) else Decimal(str(v))
    except (InvalidOperation, ValueError):
        return omissao


def _voltar(request, destino: str):
    return RedirectResponse(destino, status_code=303)


def _erro(request, exc, destino: str):
    toast(request, "error", friendly_error(exc) if not isinstance(exc, (I.EntradaErro, C.ConferenciaErro)) else str(exc))
    return RedirectResponse(destino, status_code=303)


def _nota_ou_none(env, nid):
    nota = env["entrada.nota"].browse([nid])
    return nota or None


# =========================================================================== lista
@router.get("/entrada", response_class=HTMLResponse)
def lista(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        restrita = modo_lab(env.conn)
        if restrita:
            # A busca personalizada deriva seus campos das linhas: nunca entregar
            # linhas ORM brutas, totais/JSON, XML ou campos Studio à camada web.
            campos = ("id", "emissao", "serie", "numero", "emit_nome",
                      "emit_fantasia", "emit_cnpj", "estado", "chave")
            registros = env["entrada.nota"].search(
                Filter.eq("company_id", env.company_id), limit=2000)
            rows = [{k: r.get(k) for k in campos} for r in registros.read()]
        else:
            rows = [dict(n._records[0]) for n in env["entrada.nota"].search(Filter.TRUE, limit=2000)]
    desde, ate = request.query_params.get("desde") or "", request.query_params.get("ate") or ""
    if desde:
        rows = [r for r in rows if r["emissao"] and r["emissao"].date().isoformat() >= desde]
    if ate:
        rows = [r for r in rows if r["emissao"] and r["emissao"].date().isoformat() <= ate]
    filtros = [(f"est_{k}", "Situação", rot, (lambda r, k=k: r["estado"] == k)) for k, rot in ESTADOS_NOTA]
    grupos = [("fornecedor", "Fornecedor", lambda r: r["emit_nome"]), ("estado", "Situação", lambda r: ROTULO_ESTADO.get(r["estado"])),
              ("mes", "Mês de emissão", lambda r: r["emissao"].strftime("%m/%Y") if r["emissao"] else "")]
    busca = Busca(request, rows, textos=lambda r: f"{r['numero']} {r['chave']} {r['emit_nome']} {r['emit_fantasia']} {r['emit_cnpj']}",
                  filtros=filtros, grupos=grupos)

    def linha(r):
        return {"href": None if restrita else f"/entrada/{r['id']}", "muted": r["estado"] in ("cancelada", "estornada"),
                "cells": [r["emissao"], r["serie"], r["numero"], r["emit_nome"], (r.get("totais") or {}).get("nota"),
                          {"text": ROTULO_ESTADO.get(r["estado"], r["estado"]), "badge": TONS.get(r["estado"], "muted")},
                          r["chave"]]}
    from .app import fmt_dt

    def fmt(r):
        l = linha(r)
        l["cells"][0] = fmt_dt(r["emissao"]) if r["emissao"] else ""
        t = (r.get("totais") or {}).get("nota")
        if restrita:
            l["cells"][4] = "Restrito"
        else:
            l["cells"][4] = f"R$ {Decimal(t):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if t else ""
        return l
    cols = [{"label": "Emissão"}, {"label": "Série"}, {"label": "Número"}, {"label": "Fornecedor"},
            {"label": "Total da nota", "num": True}, {"label": "Situação"}, {"label": "Chave de acesso"}]
    rows_ = [fmt(r) for r in busca.rows]
    grupos_ = [(lbl, [fmt(r) for r in rs]) for lbl, rs in busca.groups] if busca.groups else None
    resp = render(request, "studio_list.html", ctx, title="Entradas de NF-e", base_url="/entrada",
                  new_url=None if restrita else "/dfe?aba=nfe",
                  consulta_restrita="Consulta: detalhes, valores e ações em revisão de permissões." if restrita else None,
                  new_label="Dar entrada", columns=cols, rows=rows_, grupos=grupos_, busca=busca,
                  empty_title="Nenhuma entrada ainda.",
                  empty_text=("Nenhuma entrada disponível nesta empresa." if restrita else
                              "Abra uma NF-e em Notas recebidas e use \"Dar entrada\" para importar."), plural=plural)
    if restrita:
        resp.headers["Cache-Control"] = "private, no-store"
    return resp


@router.post("/entrada/iniciar")
async def iniciar(request: Request):
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            nota = I.abrir_de_documento(env, uuid.UUID(form.get("documento_id") or ""))
            nid = nota.id
    except I.NotaJaLancada as exc:
        toast(request, "error", f"{exc} Abrindo a entrada que já existe.")
        return _voltar(request, f"/entrada/{exc.nota.id}")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, "/dfe?aba=nfe")
    return _voltar(request, f"/entrada/{nid}")


# =========================================================================== a nota
def _linhas(env, nota):
    out = []
    for it in env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"):
        r = dict(it._records[0])
        chave, rotulo = I.estado_item(it)
        prod = env["core.produto"].browse([it.produto_id]) if it.produto_id else None
        imp = r.get("impostos") or {}
        _ipi = I._d((imp.get("ipi") or {}).get("valor"))
        _st = I._d((imp.get("icms") or {}).get("st_valor"))
        r["ipi_valor"], r["icms_st_nota"] = _ipi, _st
        r["pis_valor"] = I._d(((imp.get("pis") or {}).get("valor")))
        r["cofins_valor"] = I._d(((imp.get("cofins") or {}).get("valor")))
        # total do item = o que entra no custo: o que a nota cobra, menos os créditos, mais o que a empresa apura
        r["total_item"] = (I._d(r.get("valor_total")) - I._d(r.get("desconto")) + _ipi + _st
                           + I._d(r.get("frete_rateado")) + I._d(r.get("outras_rateado"))
                           - I._d(r.get("icms_credito")) - I._d(r.get("pis_credito")) - I._d(r.get("cofins_credito"))
                           + I._d(r.get("custo_adicional")))
        if r.get("grupo_tributacao_id") and "fiscal.grupo_tributacao" in env:
            g = env["fiscal.grupo_tributacao"].browse([r["grupo_tributacao_id"]])
            r["grupo_nome"] = g.nome if g else ""
        r["credito_pis_cofins"] = I._d(r.get("pis_credito")) + I._d(r.get("cofins_credito"))
        icms = ((r.get("impostos") or {}).get("icms") or {}) if isinstance(r.get("impostos"), dict) else {}
        r["icms_cst"] = icms.get("cst") or ""
        r["aliq_nf"] = I._d(icms.get("aliquota"))
        r["icms_base"] = I._d(icms.get("base"))
        r["icms_destacado"] = I._d(icms.get("valor"))
        r["st_na_nota"] = I._d(icms.get("st_valor"))
        if prod is not None and prod:
            cst, aliq = getattr(prod, "icms_cst_csosn", None), str(getattr(prod, "icms_aliquota", "") or "").strip().upper()
            if I.produto_tributado_no_estado(prod):
                r["tributacao"] = f"Tributado ({cst} · {aliq}%)"
            elif aliq in ("FF", "II", "NN"):
                r["tributacao"] = {"FF": "Substituição tributária", "II": "Isento", "NN": "Não tributado"}[aliq]
            else:
                r["tributacao"] = "Sem tributação no cadastro"
        else:
            r["tributacao"] = "Produto sem vínculo"
        if not r.get("grupo_tributacao_id"):
            r["tributacao"] = "Sem imposto cadastrado (NCM/CEST)"
        r.update(estado_chave=chave, estado_rotulo=rotulo, produto_nome=prod.display_name if prod else "", produto_codigo=(getattr(prod, "codigo_interno", None) or prod.sku) if prod else "",
                 dif_varejo=(it.varejo_sugerido - it.varejo_atual) if it.varejo_sugerido is not None and it.varejo_atual is not None else None,
                 dif_atacado=(it.atacado_sugerido - it.atacado_atual) if it.atacado_sugerido is not None and it.atacado_atual is not None else None)
        out.append(r)
    return out


@router.get("/entrada/{nid}", response_class=HTMLResponse)
def nota(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        n = _nota_ou_none(env, nid)
        if n is None:
            toast(request, "error", "Entrada não encontrada.")
            return _voltar(request, "/entrada")
        if n.estado == "rascunho":
            I.aplicar_cfop(env, n)
            I.garantir_ponto(env, n)
            n = env["entrada.nota"].browse([n.id])
            if any(i.calculo is None for i in env["entrada.item"].search(Filter.eq("nota_id", n.id), limit=2000)):
                I.recalcular_nota(env, n)                        # nota aberta antes do cálculo ser guardado
        dados = dict(n._records[0])
        itens = _linhas(env, n)
        faltas = I.pendencias(env, n) if n.estado == "rascunho" else []
        forn = env["core.parceiro"].browse([n.fornecedor_id]) if n.fornecedor_id else None
        forn_nome = forn.display_name if forn else None
        pontos = [(str(p.id), p.nome) for p in env["estoque.ponto"].search(Filter.eq("ativo", True))]
        conf = env["entrada.conferencia"].search(Filter.eq("nota_id", n.id), limit=1)
        conf_d = dict(conf._records[0]) if conf else None
        conf_itens = C.itens(env, conf) if conf else []
        parcelas = [dict(p._records[0]) for p in env["entrada.parcela"].search(Filter.eq("nota_id", n.id), order="vencimento, numero")]
        sem_produto = sum(1 for i in itens if not i["produto_id"])
        ctes = I.ctes_da_nota(env, n)
        _emp = env["core.company"].browse([env.company_id]) if env.company_id else None
        uf_empresa = getattr(_emp, "uf", "") or ""
        aliq_interna = I._aliquota_interna(env, uf_empresa)
        regime_empresa = dict(REGIMES_ROTULO).get(getattr(_emp, "regime_tributario", ""), "")
        from mooduo.addons.mooduo_settings.justificativa import pede_justificativa

        exige_justificativa = pede_justificativa(env, "entrada.exigir_justificativa", "financeiro.exigir_justificativa")
    item_auto = None
    if (request.query_params.get("item") or "").isdigit():
        item_auto = f"/entrada/{nid}/item/{int(request.query_params['item'])}"
        q = (request.query_params.get("q") or "").strip()
        if q:
            from urllib.parse import quote
            item_auto += f"?q={quote(q)}"
    return render(request, "entrada_nota.html", ctx, n=dados, itens=itens, faltas=faltas, forn_nome=forn_nome, pontos=pontos,
                  conf=conf_d, conf_itens=conf_itens, parcelas=parcelas, sem_produto=sem_produto, item_auto=item_auto,
                  rotulo_estado=ROTULO_ESTADO, tom=TONS.get(dados["estado"], "muted"), tons_conf=TONS_CONF,
                  rotulo_conf=dict(ESTADOS_CONFERENCIA), plural=plural, ctes=ctes, rel_r=_RelMeta(), historico=_historico(dados, ctes), conferencia_ativa=I.conferencia_habilitada(env),
                  uf_empresa=uf_empresa, aliq_interna=aliq_interna, regime_empresa=regime_empresa,
                  exige_justificativa=exige_justificativa)


@router.post("/entrada/{nid}/frete-cte")
async def frete_cte(request: Request, nid: uuid.UUID):
    """NF-e com CT-e: leva o valor do frete para o rateio, ou confirma que não há frete."""
    ctx = load_context(request)
    f = await request.form()
    acao = "sem_frete" if f.get("acao") == "sem_frete" else "usar"
    try:
        with env_of(ctx) as env:
            I.indicar_frete_cte(env, _nota_ou_none(env, nid), acao)
        toast(request, "success", "Frete confirmado: sem frete a ratear." if acao == "sem_frete"
              else "Frete do CT-e indicado e rateado entre os itens.")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/opcoes")
async def opcoes(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    f = await request.form()
    txt = lambda k: (f.get(k) or "").strip() or None  # noqa: E731
    # só entra o que veio no formulário: o responsável do cabeçalho manda só o próprio campo, e os campos que
    # saíram da tela (CFOP, natureza, ponto de estoque, conta a pagar) não são apagados
    vals = {k: txt(k) for k in ("cfop_entrada", "natureza_entrada", "tipo_nota", "forma_pgto_sped", "responsavel", "tipo_conta",
                                "grupo_despesa", "subgrupo_despesa", "data_entrega") if k in f}
    try:
        if f.get("ponto_id"):
            vals["ponto_id"] = uuid.UUID(f["ponto_id"])
        if "responsavel_id" in f:
            vals["responsavel_id"] = uuid.UUID(f["responsavel_id"]) if f.get("responsavel_id") else None
            vals.pop("responsavel", None)
    except ValueError:                                    # identificador torto no formulário: erro claro, não 500
        return _erro(request, I.EntradaErro("Escolha o ponto de estoque e o responsável na lista."), f"/entrada/{nid}")
    if f.get("_completo"):
        vals.update({
            "rateio_frete_modo": f.get("rateio_frete_modo") or "valor", "rateio_frete": _dec(f.get("rateio_frete"), Decimal("0")),
            "rateio_outras_modo": f.get("rateio_outras_modo") or "valor", "rateio_outras": _dec(f.get("rateio_outras"), Decimal("0")),
            "atualizar_cadastro": bool(f.get("atualizar_cadastro")), "atualizar_ncm": bool(f.get("atualizar_ncm")),
            "atualizar_cest": bool(f.get("atualizar_cest")), "atualizar_precos": bool(f.get("atualizar_precos")),
            "fatura_adiada": bool(f.get("fatura_adiada"))})
    try:
        with env_of(ctx) as env:
            I.configurar(env, _nota_ou_none(env, nid), **vals)
        toast(request, "success", "Opções salvas. Custos e preços foram recalculados.")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/confirmar")
def confirmar(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            nota = I.confirmar(env, _nota_ou_none(env, nid))
            adiada = bool(nota.fatura_adiada)
        if adiada:
            msg = "Entrada confirmada. O pedido de compra foi gerado. A fatura do fornecedor ficou para depois."
        else:
            msg = "Entrada confirmada. O pedido de compra foi gerado e a fatura do fornecedor foi lançada."
        toast(request, "success", msg)
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/estornar")
async def estornar(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    form = await request.form()
    texto = str(form.get("justificativa") or "")
    try:
        with env_of(ctx) as env:
            I.estornar(env, _nota_ou_none(env, nid), justificativa=texto)
        toast(request, "success", "Entrada estornada: o estoque voltou, as parcelas abertas foram canceladas e a chave está liberada.")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/fatura")
def fatura(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            ps = I.gerar_fatura_adiada(env, _nota_ou_none(env, nid))
        toast(request, "success", f"Fatura gerada: {plural(len(ps), 'parcela', 'parcelas')}.")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/produtos/cadastrar-todos")
def produtos_cadastrar_todos(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            r = I.cadastrar_todos_os_produtos(env, _nota_ou_none(env, nid))
        partes = []
        if r["criados"]:
            partes.append(plural(r["criados"], "produto cadastrado", "produtos cadastrados"))
        if r["vinculados"]:
            partes.append(plural(r["vinculados"], "item vinculado a produto existente", "itens vinculados a produtos existentes"))
        msg = " · ".join(partes) or "Nenhum item sem produto."
        if r["erros"]:
            msg += " Com problema: " + " ".join(r["erros"])
        toast(request, "error" if r["erros"] else "success", msg)
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/precos/formar-todos")
def precos_formar_todos(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            r = I.formar_precos_todos(env, _nota_ou_none(env, nid))
        msg = plural(r["formados"], "preço formado", "preços formados") + " pela margem padrão da empresa."
        if r["pulados"]:
            msg += f" {r['pulados']} item(ns) sem produto ou sem custo ficaram de fora."
        toast(request, "success", msg)
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/fornecedor/cadastrar")
def fornecedor_cadastrar(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            I.criar_fornecedor(env, _nota_ou_none(env, nid))
        toast(request, "success", "Fornecedor cadastrado e vinculado à nota.")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/fornecedor/vincular")
async def fornecedor_vincular(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    f = await request.form()
    try:
        with env_of(ctx) as env:
            I.vincular_fornecedor(env, _nota_ou_none(env, nid), uuid.UUID(f.get("parceiro_id") or ""))
        toast(request, "success", "Fornecedor vinculado. Os itens sem produto foram procurados de novo.")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


# =========================================================================== o item
def _item(env, nid, n):
    nota_ = _nota_ou_none(env, nid)
    it = env["entrada.item"].search(Filter.and_(Filter.eq("nota_id", nid), Filter.eq("n", n)), limit=1) if nota_ else None
    return nota_, (it or None)


@router.get("/entrada/{nid}/item/{n}", response_class=HTMLResponse)
def item(request: Request, nid: uuid.UUID, n: int):
    ctx = load_context(request)
    q = (request.query_params.get("q") or "").strip()
    with env_of(ctx) as env:
        nota_, it = _item(env, nid, n)
        if it is None:
            toast(request, "error", "Item não encontrado.")
            return _voltar(request, f"/entrada/{nid}")
        d = dict(it._records[0])
        chave, rotulo = I.estado_item(it)
        prod = env["core.produto"].browse([it.produto_id]) if it.produto_id else None
        achados = []
        if q and not prod:
            achados = [(str(p.id), p.display_name, p.preco_base) for p in env["core.produto"].search(Filter.or_(
                Filter.ilike("nome", q), Filter.ilike("sku", q), Filter.ilike("gtin", q)), limit=15)]
        nota_d = dict(nota_._records[0])
        saldo = I.saldo(env, it.produto_id, nota_.ponto_id) if prod else None
    return render(request, "entrada_item.html", ctx, n=nota_d, it=d, estado=(chave, rotulo),
                  produto=(prod.display_name if prod else None), achados=achados, q=q, saldo=saldo,
                  editavel=nota_d["estado"] == "rascunho", fragment=request.query_params.get("modal") == "1")


def _destino_item(nid, n, f) -> str:
    return f"/entrada/{nid}" if (f.get("_volta") or "") == "nota" else f"/entrada/{nid}?item={n}"


def _pequena(template: str):
    def rota(request: Request, nid: uuid.UUID, n: int):
        ctx = load_context(request)
        with env_of(ctx) as env:
            nota_, it = _item(env, nid, n)
            if it is None:
                return HTMLResponse("Item não encontrado.", status_code=404)
            d = dict(it._records[0])
            nota_d = dict(nota_._records[0])
            prod = env["core.produto"].browse([it.produto_id]) if it.produto_id else None
            produto = prod.display_name if prod else None
        return render(request, template, ctx, n=nota_d, it=d, produto=produto, editavel=nota_d["estado"] == "rascunho",
                      volta=request.query_params.get("volta") or "item", fragment=True)
    return rota


router.add_api_route("/entrada/{nid}/item/{n}/converter", _pequena("entrada_conv.html"), methods=["GET"], response_class=HTMLResponse)


@router.get("/entrada/{nid}/item/{n}/preco", response_class=HTMLResponse)
def preco_form(request: Request, nid: uuid.UUID, n: int):
    ctx = load_context(request)
    with env_of(ctx) as env:
        nota_, it = _item(env, nid, n)
        if it is None:
            return HTMLResponse("Item não encontrado.", status_code=404)
        d = dict(it._records[0])
        nota_d = dict(nota_._records[0])
        prod = env["core.produto"].browse([it.produto_id]) if it.produto_id else None
        formacao = I.formacao_preco(env, it)
    return render(request, "entrada_preco.html", ctx, n=nota_d, it=d, produto=prod.display_name if prod else None,
                  formacao=formacao, editavel=nota_d["estado"] == "rascunho",
                  volta=request.query_params.get("volta") or "item", fragment=True)


def _acao_item(nid, n, fn, ok: str):
    async def handler(request: Request):
        ctx = load_context(request)
        f = await request.form()
        try:
            with env_of(ctx) as env:
                nota_, it = _item(env, nid, n)
                fn(env, nota_, it, f)
            toast(request, "success", ok)
        except Exception as exc:  # noqa: BLE001
            return _erro(request, exc, _destino_item(nid, n, f))
        return _voltar(request, _destino_item(nid, n, f))
    return handler


def _registrar_acoes():
    acoes = {
        "vincular": (lambda env, nota_, it, f: I.vincular_produto(env, nota_, it, uuid.UUID(f["produto_id"])), "Produto vinculado."),
        "desvincular": (lambda env, nota_, it, f: I.desfazer_vinculo(env, nota_, it), "Vínculo desfeito."),
        "cadastrar": (lambda env, nota_, it, f: I.cadastrar_produto_do_item(env, nota_, it, sku=(f.get("sku") or "").strip() or None),
                      "Produto cadastrado a partir do item e vinculado."),
        "converter": (lambda env, nota_, it, f: I.converter_unidade(env, nota_, it, qtd_embalagem=_dec(f.get("qtd_embalagem"))),
                      "Conversão aplicada: quantidade e custo recalculados."),
        "preco": (lambda env, nota_, it, f: I.formar_preco(
            env, nota_, it, margem_varejo=f.get("margem_varejo"), varejo=f.get("varejo"),
            ancora_varejo=f.get("ancora_varejo"), margem_atacado=f.get("margem_atacado"),
            atacado=f.get("atacado"), ancora_atacado=f.get("ancora_atacado")),
            "Preço formado. Na confirmação, ele entra no produto se “atualizar custo e preço” estiver marcado."),
        "dados": (lambda env, nota_, it, f: I.editar_item(
            env, nota_, it, cfop_entrada=f.get("cfop_entrada"), gtin=f.get("gtin"), ncm=f.get("ncm"), cest=f.get("cest")),
            "Dados do item salvos."),
        "adicionais": (lambda env, nota_, it, f: I.informar_adicionais(
            env, nota_, it, **{k: (f.get(k) or "").strip() for k in ("lote", "fabricacao", "validade", "anvisa", "anp", "glp")}),
            "Dados adicionais salvos."),
    }
    for nome, (fn, ok) in acoes.items():
        async def h(request: Request, nid: uuid.UUID, n: int, _fn=fn, _ok=ok):
            return await _acao_item(nid, n, _fn, _ok)(request)
        router.add_api_route(f"/entrada/{{nid}}/item/{{n}}/{nome}", h, methods=["POST"])


_registrar_acoes()


# =========================================================================== conferência
@router.get("/entrada/{nid}/conferencia", response_class=HTMLResponse)
def conferencia(request: Request, nid: uuid.UUID):
    return _voltar(request, f"/entrada/{nid}#conferencia")


@router.post("/entrada/{nid}/conferencia/contar")
async def conferencia_contar(request: Request, nid: uuid.UUID):
    ctx = load_context(request)
    f = await request.form()
    try:
        with env_of(ctx) as env:
            conf = env["entrada.conferencia"].search(Filter.eq("nota_id", nid), limit=1)
            contagens = {uuid.UUID(k[2:]): v for k, v in f.items() if k.startswith("c_") and str(v).strip() != ""}
            C.registrar_contagem(env, conf, contagens, responsavel=(f.get("responsavel") or "").strip() or None)
        toast(request, "success", "Contagem salva.")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


@router.post("/entrada/{nid}/conferencia/{acao}")
def conferencia_acao(request: Request, nid: uuid.UUID, acao: str):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            conf = env["entrada.conferencia"].search(Filter.eq("nota_id", nid), limit=1)
            if acao == "devolver":
                C.devolver(env, conf)
            elif acao == "cancelar":
                C.cancelar(env, conf)
            else:
                raise C.ConferenciaErro("Ação desconhecida.")
        toast(request, "success", "Conferência devolvida." if acao == "devolver" else "Conferência cancelada.")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, f"/entrada/{nid}")
    return _voltar(request, f"/entrada/{nid}")


# =========================================================================== conferências e contas a pagar (consultas)
@router.get("/entrada/conferencias/lista", response_class=HTMLResponse)
def conferencias(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        rows = [dict(c._records[0]) for c in env["entrada.conferencia"].search(Filter.TRUE, limit=2000)]
    filtros = [(f"est_{k}", "Situação", rot, (lambda r, k=k: r["estado"] == k)) for k, rot in ESTADOS_CONFERENCIA]
    busca = Busca(request, rows, textos=lambda r: f"{r['numero']} {r['chave']} {r['fornecedor_nome']} {r['responsavel']}",
                  filtros=filtros, grupos=[("estado", "Situação", lambda r: dict(ESTADOS_CONFERENCIA).get(r["estado"]))])
    from .app import fmt_dt

    def linha(r):
        return {"href": f"/entrada/{r['nota_id']}", "cells": [fmt_dt(r["criado_em"]), r["numero"], r["fornecedor_nome"], r["responsavel"],
                {"text": dict(ESTADOS_CONFERENCIA)[r["estado"]], "badge": TONS_CONF.get(r["estado"], "muted")}, r["chave"]]}
    return render(request, "studio_list.html", ctx, title="Conferências", base_url="/entrada/conferencias/lista",
                  new_url="/dfe?aba=nfe", new_label="Dar entrada",
                  columns=[{"label": "Criada em"}, {"label": "Número"}, {"label": "Fornecedor"}, {"label": "Responsável"},
                           {"label": "Situação"}, {"label": "Chave"}],
                  rows=[linha(r) for r in busca.rows],
                  grupos=[(l, [linha(r) for r in rs]) for l, rs in busca.groups] if busca.groups else None, busca=busca,
                  empty_title="Nenhuma conferência ainda.", empty_text="A conferência nasce quando a entrada é confirmada.",
                  plural=plural)


@router.get("/entrada/parcelas/lista", response_class=HTMLResponse)
def parcelas(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        rows = [dict(p._records[0]) for p in env["entrada.parcela"].search(Filter.TRUE, limit=5000)]
        nomes = {p.id: p.display_name for p in env["core.parceiro"].browse(list({r["fornecedor_id"] for r in rows if r["fornecedor_id"]}))}
    estados = {"aberta": "Aberta", "paga": "Paga", "cancelada": "Cancelada"}
    from .app import fmt_dt
    busca = Busca(request, rows, textos=lambda r: f"{r['chave']} {r['numero']} {nomes.get(r['fornecedor_id'], '')}",
                  filtros=[(f"s_{k}", "Situação", v, (lambda r, k=k: r["situacao"] == k)) for k, v in estados.items()],
                  grupos=[("fornecedor", "Fornecedor", lambda r: nomes.get(r["fornecedor_id"])), ("situacao", "Situação", lambda r: estados[r["situacao"]])])

    def linha(r):
        v = f"R$ {Decimal(r['valor']):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return {"href": f"/entrada/{r['nota_id']}" if r["nota_id"] else "#", "muted": r["situacao"] == "cancelada",
                "cells": [fmt_dt(r["vencimento"]) if r["vencimento"] else "", r["numero"], nomes.get(r["fornecedor_id"], ""), v, r["grupo_despesa"],
                          {"text": estados[r["situacao"]], "badge": {"aberta": "wait", "paga": "ok", "cancelada": "muted"}[r["situacao"]]}, r["chave"]]}
    return render(request, "studio_list.html", ctx, title="Contas a pagar", base_url="/entrada/parcelas/lista",
                  new_url="/dfe?aba=nfe", new_label="Dar entrada",
                  columns=[{"label": "Vencimento"}, {"label": "Parcela"}, {"label": "Fornecedor"}, {"label": "Valor", "num": True},
                           {"label": "Grupo de despesa"}, {"label": "Situação"}, {"label": "Chave"}],
                  rows=[linha(r) for r in busca.rows],
                  grupos=[(l, [linha(r) for r in rs]) for l, rs in busca.groups] if busca.groups else None, busca=busca,
                  empty_title="Nenhuma parcela ainda.", empty_text="As parcelas vêm das duplicatas do XML ao confirmar a entrada.",
                  plural=plural)
