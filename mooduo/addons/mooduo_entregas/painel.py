"""Números do painel do app Entregas: o que falta entregar, o que falta receber e o que já passou da previsão.

Em aberto = carrinho pendente ou parcial (o cancelado e o concluído ficam de fora). Atrasado = em aberto com a previsão
de chegada (``frete_previsao``) antes de hoje. Os mesmos critérios dos filtros da lista (``views/entregas_views.xml``),
inclusive o mesmo "hoje" (o ``$hoje`` dos filtros), para o card e a lista mostrarem os mesmos carrinhos.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from ... import clock
from ...orm import Filter
from ...orm.domain import compile_domain
from ..mooduo_fatura.models import ESTADOS_CARRINHO
from . import acesso as AC

EM_ABERTO = ("pendente", "parcial")


def resumo(env) -> dict:
    from ...orm.safe_api import _placeholder

    car = env["ped.carrinho"]
    aberto = Filter.in_("estado", list(EM_ABERTO))
    return {
        "a_entregar": car.search_count(Filter.and_(aberto, Filter.eq("tipo", "entrega"))),
        "a_receber": car.search_count(Filter.and_(aberto, Filter.eq("tipo", "recebimento"))),
        "atrasados": car.search_count(Filter.and_(aberto, Filter.lt("frete_previsao", _placeholder("$hoje", env)))),
    }

PERIODOS = (("todos", "Todo o período"), ("hoje", "Hoje"), ("7d", "Últimos 7 dias"),
            ("30d", "Últimos 30 dias"), ("mes", "Este mês"))
PARAMS = ("dpe_periodo", "dpe_estado", "dpe_tipo", "dpe_transp", "dpe_recorte", "dpe_dia")
ROTULOS = {
    "envios": "Envios", "recebimentos": "Recebimentos", "aberto": "Em aberto",
    "hoje": "Previstos hoje", "atrasados": "Previsão vencida", "frete": "Com frete registrado",
    "sem_previsao": "Sem previsão", "sem_transportadora": "Sem transportadora",
    "sem_rastreio": "Sem referência de rastreio",
    **dict(ESTADOS_CARRINHO),
}
TERCEIROS = ("0", "1", "2")


def _regras(hoje):
    abertos = Filter.in_("estado", EM_ABERTO)
    terceiros = Filter.and_(abertos, Filter.in_("frete_modalidade", TERCEIROS))
    return {
        "envios": Filter.eq("tipo", "entrega"),
        "recebimentos": Filter.eq("tipo", "recebimento"),
        "aberto": abertos,
        "hoje": Filter.and_(abertos, Filter.eq("frete_previsao", hoje)),
        "atrasados": Filter.and_(abertos, Filter.lt("frete_previsao", hoje)),
        "frete": Filter.and_(Filter.not_null("frete_valor"), Filter.ne("estado", "cancelado")),
        "sem_previsao": Filter.and_(abertos, Filter.ne("frete_modalidade", "9"), Filter.is_null("frete_previsao")),
        "sem_transportadora": Filter.and_(terceiros, Filter.is_null("transportadora_id")),
        "sem_rastreio": Filter.and_(terceiros, Filter.or_(Filter.is_null("frete_rastreio"), Filter.eq("frete_rastreio", ""))),
        **{chave: Filter.eq("estado", chave) for chave, _ in ESTADOS_CARRINHO},
    }


def tem_recorte(p):
    return any(p.get(k) for k in PARAMS)


def ler(p, hoje):
    """Dados da URL: apenas filtros estruturados; recorte malformado não vira uma lista ampla."""
    periodo, estado, tipo = p.get("dpe_periodo") or "todos", p.get("dpe_estado") or "", p.get("dpe_tipo") or ""
    transp = p.get("dpe_transp") or ""
    recortes = list(dict.fromkeys(p.getlist("dpe_recorte")))
    dias = list(dict.fromkeys(p.getlist("dpe_dia")))
    if (periodo not in dict(PERIODOS) or estado not in ("", *dict(ESTADOS_CARRINHO))
            or tipo not in ("", "entrega", "recebimento") or len(recortes) > 12 or len(dias) > 2
            or any(v not in ROTULOS for v in recortes)):
        raise ValueError("Recorte de entregas inválido.")
    dias = [date.fromisoformat(dia) for dia in dias]
    tid = UUID(transp) if transp and transp != "sem" else transp
    inicio = {"todos": None, "hoje": hoje, "7d": hoje - timedelta(days=6), "30d": hoje - timedelta(days=29),
              "mes": hoje.replace(day=1)}[periodo]
    return {"periodo": periodo, "estado": estado, "tipo": tipo, "transp": tid, "inicio": inicio,
            "dias": dias, "recortes": recortes}


def dominio(env, p):
    if not tem_recorte(p):
        return Filter.TRUE
    if not AC.ligado_no_env(env) or not AC.pode_registrar(env):
        return Filter.in_("id", [])
    hoje = clock.hoje(env)
    try:
        d = ler(p, hoje)
    except ValueError:
        return Filter.in_("id", [])
    regras = _regras(hoje)
    dom = [regras[v] for v in d["recortes"]]
    dom.extend(Filter.eq("data", dia) for dia in d["dias"])
    if d["inicio"]:
        dom.extend([Filter.ge("data", d["inicio"]), Filter.le("data", hoje)])
    for chave in ("estado", "tipo"):
        if d[chave]:
            dom.append(Filter.eq(chave, d[chave]))
    if d["transp"]:
        dom.append(Filter.is_null("transportadora_id") if d["transp"] == "sem" else Filter.eq("transportadora_id", d["transp"]))
    return Filter.and_(*dom)


def rotulo_filtro(env, p):
    if not tem_recorte(p):
        return None
    try:
        d = ler(p, clock.hoje(env))
    except ValueError:
        return "Painel · Recorte inválido"
    partes = [dict(PERIODOS)[d["periodo"]]] if d["inicio"] else []
    if d["estado"]:
        partes.append(ROTULOS[d["estado"]])
    if d["tipo"]:
        partes.append("Envios" if d["tipo"] == "entrega" else "Recebimentos")
    partes.extend(ROTULOS[chave] for chave in d["recortes"])
    partes.extend(dia.strftime("%d/%m/%Y") for dia in d["dias"])
    if d["transp"]:
        partes.append("Sem transportadora" if d["transp"] == "sem" else "Transportadora selecionada")
    return " · ".join(["Entregas", *partes])


def _dados_operacao(env, dom, hoje):
    """Uma leitura agregada dos registros acessíveis: mesma regra ORM aplicada na Lista."""
    model = env["ped.carrinho"]
    colunas = model._column_types()
    base, pbase = compile_domain(Filter.and_(model._regra_final("read"), model._base_domain(), dom), colunas)
    regras = list(_regras(hoje).items())
    primeiro = hoje - timedelta(days=6)
    datas = [primeiro + timedelta(days=i) for i in range(7)]
    regras.extend((f"dia_{i}", Filter.eq("data", dia)) for i, dia in enumerate(datas))
    expressoes = ["count(*) AS total"]
    params = []
    for chave, filtro in regras:
        sql, ps = compile_domain(filtro, colunas)
        expressoes.append(f"count(*) FILTER (WHERE {sql}) AS {chave}")
        params.extend(ps)
    sql, ps = compile_domain(_regras(hoje)["frete"], colunas)
    expressoes.append(f"avg(t.frete_valor) FILTER (WHERE {sql}) AS frete_medio")
    params.extend(ps)
    r = env.conn.execute("SELECT " + ", ".join(expressoes) + " FROM ped_carrinho t WHERE " + base,
                         (*params, *pbase)).fetchone()
    return dict(zip(["total", *(k for k, _ in regras), "frete_medio"], r, strict=True)), datas


def transportadoras(env, dom, atual):
    """Transportadoras realmente usadas no recorte e cujo cadastro a pessoa pode ler."""
    if not env.acesso.pode("core.parceiro", "read"):
        return [("", "Todas"), ("sem", "Sem transportadora")]
    m = env["ped.carrinho"]
    base, ps = compile_domain(Filter.and_(m._regra_final("read"), m._base_domain(), dom), m._column_types())
    ids = {r[0] for r in env.conn.execute(
        "SELECT DISTINCT t.transportadora_id FROM ped_carrinho t WHERE " + base
        + " AND t.transportadora_id IS NOT NULL ORDER BY 1 LIMIT 200", ps).fetchall()}
    if isinstance(atual, UUID):
        ids.add(atual)
    parceiros = [(str(p.id), p.display_name) for p in env["core.parceiro"].search(Filter.in_("id", ids), order="nome, id", limit=201)]
    return [("", "Todas"), ("sem", "Sem transportadora"), *parceiros]


def indicadores(env, dom, link):
    hoje = clock.hoje(env)
    n, datas = _dados_operacao(env, dom, hoje)

    def card(titulo, chave, sub, tom="info"):
        return {"titulo": titulo, "valor": n[chave], "sub": sub, "tom": tom,
                "href": link(recorte=chave) if chave != "total" else link()}

    def serie(escolhas, divisor=None):
        pico = divisor or max((x[1] for x in escolhas), default=0) or 1
        return [{"rotulo": titulo, "numero": qtd, "valor": qtd, "pct": qtd * 100 / pico, "href": href}
                for titulo, qtd, href in escolhas]

    def grupos(chaves):
        return [(ROTULOS[c], n[c], link(recorte=c)) for c in chaves]

    medio = n["frete_medio"]
    cards = [
        card("Registros no recorte", "total", "Envios e recebimentos registrados", "principal"),
        card("Em aberto", "aberto", "Pendentes ou parciais"),
        card("Previstos hoje", "hoje", "Em aberto com previsão para hoje", "bom"),
        card("Em atraso", "atrasados", "Em aberto com previsão já vencida", "critico"),
        {"titulo": "Frete registrado médio",
         "valor": Decimal(medio).quantize(Decimal("0.01"), ROUND_HALF_UP) if medio is not None else "Sem dados",
         "formato": "brl" if medio is not None else "", "sub": f'{n["frete"]} registro(s) não cancelado(s) com valor',
         "href": link(recorte="frete"), "tom": "info"},
    ]
    estados = tuple(dict(ESTADOS_CARRINHO))
    # Usa os tons nativos: neutro, alerta, primário (verde) e crítico.
    cores_estado = {"pendente": 2, "parcial": 5, "concluido": 0, "cancelado": 3}
    graficos = [
        {"titulo": "Registros por data", "tipo": "linha", "nota": "Últimos 7 dias no recorte, pela data do registro.",
         "itens": serie([(dia.strftime("%d/%m"), n[f"dia_{i}"], link(dia=dia)) for i, dia in enumerate(datas)])},
        {"titulo": "Situação da operação", "tipo": "pizza",
         "itens": [dict(item, cor_pizza=cores_estado[estado])
                   for estado, item in zip(estados, serie(grupos(estados), n["total"]), strict=True)]},
        {"titulo": "Envios × recebimentos", "tipo": "barra", "itens": serie(grupos(("envios", "recebimentos")))},
        {"titulo": "Atenção operacional", "tipo": "barra",
         "nota": "Em aberto; transportadora e rastreio apenas para frete terceirizado.",
         "itens": serie(grupos(("sem_previsao", "sem_transportadora", "sem_rastreio")))},
    ]
    return {"cards": cards, "graficos": graficos}
