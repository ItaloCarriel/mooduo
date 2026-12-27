"""Entrada reutilizável dos módulos com lista e links para o mesmo recorte."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from importlib import import_module
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from .. import clock
from ..addons.mooduo_entregas import painel as painel_entregas
from ..addons.mooduo_service import painel as painel_servicos
from ..orm import Filter
from ..orm import fields as F
from ..orm.operacoes import modo_lab
from . import painel_lista_origem as origem_lista

router = APIRouter()


@dataclass(frozen=True)
class Config:
    modelo: str
    app: str
    titulo: str
    base: str
    rota: str
    data: str
    situacao: str
    relacao: str
    rotulo_relacao: str
    dados: str
    padrao: str = "mes"


CONFIGS = {
    c.modelo: c for c in (
        Config("core.produto", "catalogo", "Produtos", "/produtos", "/produtos/painel",
               "local_created_at", "ativo", "categoria_id", "Categoria", "painel_produtos_dados", "todos"),
        Config("venda.pedido", "vendas", "Vendas", "/vendas", "/vendas/painel",
               "data", "estado", "vendedor_id", "Vendedor", "painel_comercial_dados"),
        Config("compra.pedido", "compras", "Compras", "/compras", "/compras/painel",
               "data", "estado", "comprador_id", "Comprador", "painel_comercial_dados"),
        Config("loc.contrato", "locacao", "Locação", "/locacao/contratos", "/locacao/painel",
               "inicio", "estado", "cliente_id", "Cliente", "painel_locacao_dados"),
    )
}
ROTA_POR_MODELO = {m: c.rota for m, c in CONFIGS.items()}
COMERCIAIS = {"venda.pedido", "compra.pedido"}
CAMADAS = (("operacional", "Operacional"), ("gerencial", "Gerencial"), ("estrategica", "Estratégica"))
PERIODOS = (("hoje", "Hoje"), ("semana", "Últimos 7 dias"), ("mes", "Este mês"),
            ("30d", "Últimos 30 dias"), ("todos", "Todo o período"))
PARAMS = ("dp", "dp_periodo", "dp_de", "dp_ate", "dp_estado", "dp_responsavel", "dp_dia", "dp_metrica", "dp_vazio",
          "dp_produto", "dp_categoria", "dp_fornecedor", "dp_camada", "dp_meta",
          *painel_servicos.PARAMS, *origem_lista.PARAMS, *painel_entregas.PARAMS)


def situacoes(env, c):
    fld = env[c.modelo]._fields.get(c.situacao)
    if c.situacao == "ativo":
        return (("ativo", "Ativos"), ("inativo", "Inativos"))
    return tuple(fld.selection) if isinstance(fld, F.Selection) else ()


def _dia(s):
    try:
        if isinstance(s, date) and not isinstance(s, datetime):
            return s
        return date.fromisoformat(str(s)) if len(str(s)) == 10 else None
    except ValueError:
        return None


def _id(s):
    if s == "sem":
        return s
    try:
        return str(UUID(str(s))) if s else ""
    except (ValueError, TypeError):
        return ""


def _uuid(s):
    v = _id(s)
    return UUID(v) if v and v != "sem" else None


def _meta(s):
    try:
        v = Decimal(str(s or "0").replace(",", "."))
    except InvalidOperation:
        return None
    return v if v.is_finite() and 0 < v <= 10**12 else None


@dataclass(frozen=True)
class Recorte:
    periodo: str
    de: date | None
    ate: date | None
    estado: str = ""
    responsavel: str = ""
    dia: date | None = None
    metrica: str = ""
    vazio: bool = False
    produto: UUID | None = None
    categoria: UUID | None = None
    fornecedor: UUID | None = None
    camada: str = ""
    meta: Decimal | None = None

    def params(self):
        return {k: str(v) for k, v in {
            "dp": "1", "dp_periodo": self.periodo, "dp_de": self.de, "dp_ate": self.ate,
            "dp_estado": self.estado, "dp_responsavel": self.responsavel, "dp_dia": self.dia,
            "dp_metrica": self.metrica, "dp_vazio": "1" if self.vazio else "",
            "dp_produto": self.produto, "dp_categoria": self.categoria,
            "dp_fornecedor": self.fornecedor, "dp_camada": self.camada, "dp_meta": self.meta,
        }.items() if v}


def ler(env, c: Config, p, *, lista=False):
    today = clock.hoje(env)
    prefixo = "dp_" if lista else ""
    periodo = p.get(prefixo + "periodo") or c.padrao
    if periodo not in dict(PERIODOS):
        periodo = c.padrao
    de, ate = {
        "hoje": (today, today), "semana": (today - timedelta(days=6), today),
        "mes": (today.replace(day=1), (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)),
        "30d": (today - timedelta(days=29), today), "todos": (None, None),
    }[periodo]
    if lista or c.modelo in COMERCIAIS:
        de, ate = _dia(p.get(prefixo + "de")) or de, _dia(p.get(prefixo + "ate")) or ate
    if de and ate and de > ate and not lista:
        raise HTTPException(400, "A data inicial deve ser anterior ou igual à final.")
    estado = p.get(prefixo + "estado") or ""
    if estado not in dict(situacoes(env, c)):
        estado = ""
    filtro = Recorte(periodo, de, ate, estado, _id(p.get(prefixo + "responsavel")),
                     _dia(p.get("dp_dia")) if lista else None, p.get("dp_metrica", "") if lista else "",
                     lista and p.get("dp_vazio") == "1")
    if c.modelo not in COMERCIAIS:
        return filtro
    camada = p.get(prefixo + "camada")
    return replace(filtro, produto=_uuid(p.get(prefixo + "produto")), categoria=_uuid(p.get(prefixo + "categoria")),
                   fornecedor=_uuid(p.get(prefixo + "fornecedor")) if c.modelo == "compra.pedido" else None,
                   camada=camada if camada in dict(CAMADAS) else "gerencial",
                   meta=_meta(p.get(prefixo + "meta")))


def _limite(env, c, dia):
    fld = env[c.modelo]._fields[c.data]
    return datetime.combine(dia, time.min, tzinfo=clock.fuso(env)) if isinstance(fld, F.Datetime) else dia


def dominio(env, c, recorte):
    m = env[c.modelo]
    if recorte.vazio:
        return Filter.in_("id", [])
    lista = []
    if c.data in m._fields:
        de, ate = recorte.de, recorte.ate
        if recorte.dia:
            de, ate = max(de or recorte.dia, recorte.dia), min(ate or recorte.dia, recorte.dia)
        if de:
            lista.append(Filter.ge(c.data, _limite(env, c, de)))
        if ate:
            if ate == date.max:
                ate = date.max - timedelta(days=1)
            lista.append(Filter.lt(c.data, _limite(env, c, ate + timedelta(days=1))))
    if recorte.estado:
        valor = (recorte.estado == "ativo") if c.situacao == "ativo" else recorte.estado
        lista.append(Filter.eq(c.situacao, valor))
    if recorte.responsavel and c.relacao in m._fields:
        lista.append(Filter.is_null(c.relacao) if recorte.responsavel == "sem" else
                     Filter.eq(c.relacao, UUID(recorte.responsavel)))
    if recorte.metrica == "sem_preco" and c.modelo == "core.produto":
        lista.append(Filter.or_(Filter.is_null("preco_base"), Filter.le("preco_base", 0)))
    dom = Filter.and_(*lista)
    if c.modelo in COMERCIAIS:
        from .painel_comercial_executivo import dominio_comercial

        return dominio_comercial(env, c.modelo, dom, recorte)
    return dom


def _alvo(c, recorte, *, estado="", dia=None, responsavel="", metrica="", visao="list",
          produto=None, categoria=None, fornecedor=None, ate=None):
    produto, categoria, fornecedor = _uuid(produto), _uuid(categoria), _uuid(fornecedor)
    responsavel = _id(responsavel)
    conflito = ((estado and recorte.estado and estado != recorte.estado) or
                (responsavel and recorte.responsavel and responsavel != recorte.responsavel) or
                any(p and s and p != s for p, s in ((produto, recorte.produto), (categoria, recorte.categoria),
                                                     (fornecedor, recorte.fornecedor))))
    mod = replace(recorte, estado=estado or recorte.estado, responsavel=responsavel or recorte.responsavel,
                  dia=_dia(dia) or recorte.dia, metrica=metrica, vazio=bool(conflito),
                  produto=produto or recorte.produto, categoria=categoria or recorte.categoria,
                  fornecedor=fornecedor or recorte.fornecedor, ate=_dia(ate) or recorte.ate)
    return c.base + "?" + urlencode({"view": visao, "pd": "1", **mod.params()})


def _exigir_recorte_comercial(env, model, p):
    if model in COMERCIAIS and p.get("dp") == "1":
        from .painel_comercial_executivo import exigir_painel_executivo

        exigir_painel_executivo(env)


def filtro_lista(env, model, p):
    _exigir_recorte_comercial(env, model, p)
    if model == "ped.carrinho":
        return painel_entregas.dominio(env, p)
    if origem_lista.origem(model, p):
        return origem_lista.filtro_lista(env, model, p)
    if p.get("dp_svc") == "1" and model in ("svc.ordem", "svc.agendamento"):
        return painel_servicos.filtro_lista(env, model, p)
    cfg = CONFIGS.get(model)
    if not cfg or p.get("dp") != "1":
        return Filter.TRUE
    return dominio(env, cfg, ler(env, cfg, p, lista=True))


def facet_lista(env, model, p):
    _exigir_recorte_comercial(env, model, p)
    if model == "ped.carrinho":
        return painel_entregas.rotulo_filtro(env, p)
    if origem_lista.origem(model, p):
        return origem_lista.facet_lista(model, p)
    if p.get("dp_svc") == "1" and model in ("svc.ordem", "svc.agendamento"):
        de, ate = _dia(p.get("dp_svc_de")), _dia(p.get("dp_svc_ate"))
        return f"Painel · {de:%d/%m/%Y} a {ate:%d/%m/%Y}" if de and ate else "Painel"
    c = CONFIGS.get(model)
    if not c or p.get("dp") != "1":
        return None
    f = ler(env, c, p, lista=True)
    parts = ["Painel"]
    if f.dia:
        parts.append(f.dia.strftime("%d/%m/%Y"))
    elif f.periodo != "todos":
        parts.append(dict(PERIODOS)[f.periodo])
    if f.estado:
        parts.append(dict(situacoes(env, c))[f.estado])
    if f.responsavel:
        parts.append("Sem " + c.rotulo_relacao.lower() if f.responsavel == "sem" else c.rotulo_relacao + " selecionado")
    if f.metrica == "sem_preco":
        parts.append("Sem preço")
    if f.produto:
        parts.append("Produto selecionado")
    if f.categoria:
        parts.append("Categoria selecionada")
    if f.fornecedor:
        parts.append("Fornecedor selecionado")
    if f.metrica == "ativos":
        parts.append("Confirmados e faturados")
    if f.metrica == "com_cmv":
        parts.append("Com CMV lançado")
    if f.metrica == "prazo_baixa":
        parts.append("Com baixa realizada")
    if f.metrica == "cobertura":
        parts.append("Com saída de estoque")
    if f.metrica == "recebimento_pendente":
        parts.append("Com recebimento pendente")
    if f.vazio:
        parts.append("Sem correspondência")
    return " · ".join(parts)


def _opcoes_relacao(env, c, atual):
    fld = env[c.modelo]._fields.get(c.relacao)
    if not isinstance(fld, F.Many2one) or fld.comodel not in env:
        return []
    from ..orm import AccessError

    try:
        M = env[fld.comodel]
        cond = Filter.TRUE
        if c.relacao in ("vendedor_id", "comprador_id"):
            papel = "eh_vendedor" if c.relacao == "vendedor_id" else "eh_comprador"
            cond = Filter.eq(papel, True)
        elif c.relacao == "cliente_id" and "eh_cliente" in M._fields:
            cond = Filter.eq("eh_cliente", True)
        opcoes = [(str(row.id), str(row.display_name)) for row in M.search(cond, limit=250)]
        if atual and atual != "sem" and atual not in dict(opcoes):
            row = M.browse([UUID(atual)])
            if row:
                opcoes.append((atual, str(row.display_name)))
    except AccessError:
        return []
    return [("", "Todos"), ("sem", "Sem " + c.rotulo_relacao.lower()), *opcoes]


def _opcoes_comerciais(env, nome, filtro, escolhido):
    from ..orm import AccessError

    if nome not in env or not env.acesso.pode(nome, "read"):
        return []
    try:
        m = env[nome]
        registros = {r.id: str(r.display_name) for r in m.search(filtro, limit=250)}
        if escolhido and escolhido not in registros:
            reg = m.search(Filter.and_(filtro, Filter.eq("id", escolhido)), limit=1)
            if reg:
                registros[escolhido] = str(reg[0].display_name)
        return [("", "Todos"), *((str(k), v) for k, v in registros.items())]
    except AccessError:
        return []


def _filtros_comerciais(env, c, f, params):
    itens = [
        {"nome": "camada", "rotulo": "Visão", "valor": f.camada, "opcoes": CAMADAS},
        {"nome": "de", "rotulo": "De", "valor": _dia(params.get("de")) or "", "tipo": "date"},
        {"nome": "ate", "rotulo": "Até", "valor": _dia(params.get("ate")) or "", "tipo": "date"},
        {"nome": "meta", "rotulo": "Meta simulada (R$)", "valor": f.meta or "", "tipo": "number"},
    ]
    ativo = Filter.eq("company_id", env.company_id)
    definicoes = [
        ("categoria", "Categoria", "catalogo.categoria", ativo),
        ("produto", "Produto", "core.produto", Filter.or_(ativo, Filter.is_null("company_id"), Filter.eq("shared", True))),
    ]
    if c.modelo == "compra.pedido":
        definicoes.append(("fornecedor", "Fornecedor", "core.parceiro",
                           Filter.and_(Filter.or_(ativo, Filter.is_null("company_id")), Filter.eq("eh_fornecedor", True))))
    for k, rotulo, nome, dom in definicoes:
        atual = getattr(f, k)
        opcoes = _opcoes_comerciais(env, nome, dom, atual)
        if opcoes:
            itens.append({"nome": k, "rotulo": rotulo, "valor": atual or "", "opcoes": opcoes})
    return itens


def _pagina(c):
    def handler(request: Request):
        from .app import apps_visiveis, env_of, load_context, render

        ctx = load_context(request)
        if c.app not in {a["key"] for a in apps_visiveis(ctx)}:
            raise HTTPException(404)
        builder = import_module("." + c.dados, __package__)
        with env_of(ctx) as env:
            if c.modelo not in env:
                raise HTTPException(404)
            env.acesso.exigir(c.modelo, "read")
            if c.modelo == "venda.pedido":
                from .painel_comercial_executivo import exigir_painel_executivo

                exigir_painel_executivo(env)
            if c.modelo == "compra.pedido" and modo_lab(env.conn):
                from . import custo_compras_painel_lab

                custo_compras_painel_lab.validar_parametros(request.query_params)
                f = ler(env, c, request.query_params)
                dados = custo_compras_painel_lab.dados(env, f)
                filtros = [
                    {"nome": "periodo", "rotulo": "Período", "valor": f.periodo, "opcoes": PERIODOS},
                    {"nome": "de", "rotulo": "De", "valor": _dia(request.query_params.get("de")) or "", "tipo": "date"},
                    {"nome": "ate", "rotulo": "Até", "valor": _dia(request.query_params.get("ate")) or "", "tipo": "date"},
                    {"nome": "estado", "rotulo": "Situação", "valor": f.estado,
                     "opcoes": [("", "Todas"), *situacoes(env, c)]},
                ]
                # A lista não libera o filtro dp neste recorte. Não imprimir
                # links enganosos nem liberar consulta econômica via Lista.
                lista_url, kanban_url = c.base + "?view=list", c.base + "?view=kanban"
            else:
                f = ler(env, c, request.query_params)
                link = lambda **args: _alvo(c, f, **args)  # noqa: E731
                if c.modelo in COMERCIAIS:
                    from . import painel_comercial_executivo

                    def cruzar(modelo):
                        cfg = CONFIGS[modelo]
                        rf = replace(f, estado="", responsavel="", fornecedor=None)
                        return dominio(env, cfg, rf), lambda **args: _alvo(cfg, rf, **args)

                    dados = painel_comercial_executivo.dados(env, c.modelo, dominio(env, c, f),
                                                            link, recorte=f, cruzar=cruzar)
                else:
                    dados = builder.dados(env, c.modelo, dominio(env, c, f), link)
                opcoes = _opcoes_relacao(env, c, f.responsavel)
                filtros = [
                    {"nome": "periodo", "rotulo":"Período", "valor":f.periodo, "opcoes": PERIODOS},
                    {"nome": "estado", "rotulo":"Situação", "valor":f.estado,
                     "opcoes":[("", "Todas"), *situacoes(env, c)]},
                ]
                if opcoes:
                    filtros.append({"nome":"responsavel", "rotulo":c.rotulo_relacao, "valor":f.responsavel, "opcoes":opcoes})
                if c.modelo in COMERCIAIS:
                    filtros.extend(_filtros_comerciais(env, c, f, request.query_params))
                lista_url, kanban_url = _alvo(c, f), _alvo(c, f, visao="kanban")
        resposta = render(request, "painel_modulos.html", ctx, titulo=c.titulo, painel_url=c.rota,
                      lista_url=lista_url, kanban_url=kanban_url, filtros=filtros, **dados)
        resposta.headers["Cache-Control"] = "private, no-store"
        return resposta

    return handler


for _cfg in CONFIGS.values():
    router.add_api_route(_cfg.rota, _pagina(_cfg), methods=["GET"], response_class=HTMLResponse,
                         name="painel_" + _cfg.app)

