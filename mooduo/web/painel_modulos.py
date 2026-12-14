"""Entrada reutilizável dos módulos com lista e links para o mesmo recorte."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from importlib import import_module
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from .. import clock
from ..orm import Filter
from ..orm import fields as F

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
PERIODOS = (("hoje", "Hoje"), ("semana", "Últimos 7 dias"), ("mes", "Este mês"),
            ("30d", "Últimos 30 dias"), ("todos", "Todo o período"))
PARAMS = ("dp", "dp_periodo", "dp_de", "dp_ate", "dp_estado", "dp_responsavel", "dp_dia", "dp_metrica", "dp_vazio")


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

    def params(self):
        return {k: str(v) for k, v in {
            "dp": "1", "dp_periodo": self.periodo, "dp_de": self.de, "dp_ate": self.ate,
            "dp_estado": self.estado, "dp_responsavel": self.responsavel, "dp_dia": self.dia,
            "dp_metrica": self.metrica, "dp_vazio": "1" if self.vazio else "",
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
    if lista:
        de, ate = _dia(p.get("dp_de")) or de, _dia(p.get("dp_ate")) or ate
    estado = p.get(prefixo + "estado") or ""
    if estado not in dict(situacoes(env, c)):
        estado = ""
    return Recorte(periodo, de, ate, estado, _id(p.get(prefixo + "responsavel")),
                   _dia(p.get("dp_dia")) if lista else None, p.get("dp_metrica", "") if lista else "",
                   lista and p.get("dp_vazio") == "1")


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
    return Filter.and_(*lista) if lista else Filter.TRUE


def _alvo(c, recorte, *, estado="", dia=None, responsavel="", metrica="", visao="list"):
    responsavel = _id(responsavel)
    conflito = ((estado and recorte.estado and estado != recorte.estado) or
                (responsavel and recorte.responsavel and responsavel != recorte.responsavel))
    mod = replace(recorte, estado=estado or recorte.estado, responsavel=responsavel or recorte.responsavel,
                  dia=_dia(dia) or recorte.dia, metrica=metrica, vazio=bool(conflito))
    return c.base + "?" + urlencode({"view": visao, "pd": "1", **mod.params()})


def filtro_lista(env, model, p):
    cfg = CONFIGS.get(model)
    if not cfg or p.get("dp") != "1":
        return Filter.TRUE
    return dominio(env, cfg, ler(env, cfg, p, lista=True))


def facet_lista(env, model, p):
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
            f = ler(env, c, request.query_params)
            dados = builder.dados(env, c.modelo, dominio(env, c, f), lambda **args: _alvo(c, f, **args))
            opcoes = _opcoes_relacao(env, c, f.responsavel)
            filtros = [
                {"nome": "periodo", "rotulo":"Período", "valor":f.periodo, "opcoes": PERIODOS},
                {"nome": "estado", "rotulo":"Situação", "valor":f.estado,
                 "opcoes":[("", "Todas"), *situacoes(env, c)]},
            ]
            if opcoes:
                filtros.append({"nome":"responsavel", "rotulo":c.rotulo_relacao, "valor":f.responsavel, "opcoes":opcoes})
        return render(request, "painel_modulos.html", ctx, titulo=c.titulo, painel_url=c.rota,
                      lista_url=_alvo(c, f), kanban_url=_alvo(c, f, visao="kanban"), filtros=filtros, **dados)

    return handler


for _cfg in CONFIGS.values():
    router.add_api_route(_cfg.rota, _pagina(_cfg), methods=["GET"], response_class=HTMLResponse,
                         name="painel_" + _cfg.app)
