"""Consulta paginada e facetas do catálogo público. Nenhum cadastro interno é exposto."""
from __future__ import annotations

from .servico import _rows

PAGINA = 24


def listar(env, site, *, q="", categoria=None, marcas=(), favoritos=None, pagina=0):
    """Conta produtos visíveis antes de recortar a página.

    Marca respeita busca, categoria e favoritos; a própria seleção de marcas
    não muda seus totais. Sem marca visível não cria uma etiqueta fictícia.
    """
    base = """
        SELECT p.id,p.nome,p.sku,round(coalesce(preco.valor,p.preco_base),2) preco_base,
               l.imagem_id,l.categoria_id,c.nome categoria,m.id marca_id,m.nome marca
        FROM core_produto p
        JOIN ecommerce_publicacao l ON l.produto_id=p.id AND l.company_id=p.company_id AND l.site_id=%s
        LEFT JOIN ecommerce_categoria c ON c.id=l.categoria_id AND c.company_id=l.company_id AND c.site_id=l.site_id
        LEFT JOIN catalogo_marca m ON m.id=p.marca_id AND m.deleted_at IS NULL
          AND (m.company_id IS NULL OR m.company_id=p.company_id)
        LEFT JOIN ecommerce_lista_preco tabela ON tabela.company_id=p.company_id AND tabela.ativo AND tabela.padrao
        LEFT JOIN ecommerce_preco_produto preco ON preco.company_id=p.company_id AND preco.lista_id=tabela.id
          AND preco.ativo AND preco.produto_id=p.id
        WHERE p.company_id=%s AND p.deleted_at IS NULL AND l.publicado AND p.ativo AND p.preco_base>0
          AND round(coalesce(preco.valor,p.preco_base),2)>0
    """
    args = [site.id, env.company_id]
    if q:
        base += " AND strpos(lower(p.nome || ' ' || coalesce(p.sku,'')),lower(%s))>0"
        args.append(q[:120])
    if categoria is not None:
        base += " AND l.categoria_id=%s"
        args.append(categoria)
    if favoritos is not None:
        base += " AND p.id=ANY(%s::uuid[])"
        args.append(list(favoritos))
    consulta = "WITH vitrine AS (" + base + ") "
    facetas = _rows(env, consulta + """
        SELECT marca_id id, marca nome, count(*) quantidade
        FROM vitrine WHERE marca_id IS NOT NULL
        GROUP BY marca_id,marca ORDER BY lower(marca), marca_id
    """, args)
    selecao = " WHERE marca_id=ANY(%s::uuid[])" if marcas else ""
    if marcas:
        args.append(list(marcas))
    produtos = _rows(env, consulta + "SELECT * FROM vitrine" + selecao +
                     " ORDER BY nome,id LIMIT %s OFFSET %s", (*args, PAGINA + 1, pagina * PAGINA))
    return produtos[:PAGINA], facetas, len(produtos) > PAGINA
