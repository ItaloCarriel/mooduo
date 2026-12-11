"""Indicadores de Produtos com o mesmo domínio e permissões da lista."""
from __future__ import annotations

from ..orm import Filter
from ..orm.domain import compile_domain
from ..orm.env import AccessError

MODELO = "core.produto"
LIMITE_CATEGORIAS = 8


def _percentual(n: int, total: int) -> float:
    return round(100 * n / total, 1) if total else 0


def _item(rotulo, n, total, href=None):
    return {"rotulo": rotulo, "valor": n, "numero": n, "pct": _percentual(n, total), "href": href}


def _card(titulo, n, sub, href, tom):
    return {"titulo": titulo, "valor": n, "sub": sub, "href": href, "tom": tom}


def _categorias(env, produto, where, param, total, link):
    campo = produto._fields.get("categoria_id")
    if not campo or campo.comodel not in env:
        return None
    grupos = env.conn.execute(
        "SELECT t.categoria_id, count(*) FROM core_produto t WHERE " + where
        + " GROUP BY t.categoria_id ORDER BY count(*) DESC,t.categoria_id NULLS LAST LIMIT %s",
        (*param, LIMITE_CATEGORIAS),
    ).fetchall()
    ids = [ident for ident, _ in grupos if ident]
    try:
        nomes = {rec.id: rec.display_name for rec in env[campo.comodel].browse(ids)}
    except AccessError:
        nomes = {}
    itens = []
    ocultos = 0
    for ident, n in grupos:
        if ident is None:
            itens.append(_item("Sem categoria", n, total, link(responsavel="sem")))
        elif ident in nomes:
            itens.append(_item(nomes[ident], n, total, link(responsavel=str(ident))))
        else:
            ocultos += n
    if ocultos:
        itens.append(_item("Categoria indisponível", ocultos, total))
    return {"titulo": "Principais categorias", "tipo": "barra", "itens": itens,
            "sub": "Percentual sobre todos os produtos do recorte. Até 8 grupos."}


def dados(env, model, recorte, link):
    """Calcula no banco, sem carregar produtos, fotos ou preços individuais na memória."""
    if model != MODELO:
        raise ValueError("Painel exclusivo do cadastro de produtos.")
    produto = env[model]
    # Mesma combinação aplicada por Model._select: ACL, regras de registro e exclusão lógica.
    completo = Filter.and_(produto._regra_final("read"), produto._base_domain(), recorte)
    where, param = compile_domain(completo, produto._column_types())
    total, ativos, inativos, sem_preco = env.conn.execute(
        "SELECT count(*),count(*) FILTER(WHERE t.ativo IS TRUE),"
        "count(*) FILTER(WHERE t.ativo IS FALSE),"
        "count(*) FILTER(WHERE t.preco_base IS NULL OR t.preco_base<=0) "
        "FROM core_produto t WHERE " + where, param,
    ).fetchone()
    href_ativos = link(estado="ativo") if ativos else None
    href_inativos = link(estado="inativo") if inativos else None
    cards = [
        _card("Produtos no catálogo", total, "Produtos no recorte selecionado", link(), "azul"),
        _card("Ativos", ativos, "Marcados como ativos no catálogo", href_ativos, "verde"),
        _card("Inativos", inativos, "Desativados; não inclui registros excluídos", href_inativos, "cinza"),
        _card("Sem preço de varejo", sem_preco, "Preço vazio, zero ou negativo",
              link(metrica="sem_preco") if sem_preco else None, "ambar"),
    ]
    graficos = [{"titulo": "Situação do catálogo", "tipo": "pizza", "itens": [
        _item("Ativos", ativos, total, href_ativos), _item("Inativos", inativos, total, href_inativos),
    ]}]
    if categorias := _categorias(env, produto, where, param, total, link):
        graficos.append(categorias)
    return {"cards": cards, "graficos": graficos}
