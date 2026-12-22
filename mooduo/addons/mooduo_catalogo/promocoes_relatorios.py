"""Consultas do histórico promocional; o documento continua sendo a fonte da venda."""
from datetime import date, datetime, time, timedelta
from uuid import UUID

from mooduo import clock
from mooduo.orm import Filter
from mooduo.orm.domain import Raw, compile_domain

from .promocoes_models import SITUACOES, _exigir_admin, dominio_situacao

CANAIS = (("", "Todos"), ("pdv", "PDV"), ("vendas", "Vendas"), ("ecommerce", "E-commerce"))
MODELO = "catalogo.promocao_uso"
BASE = "/catalogo/promocoes/utilizacoes"


def periodo(env, de="", ate=""):
    hoje = clock.hoje(env)
    try:
        inicio = date.fromisoformat(de) if de else hoje.replace(day=1)
        fim = date.fromisoformat(ate) if ate else (hoje.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    except ValueError as exc:
        raise ValueError("Informe um período válido.") from exc
    if inicio < date(1901, 1, 1) or inicio > fim or (fim - inicio).days > 365 or fim == date.max:
        raise ValueError("Informe um período de até 366 dias.")
    return inicio, fim


def _limites(env, de, ate):
    fuso = clock.fuso(env)
    return (datetime.combine(de, time.min, tzinfo=fuso),
            datetime.combine(ate + timedelta(days=1), time.min, tzinfo=fuso))


def campanhas(env, de, ate, estado="", canal=""):
    a, b = _limites(env, de, ate)
    dom = Filter.and_(Filter.eq("company_id", env.company_id), Filter.lt("inicio", b), Filter.gt("fim", a))
    if estado:
        dom = Filter.and_(dom, dominio_situacao(estado))
    if canal in dict(CANAIS) and canal:
        dom = Filter.and_(dom, Filter.eq("canal_" + canal, True))
    return dom


def _campanhas_sql(env, estado="", canal="", campanha=None):
    # O recorte por situação usa a mesma expressão de relógio do cadastro.
    dom = Filter.eq("company_id", env.company_id)
    if estado:
        dom = Filter.and_(dom, dominio_situacao(estado))
    if canal in dict(CANAIS) and canal:
        dom = Filter.and_(dom, Filter.eq("canal_" + canal, True))
    if campanha:
        dom = Filter.and_(dom, Filter.eq("id", campanha))
    cls = type(env["catalogo.promocao"])
    sql, args = compile_domain(dom, cls._column_types())
    # compile_domain produz colunas com o alias t. O subselect independente
    # mantém esse alias e não depende da tabela externa.
    return sql, tuple(args)


def dominio(env, de, ate, estado="", canal="", *, com_custo=False, campanha=None):
    """Uma operação entra uma única vez, ainda que tenha acumulado campanhas."""
    _exigir_admin(env)
    a, b = _limites(env, de, ate)
    sql, args = _campanhas_sql(env, estado, canal, campanha)
    dom = Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("estado", "confirmado"),
        Filter.ge("confirmado_em", a), Filter.lt("confirmado_em", b),
        Raw("EXISTS (SELECT 1 FROM catalogo_promocao_consumo c JOIN catalogo_promocao_regra r "
            "ON (r.company_id,r.id)=(c.company_id,c.regra_id) WHERE c.company_id=t.company_id "
            "AND c.uso_id=t.id AND r.promocao_id IN (SELECT t.id FROM catalogo_promocao t WHERE " + sql + "))", args),
    )
    if canal in dict(CANAIS) and canal:
        dom = Filter.and_(dom, Filter.eq("canal", canal))
    if com_custo:
        dom = Filter.and_(dom, Raw("NOT EXISTS (SELECT 1 FROM jsonb_array_elements(t.snapshot->'linhas') l "
                                   "WHERE l->>'custo_unitario' IS NULL)"))
    return dom


def resumo(env, de, ate, estado="", canal=""):
    m = env[MODELO]
    dom = dominio(env, de, ate, estado, canal)
    bruto = m.sum_of("bruto", dom)
    liquido = m.sum_of("liquido", dom)
    com_custo = dominio(env, de, ate, estado, canal, com_custo=True)
    # O custo vem da foto histórica, nunca do cadastro atualizado do produto.
    where, args = compile_domain(Filter.and_(m._regra_final("read"), com_custo), m._column_types())
    custo = env.conn.execute(
        "SELECT coalesce(sum((l->>'quantidade')::numeric*(l->>'custo_unitario')::numeric),0) "
        "FROM catalogo_promocao_uso t CROSS JOIN LATERAL jsonb_array_elements(t.snapshot->'linhas') l WHERE " + where,
        args).fetchone()[0]
    qtd_custo = m.search_count(com_custo)
    where_quantidade, args_quantidade = compile_domain(Filter.and_(m._regra_final("read"), dom), m._column_types())
    # A mesma unidade pode receber duas campanhas cumulativas: não somá-la duas vezes.
    quantidade = env.conn.execute(
        "SELECT coalesce(sum(qtd),0) FROM (SELECT t.id,c.item,max(c.quantidade) qtd "
        "FROM catalogo_promocao_uso t JOIN catalogo_promocao_consumo c "
        "ON (c.company_id,c.uso_id)=(t.company_id,t.id) WHERE " + where_quantidade +
        " GROUP BY t.id,c.item) agrupado", args_quantidade).fetchone()[0]
    return {"pedidos": m.search_count(dom), "receita": liquido, "desconto": bruto - liquido,
            "margem": m.sum_of("liquido", com_custo) - custo if qtd_custo else None, "com_custo": qtd_custo,
            "quantidade": quantidade}


def recorte_lista(env, p, modelo):
    if p.get("dp") != "1" or not str(p.get("dp_metrica", "")).startswith("prom_"):
        return Filter.TRUE
    de, ate = periodo(env, p.get("dp_de"), p.get("dp_ate"))
    estado, canal = p.get("dp_estado", ""), p.get("dp_responsavel", "")
    estado = estado if estado in dict(SITUACOES) else ""
    canal = canal if canal in dict(CANAIS) else ""
    if modelo == "catalogo.promocao":
        return campanhas(env, de, ate, estado, canal)
    campanha = UUID(p["dp_produto"]) if p.get("dp_produto") else None
    return dominio(env, de, ate, estado, canal, com_custo=p.get("dp_metrica") == "prom_custo", campanha=campanha)
