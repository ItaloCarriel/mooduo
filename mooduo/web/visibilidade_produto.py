"""Visibilidade das opções operacionais na ficha de Produto."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from ..addons.mooduo_core import segmentos
from ..modules.installer import instalados


def adequar(env, root, ctx=None):
    """Use a mesma arquitetura na tela e no POST, sem tocar nos campos do modelo.

    As marcas ficam no XML original para heranças e inspeção no Studio.
    A poda só acontece depois de resolver as visões, com a empresa ativa
    da tela (a mesma regra que liga ou desliga os módulos nos menus).
    """
    ativos = instalados(env.conn) - segmentos.desligados(env.conn, env.company_id)
    ctx = ctx or {}
    pode_compartilhar = bool(ctx.get("user", {}).get("is_admin") and len(ctx.get("all_company_ids", ())) > 1)

    def podar(pai):
        tinha_filhos = bool(len(pai))
        for no in list(pai):
            exige = (no.get("produto_modulos") or "").split(",")
            if (no.get("produto_legado") == "1" or (exige[0] and not ativos.intersection(exige))
                    or (no.get("produto_compartilhamento") == "1" and not pode_compartilhar)):
                pai.remove(no)
                continue
            if no.tag == "field" and no.get("name") == "ativo" and no.get("string") == "Ativo":
                if ativos.intersection({"mooduo_pos_retail", "mooduo_pos_restaurant"}):
                    no.set("string", "Ativo (aparece no caixa)")
            mudou = podar(no)
            # Só retira contêineres esvaziados por este recorte, não âncoras do Studio.
            if mudou and no.tag in {"group", "page", "notebook"} and len(no) == 0:
                pai.remove(no)
        return tinha_filhos and not len(pai)

    podar(root)
    return root


def _modulo_loja(env, ctx):
    if not ctx["user"].get("is_admin") or not env.company_id:
        return None, None
    if not {"mooduo_website", "mooduo_ecommerce"} <= instalados(env.conn):
        return None, None
    from ..addons.mooduo_ecommerce import servico as loja
    from ..addons.mooduo_website.servico import site_da_empresa

    return (loja, site_da_empresa(env)) if loja.instalada(env) else (None, None)


def loja_do_produto(env, ctx, rec):
    """Devolve só metadados da publicação editável, sob as mesmas regras do módulo Site."""
    loja, site = _modulo_loja(env, ctx)
    if loja is None:
        return None
    if not rec:
        return {"orientacao": "Salve o produto antes de configurar a publicação na loja."}
    if rec.company_id != env.company_id:
        return {"orientacao": "Somente produtos da empresa ativa podem ser publicados nesta loja."}
    if not site:
        return {"orientacao": "Crie o site da empresa para publicar este produto."}
    itens = loja.catalogo(env, site, produtos=[rec.id], limite=1)
    if not itens:
        return None
    from ..addons.mooduo_ecommerce import midias_produto

    item = itens[0]
    slots = midias_produto.slots(env, site, rec.id)
    return {"slots": [slots.get(i) for i in range(midias_produto.SLOTS)], "produto_id": rec.id, "url": f"/site/ecommerce/produtos/{rec.id}", "url_salvar": f"/produtos/{rec.id}/publicacao-loja",
            "categorias": loja.categorias(env, site), "categoria_id": item["categoria_id"],
            "descricao": item["descricao"],
            "publicado": bool(item["publicado"] and item["ativo"] and (item["preco_base"] or 0) > 0 and site.no_ar),
            "marcado": bool(item["publicado"]), "com_foto": bool(item["imagem_id"])}


def adicionar_pagina_loja(root):
    """O editor tem o próprio POST para não misturar publicação e edição do catálogo."""
    notebook = root.find(".//notebook")
    if notebook is None:
        sheet = root.find("./sheet")
        if sheet is None:
            return
        notebook = ET.SubElement(sheet, "notebook")
    if notebook.find("./page[@name='ecommerce']") is None:
        pagina = ET.SubElement(notebook, "page", {"name": "ecommerce", "string": "E-commerce"})
        ET.SubElement(pagina, "div", {"widget": "produto_ecommerce"})
