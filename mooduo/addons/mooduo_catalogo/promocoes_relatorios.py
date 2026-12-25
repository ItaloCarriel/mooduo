"""Consultas do histórico promocional; o documento continua sendo a fonte da venda."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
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
    if env.conn.execute("SELECT to_regclass('pos_venda') IS NOT NULL").fetchone()[0]:
        dom = Filter.and_(dom, Raw("NOT EXISTS (SELECT 1 FROM pos_venda v WHERE t.canal='pdv' "
                                   "AND v.company_id=t.company_id AND v.id::text=t.referencia "
                                   "AND v.estado='cancelada')"))
    if com_custo:
        dom = Filter.and_(dom, Raw("NOT EXISTS (SELECT 1 FROM jsonb_array_elements(t.snapshot->'linhas') l "
                                   "WHERE l->>'custo_unitario' IS NULL)"))
    return dom



def _devolucoes_vendas(env, m, dom):
    """Ajustes contábeis da coorte de vendas internas, sem alterar a reserva.

    Só devoluções lançadas e ligadas à linha de origem entram, ou a reversão
    integral confirmada do documento contábil. A receita volta
    pelo débito real, inclusive centavos da última devolução; o bruto e o custo
    voltam pela quantidade e pelo preço/custo do snapshot, não pelo cadastro.
    Não equivale a reembolso financeiro nem confirma estorno de gateway.
    """
    if "fin.movimento" not in env or "fin.movimento_linha" not in env:
        return (0, 0, 0, 0)
    where, args = compile_domain(Filter.and_(m._regra_final("read"), dom,
        Filter.eq("canal", "vendas")), m._column_types())
    return env.conn.execute(
        """WITH linhas_origem AS (
            SELECT t.company_id,t.id, f.id fatura, o.id linha, f.estornado,
                   (l->>'quantidade')::numeric qtd_original,
                   (l->>'preco_unitario')::numeric preco,
                   (l->>'custo_unitario')::numeric custo,
                   (t.snapshot->'totais_itens'->>(l->>'id'))::numeric liquido,
                   NOT EXISTS (SELECT 1 FROM jsonb_array_elements(t.snapshot->'linhas') x
                               WHERE x->>'custo_unitario' IS NULL) custo_completo
              FROM catalogo_promocao_uso t
              JOIN fin_movimento f ON f.company_id=t.company_id AND f.venda_id::text=t.referencia
               AND f.tipo='venda' AND f.estado='lancado' AND f.estorno_de IS NULL
              CROSS JOIN LATERAL jsonb_array_elements(t.snapshot->'linhas') l
              JOIN fin_movimento_linha o ON o.company_id=f.company_id AND o.movimento_id=f.id
               AND o.tipo_linha='produto' AND o.venda_item_id::text=l->>'id'
             WHERE """ + where + """ AND t.snapshot ? 'documento'
        ), devolvidos AS (
            SELECT o.qtd_original, o.preco, o.custo, o.custo_completo,
                   sum(d.quantidade) qtd, sum(d.debito) valor
              FROM linhas_origem o
              JOIN fin_movimento_linha d ON d.company_id=o.company_id AND d.linha_origem_id=o.linha
               AND d.tipo_linha='produto'
              JOIN fin_movimento v ON v.company_id=o.company_id AND v.id=d.movimento_id
               AND v.devolucao_de_id=o.fatura AND v.tipo='devolucao_venda'
               AND v.estado='lancado' AND NOT v.estornado AND v.estorno_de IS NULL
             WHERE NOT o.estornado
             GROUP BY o.id,o.linha,o.qtd_original,o.preco,o.custo,o.custo_completo
            UNION ALL
            SELECT o.qtd_original,o.preco,o.custo,o.custo_completo,o.qtd_original,o.liquido
              FROM linhas_origem o
             WHERE o.estornado AND EXISTS (
                 SELECT 1 FROM fin_movimento rev WHERE rev.company_id=o.company_id
                  AND rev.estorno_de=o.fatura AND rev.estado='lancado' AND NOT rev.estornado)
        )
        SELECT coalesce(sum(round(qtd_original*preco,2)-round((qtd_original-qtd)*preco,2)),0),
               coalesce(sum(valor),0),
               coalesce(sum(valor) FILTER (WHERE custo_completo),0),
               coalesce(sum(qtd*custo) FILTER (WHERE custo_completo),0)
          FROM devolvidos
        """, args).fetchone()

def quantidade_ptbr(q: Decimal) -> str:
    # Numérico do PostgreSQL pode carregar escala 3: 2.000 não significa
    # duas mil unidades. Preserve frações sem conversão para float.
    inteiro, _, fracao = format(q, ",f").partition(".")
    fracao = fracao.rstrip("0")
    return inteiro.replace(",", ".") + ("," + fracao if fracao else "")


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
    bruto_dev, liquido_dev, liquido_dev_com_custo, custo_dev = _devolucoes_vendas(env, m, dom)
    # O desconto líquido é a diferença dos dois valores já descontadas as
    # devoluções. Margem exige o mesmo critério de cobertura de custo.
    return {"pedidos": m.search_count(dom), "receita": liquido - liquido_dev,
            "desconto": bruto - bruto_dev - (liquido - liquido_dev),
            "margem": (m.sum_of("liquido", com_custo) - liquido_dev_com_custo - custo + custo_dev
                       if qtd_custo else None), "com_custo": qtd_custo,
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
