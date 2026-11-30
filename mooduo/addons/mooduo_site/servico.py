"""Regras do site: garantir o site da empresa, gravar blocos, imagens, publicar com versão e aplicar modelos.

A web só chama estas funções; a validação de conteúdo está em ``blocos`` e a gravação passa pelos ganchos do modelo.
"""

from __future__ import annotations

import io

from mooduo import clock
from mooduo.orm import Filter

from . import blocos as B

LIMITE_IMAGEM = 10 * 1024 * 1024
LADO_IMAGEM = 1600
COR_PADRAO = ("#0062CC", "#E5F0FC")


def _slug_do_diretorio_livre(conn, base: str) -> str:
    """Endereço único entre todas as empresas (o diretório público é global)."""
    slug, n = base, 2
    while conn.execute("SELECT 1 FROM site_publico WHERE slug = %s", (slug,)).fetchone():
        slug = f"{base}-{n}"
        n += 1
    return slug


def _slug_da_pagina_livre(env, site_id, base: str, ignorar=None) -> str:
    slug, n = base, 2
    while True:
        achou = [p for p in env["site.pagina"].search(
            Filter.and_(Filter.eq("site_id", site_id), Filter.eq("slug", slug)), limit=2) if p.id != ignorar]
        if not achou:
            return slug
        slug = f"{base}-{n}"
        n += 1


def site_da_empresa(env):
    """O site da empresa ativa: cria na primeira vez, com nome, cores e endereço tirados do cadastro da empresa."""
    existente = env["site.site"].search(Filter.eq("company_id", env.company_id), limit=1)
    if existente:
        return existente
    empresa = env["core.company"].browse([env.company_id])
    nome = (empresa.nome_fantasia or empresa.razao_social or "Minha empresa").strip()
    cor = B.validar_cor(empresa.report_cor_primaria, COR_PADRAO[0])
    apoio = B.validar_cor(empresa.report_cor_secundaria, COR_PADRAO[1])
    slug = _slug_do_diretorio_livre(env.conn, B.slugify(nome, "site"))
    site = env["site.site"].create({"nome": nome, "slug": slug, "cor_principal": cor, "cor_apoio": apoio})
    env.conn.execute("INSERT INTO site_publico (slug, company_id, site_id) VALUES (%s, %s, %s)",
                     (slug, env.company_id, site.id))
    return site


def paginas_do_site(env, site) -> list:
    return list(env["site.pagina"].search(Filter.eq("site_id", site.id), order="ordem, titulo", limit=500))


def blocos_da_pagina(env, pagina) -> list:
    return list(env["site.bloco"].search(Filter.eq("pagina_id", pagina.id), order="ordem, id", limit=500))


def nova_pagina(env, site, titulo: str):
    ordem = max([p.ordem or 0 for p in paginas_do_site(env, site)] or [0]) + 10
    base = B.slugify(titulo)
    slug = _slug_da_pagina_livre(env, site.id, base)
    return env["site.pagina"].create({"site_id": site.id, "titulo": titulo, "slug": slug, "ordem": ordem,
                                      "estado": "rascunho"})


def proxima_ordem_bloco(env, pagina) -> int:
    return max([b.ordem or 0 for b in blocos_da_pagina(env, pagina)] or [0]) + 10


def novo_bloco(env, pagina, tipo: str):
    """Bloco novo vai para o fim da página, com o conteúdo inicial do tipo (campos vazios que o formulário preenche)."""
    if tipo not in B.TIPOS:
        raise ValueError("Escolha um tipo de bloco da biblioteca.")
    conteudo = {}
    if tipo == "cards":
        conteudo = {"itens": [{"titulo": "Serviço 1", "texto": "Descreva o serviço.", "icone": ""},
                              {"titulo": "Serviço 2", "texto": "Descreva o serviço.", "icone": ""}]}
    elif tipo == "cabecalho":
        conteudo = {"titulo": "Bem-vindo"}
    elif tipo == "texto":
        conteudo = {"texto": "Escreva aqui."}
    elif tipo == "imagem_texto":
        conteudo = {"texto": "Escreva aqui."}
    elif tipo == "produtos":
        conteudo = {"quantidade": 8}
    elif tipo == "contato":
        conteudo = {"sucesso": "Recebemos sua mensagem. Em breve entramos em contato."}
    elif tipo == "rodape":
        conteudo = {"texto": ""}
    return env["site.bloco"].create({"pagina_id": pagina.id, "ordem": proxima_ordem_bloco(env, pagina), "tipo": tipo,
                                     "colunas": 1, "conteudo": _preencher(tipo, conteudo)})


def _preencher(tipo: str, parcial: dict) -> dict:
    """Completa com os campos do tipo (vazios) para o validador aceitar; o que o formulário preencher depois."""
    return {**{c.nome: ("" if c.tipo not in ("inteiro", "escolha", "cartoes", "galeria") else
                        (c.max if c.tipo == "inteiro" else (c.opcoes[0] if c.tipo == "escolha" else [])))
               for c in B.campos(tipo)}, **parcial}


def checar_imagens(env, site, conteudo: dict) -> None:
    """Imagem referenciada no bloco tem de ser do próprio site (nunca de outra empresa)."""
    ids = []
    for valor in conteudo.values():
        if isinstance(valor, str) and B.UUID_RE.match(valor):
            ids.append(valor)
        elif isinstance(valor, list):
            ids += [it["imagem"] for it in valor if isinstance(it, dict) and "imagem" in it]
    for iid in ids:
        if not env["site.imagem"].search(Filter.and_(Filter.eq("id", iid), Filter.eq("site_id", site.id)), limit=1):
            raise ValueError("Essa imagem não existe neste site. Envie a imagem de novo.")


def salvar_bloco(env, site, bloco, colunas, dados: dict):
    conteudo = B.validar_conteudo(bloco.tipo, dados)
    checar_imagens(env, site, conteudo)
    return bloco.write({"colunas": B.validar_colunas(colunas), "conteudo": conteudo})


def guardar_imagem(env, site, nome: str, bruto: bytes):
    """Foto do site: reduzida (1600 px, JPEG) como a foto do pet. Recusa o que não é imagem."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not bruto:
        raise ValueError("Escolha uma imagem.")
    if len(bruto) > LIMITE_IMAGEM:
        raise ValueError("Imagem grande demais (máximo 10 MB).")
    try:
        with Image.open(io.BytesIO(bruto)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((LADO_IMAGEM, LADO_IMAGEM))
            saida = io.BytesIO()
            im.save(saida, "JPEG", quality=82, optimize=True)
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValueError("Não consegui abrir essa imagem. Envie PNG, JPG, WEBP ou GIF.") from None
    return env["site.imagem"].create({"site_id": site.id, "nome": (nome or "imagem")[:120], "tipo": "image/jpeg",
                                      "dados": saida.getvalue(), "criado_em": clock.now()})


def _foto_da_pagina(pagina, blocos) -> dict:
    return {"titulo": pagina.titulo, "slug": pagina.slug,
            "seo": {"titulo": pagina.seo_titulo or "", "descricao": pagina.seo_descricao or "",
                    "palavras": pagina.seo_palavras or "", "noindex": bool(pagina.noindex),
                    "imagem": str(pagina.seo_imagem_id) if pagina.seo_imagem_id else ""},
            "blocos": [{"tipo": b.tipo, "colunas": b.colunas, "conteudo": b.conteudo} for b in blocos]}


def _faltando(pagina, blocos) -> list[str]:
    falta = []
    if not (pagina.titulo or "").strip():
        falta.append("tem de ter título")
    if not blocos:
        falta.append("precisa de pelo menos um bloco")
    return falta


def publicar(env, site) -> dict:
    """Publica as páginas marcadas como "Publicada": cada uma vira uma versão nova (só se mudou). Devolve o resumo."""
    paginas = [p for p in paginas_do_site(env, site) if p.estado == "publicada"]
    if not paginas:
        raise ValueError("Marque pelo menos uma página como publicada antes de publicar o site.")
    erros, fotos = [], []
    for p in paginas:
        blocos = blocos_da_pagina(env, p)
        falta = _faltando(p, blocos)
        if falta:
            erros.append(f"“{p.titulo or 'Sem título'}” {' e '.join(falta)}.")
        fotos.append((p, blocos))
    if erros:
        raise ValueError(" ".join(erros))
    agora = clock.now()
    novas = 0
    for p, blocos in fotos:
        foto = _foto_da_pagina(p, blocos)
        ultima = env["site.pagina_versao"].search(Filter.eq("pagina_id", p.id), order="numero desc", limit=1)
        if ultima and ultima.dados == foto and ultima.slug == p.slug:
            continue                                  # nada mudou desde a última versão: não cria versão à toa
        env["site.pagina_versao"].create({"site_id": site.id, "pagina_id": p.id,
                                          "numero": (ultima.numero if ultima else 0) + 1, "slug": p.slug,
                                          "dados": foto, "publicado_em": agora})
        novas += 1
    site.write({"estado": "publicado", "publicado_em": agora})
    return {"paginas": len(paginas), "versoes_novas": novas}


def _titulo_do_contato(escolhas: dict, atual: str) -> str:
    """Título do bloco de contato conforme o que o site recebe: agendamento, orçamento ou os dois."""
    if escolhas.get("agendamento") and escolhas.get("orcamento"):
        return "Agende seu horário ou peça um orçamento"
    if escolhas.get("agendamento"):
        return "Agende seu horário"
    if escolhas.get("orcamento"):
        return "Peça seu orçamento"
    return atual


def aplicar_modelo(env, site, codigo: str, escolhas: dict | None = None) -> int:
    """Copia as páginas do modelo para o site (com endereços livres). Não apaga o que já existe.

    Com ``escolhas`` (respostas do assistente): aplica as cores, a marca e o que o site oferece. Sem vender, não entram
    as páginas nem os blocos de produtos. Sem ``escolhas``, copia tudo como o modelo traz.
    """
    modelo = env["site.modelo"].search(Filter.eq("codigo", codigo), limit=1)
    if not modelo:
        raise ValueError("Modelo não encontrado.")
    tema = modelo.dados.get("tema") or {}
    if tema:                                                   # o modelo traz o visual: cores, fonte, cantos e topo
        site.write({"tema": codigo, "cor_principal": B.validar_cor(tema.get("cor_principal"), "#0062CC"),
                    "cor_apoio": B.validar_cor(tema.get("cor_apoio"), "#E5F0FC"),
                    "cor_destaque": B.validar_cor(tema.get("cor_destaque"), "#0062CC"),
                    "cor_fundo": B.validar_cor(tema.get("cor_fundo"), "#FFFFFF"),
                    "cor_texto": B.validar_cor(tema.get("cor_texto"), "#1D1D1F"),
                    "fonte": tema.get("fonte", "sistema"), "cantos": tema.get("cantos", "arredondado"),
                    "hero": tema.get("hero", "solido")})
    vende = False
    if escolhas is not None:
        vende = bool(escolhas.get("vende_pelo_site"))
        site.write({"marca": escolhas.get("marca", "logo"), "vende_pelo_site": vende,
                    "agendamento": bool(escolhas.get("agendamento")), "orcamento": bool(escolhas.get("orcamento")),
                    "mostrar_whatsapp": bool(escolhas.get("mostrar_whatsapp")),
                    "cor_principal": B.validar_cor(escolhas.get("cor_principal"), site.cor_principal),
                    "cor_destaque": B.validar_cor(escolhas.get("cor_destaque"), site.cor_destaque)})
    base_ordem = max([p.ordem or 0 for p in paginas_do_site(env, site)] or [0])
    criadas = 0
    for pdef in modelo.dados["paginas"]:
        if escolhas is not None and not vende and pdef["slug"] in ("produtos", "loja"):
            continue                                            # sem vender pelo site, não há página de produtos
        criadas += 1
        slug = _slug_da_pagina_livre(env, site.id, B.slugify(pdef["slug"]))
        pagina = env["site.pagina"].create({"site_id": site.id, "titulo": pdef["titulo"], "slug": slug,
                                            "ordem": base_ordem + criadas * 10, "estado": "rascunho"})
        ordem = 0
        for bdef in pdef["blocos"]:
            if escolhas is not None and not vende and bdef["tipo"] == "produtos":
                continue
            conteudo = dict(bdef["conteudo"])
            if escolhas is not None and bdef["tipo"] == "contato":
                conteudo["titulo"] = _titulo_do_contato(escolhas, conteudo.get("titulo", ""))
            ordem += 10
            env["site.bloco"].create({"pagina_id": pagina.id, "ordem": ordem, "tipo": bdef["tipo"],
                                      "colunas": bdef.get("colunas", 1), "conteudo": conteudo})
    return criadas
