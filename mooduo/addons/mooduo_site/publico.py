"""Leitura pública do site: só o que está publicado, pela versão publicada, sem login e sem dado interno.

O público nunca lê o rascunho. Cada página vem da última ``site.pagina_versao``; os produtos da vitrine são lidos ao vivo
(preço e nome do cadastro), e o restante do texto vem da versão. Todo texto sai escapado no template.
"""

from __future__ import annotations

from mooduo.orm import Filter

from . import blocos as B


def resolver_site(conn, slug: str):
    """Endereço do site → (empresa, site). Sem login: só o diretório público é consultado."""
    row = conn.execute("SELECT company_id, site_id FROM site_publico WHERE slug = %s", (slug,)).fetchone()
    return (row[0], row[1]) if row else None


def paginas_publicadas(env, site) -> list:
    """Páginas com versão publicada, na ordem do menu. Página só em rascunho não aparece."""
    res = []
    for p in env["site.pagina"].search(Filter.and_(Filter.eq("site_id", site.id), Filter.eq("estado", "publicada")),
                                       order="ordem, titulo", limit=200):
        versao = _ultima_versao(env, p)
        if versao is not None:
            res.append((p, versao))
    return res


def _ultima_versao(env, pagina):
    return env["site.pagina_versao"].search(Filter.eq("pagina_id", pagina.id), order="numero desc", limit=1) or None


def pagina_publica(env, site, slug_pagina: str):
    """(pagina, versao) da página pública de endereço ``slug_pagina``, ou None."""
    if site.estado != "publicado":
        return None
    for p, versao in paginas_publicadas(env, site):
        if p.slug == slug_pagina:
            return p, versao
    return None


def pagina_inicial(env, site):
    paginas = paginas_publicadas(env, site)
    for p, versao in paginas:
        if p.slug == "inicio":
            return p, versao
    return paginas[0] if paginas else None


def _href(valor: str, slug_site: str) -> str:
    if not valor:
        return ""
    if valor.startswith("#"):
        return valor
    if B.SLUG_RE.match(valor):
        return f"/s/{slug_site}/{valor}"
    if B.URL_RE.match(valor):
        return valor
    return ""


def _imagem(iid: str, slug_site: str) -> str:
    return f"/s/{slug_site}/imagem/{iid}" if iid else ""


def _paragrafos(texto: str) -> list[str]:
    return [t for t in (texto or "").split("\n") if t.strip()]


def _produtos(env, quantidade: int) -> list[dict]:
    from ..mooduo_settings.relatorio import _brl

    itens = env["core.produto"].search(
        Filter.and_(Filter.eq("ativo", True), Filter.eq("site_vitrine", True), Filter.is_null("deleted_at")),
        order="nome", limit=max(1, min(int(quantidade or 8), 24)))
    return [{"nome": p.nome, "codigo": p.sku, "preco": _brl(p.preco_base), "unidade": p.uom or "un"} for p in itens]


def montar_blocos(env, site, empresa, versao_dados: dict) -> list[dict]:
    """Converte o conteúdo publicado em blocos prontos para o template (textos já validados, links resolvidos)."""
    slug = site.slug
    saida = []
    for b in versao_dados.get("blocos", []):
        tipo, c = b["tipo"], b.get("conteudo") or {}
        cols = int(b.get("colunas") or 1)
        if tipo == "cabecalho":
            saida.append({"tipo": tipo, "titulo": c.get("titulo", ""), "subtitulo": c.get("subtitulo", ""),
                          "botao": c.get("botao_texto", ""), "botao_href": _href(c.get("botao_link", ""), slug),
                          "fundo": _imagem(c.get("imagem", ""), slug)})
        elif tipo == "texto":
            saida.append({"tipo": tipo, "titulo": c.get("titulo", ""), "paragrafos": _paragrafos(c.get("texto"))})
        elif tipo == "imagem_texto":
            saida.append({"tipo": tipo, "titulo": c.get("titulo", ""), "paragrafos": _paragrafos(c.get("texto")),
                          "imagem": _imagem(c.get("imagem", ""), slug), "posicao": c.get("posicao", "direita")})
        elif tipo == "galeria":
            saida.append({"tipo": tipo, "titulo": c.get("titulo", ""), "colunas": cols,
                          "itens": [{"url": _imagem(i["imagem"], slug), "legenda": i.get("legenda", "")}
                                    for i in c.get("itens", [])]})
        elif tipo == "cards":
            saida.append({"tipo": tipo, "titulo": c.get("titulo", ""), "colunas": cols, "itens": c.get("itens", [])})
        elif tipo == "produtos":
            saida.append({"tipo": tipo, "titulo": c.get("titulo", ""), "colunas": cols,
                          "itens": _produtos(env, c.get("quantidade", 8))})
        elif tipo == "contato":
            saida.append({"tipo": tipo, "titulo": c.get("titulo", ""), "paragrafos": _paragrafos(c.get("texto")),
                          "sucesso": c.get("sucesso", "")})
        elif tipo == "mapa_contato":
            fone = "".join(ch for ch in (empresa.telefone or "") if ch.isdigit())
            saida.append({"tipo": tipo, "titulo": c.get("titulo", ""), "horario": _paragrafos(c.get("horario")),
                          "endereco": _endereco(empresa), "telefone": empresa.telefone or "",
                          "email": empresa.email or "", "whatsapp": ("https://wa.me/55" + fone[-11:]) if fone and site.mostrar_whatsapp else ""})
        elif tipo == "rodape":
            saida.append({"tipo": tipo, "texto": c.get("texto", ""), "instagram": _href(c.get("instagram", ""), slug),
                          "facebook": _href(c.get("facebook", ""), slug),
                          "whatsapp": ("https://wa.me/55" + "".join(ch for ch in c.get("whatsapp", "") if ch.isdigit()))
                          if c.get("whatsapp") and site.mostrar_whatsapp else ""})
    return saida


def _endereco(empresa) -> str:
    partes = [empresa.logradouro, empresa.numero, empresa.bairro, empresa.municipio, empresa.uf]
    return ", ".join(str(p) for p in partes if p)


def sitemap_entradas(env, site) -> list[dict]:
    """Páginas publicadas e indexáveis, com a data da última publicação."""
    out = []
    for p, versao in paginas_publicadas(env, site):
        if versao.dados.get("seo", {}).get("noindex") or p.noindex:
            continue
        out.append({"slug": p.slug, "data": versao.publicado_em})
    return out
