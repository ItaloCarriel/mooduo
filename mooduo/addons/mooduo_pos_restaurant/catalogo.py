"""O cardápio nasce do catálogo: produto de venda e categoria (com foto) são cadastrados lá, aqui só se completa o prato.

* O **item do cardápio** liga um produto do catálogo. Nome, preço (o de hoje, com promoção), categoria e situação vêm do produto
  e acompanham quando ele muda; aqui ficam estação, ficha do prato, fotos extras, disponibilidade e códigos de aplicativos.
* A **categoria do cardápio** é a categoria do catálogo (nome, ordem e foto). Ela é criada sozinha quando o primeiro prato dela entra.
* A foto do produto vale como foto principal do prato enquanto o prato não tiver foto própria.

Item sem produto continua funcionando (pratos antigos e lançamentos avulsos), mas o cadastro novo pede o produto.
"""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Filter
from mooduo.orm.registry import post_write_hooks

CAMPOS_DO_PRODUTO = {"nome", "preco_base", "em_promocao", "preco_promocao", "promocao_inicio", "promocao_fim", "categoria_id", "ativo",
                     "imagem"}
CAMPOS_DA_CATEGORIA = {"nome", "sequencia"}


def categoria_do_cardapio(env, categoria_catalogo_id):
    """Categoria do cardápio ligada à do catálogo; cria quando ainda não existe e atualiza nome e ordem."""
    if not categoria_catalogo_id:
        return None
    cat = env["catalogo.categoria"].browse([categoria_catalogo_id])
    if not cat:
        return None
    vals = {"nome": cat.nome, "sequencia": cat.sequencia if cat.sequencia is not None else 10}
    achada = env["rest.categoria"].search(Filter.eq("categoria_catalogo_id", categoria_catalogo_id), limit=1)
    if achada:
        if any(getattr(achada, k) != v for k, v in vals.items()):
            achada.write(vals)
        return achada
    return env["rest.categoria"].create({**vals, "categoria_catalogo_id": categoria_catalogo_id})


def _preco(produto) -> Decimal:
    try:
        return Decimal(str(produto.preco_venda_atual if produto.preco_venda_atual is not None else produto.preco_base or 0))
    except Exception:  # noqa: BLE001
        return Decimal(str(produto.preco_base or 0))


def valores_do_produto(env, produto, item=None) -> dict:
    """O que o produto manda no item do cardápio."""
    cat = categoria_do_cardapio(env, produto.categoria_id)
    vals = {"nome": produto.nome, "preco": _preco(produto), "categoria_id": cat.id if cat else None}
    if not produto.ativo:
        vals["ativo"] = False                         # produto desativado sai do cardápio; reativar o prato é decisão do restaurante
    propria = bool(item and getattr(item, "tem_foto", False))
    vals["tem_foto"] = bool(propria or produto.imagem)
    return vals


def _hook_do_item(model, vals, rec):
    pid = vals.get("produto_id") if "produto_id" in vals else (rec.produto_id if rec is not None and len(rec) == 1 else None)
    if not pid:
        return vals
    env = model.env
    produto = env["core.produto"].browse([pid])
    if not produto:
        return vals
    item = rec if (rec is not None and len(rec) == 1) else None
    vals.update(valores_do_produto(env, produto, item))
    return vals


def sincronizar_do_produto(env, produtos) -> int:
    """Produto mudou: os pratos ligados a ele acompanham."""
    n = 0
    ids = [p.id for p in produtos]
    if not ids:
        return 0
    for item in env["rest.item"].search(Filter.in_("produto_id", ids), limit=2000):
        produto = env["core.produto"].browse([item.produto_id])
        novo = valores_do_produto(env, produto, item)
        if any(getattr(item, k) != v for k, v in novo.items()):
            item.write(novo)
            n += 1
    return n


def trazer_do_catalogo(env, categoria_ids: list | None = None, sem_categoria: bool = False) -> int:
    """Cria os pratos dos produtos ativos do catálogo (das categorias escolhidas) que ainda não estão no cardápio."""
    ja = {i.produto_id for i in env["rest.item"].search(Filter.TRUE, limit=5000) if i.produto_id}
    criados = 0
    for p in env["core.produto"].search(Filter.eq("ativo", True), order="nome", limit=2000):
        if p.id in ja:
            continue
        cat = p.categoria_id
        if cat is None and not sem_categoria:
            continue
        if cat is not None and categoria_ids is not None and cat not in categoria_ids:
            continue
        env["rest.item"].create({"produto_id": p.id, "estacao": "cozinha"})
        criados += 1
    return criados


def resumo_do_catalogo(env) -> list[dict]:
    """Por categoria: quantos produtos há no catálogo e quantos já estão no cardápio."""
    ligados = {i.produto_id for i in env["rest.item"].search(Filter.TRUE, limit=5000) if i.produto_id}
    por = {}
    for p in env["core.produto"].search(Filter.eq("ativo", True), limit=5000):
        c = por.setdefault(p.categoria_id, {"total": 0, "no_cardapio": 0})
        c["total"] += 1
        c["no_cardapio"] += 1 if p.id in ligados else 0
    nomes = {c.id: c for c in env["catalogo.categoria"].search(Filter.TRUE, order="sequencia, nome", limit=500)}
    saida = [{"id": cid, "nome": nomes[cid].nome, "tem_foto": bool(nomes[cid].imagem), **dados}
             for cid, dados in por.items() if cid in nomes]
    saida.sort(key=lambda x: (nomes[x["id"]].sequencia or 0, x["nome"]))
    sem = por.get(None)
    if sem:
        saida.append({"id": None, "nome": "Sem categoria", "tem_foto": False, **sem})
    return saida


def _depois_de_gravar(records, action) -> None:
    nome = getattr(records, "_name", "")
    if nome not in ("core.produto", "catalogo.categoria") or action == "criado" or not records:
        return
    if "categoria_catalogo_id" not in records.env["rest.categoria"]._fields:
        return
    tocados = set(getattr(records, "_touched", ()) or ())
    env = records.env
    if nome == "core.produto":
        if tocados and not (tocados & CAMPOS_DO_PRODUTO):
            return
        sincronizar_do_produto(env, list(records))
    else:
        if tocados and not (tocados & CAMPOS_DA_CATEGORIA):
            return
        for c in records:
            categoria_do_cardapio(env, c.id)


def instalar() -> None:
    from mooduo.orm import registry

    item = registry.get("rest.item")
    if _hook_do_item not in item._vals_hooks:
        item._vals_hooks.append(_hook_do_item)
    if _depois_de_gravar not in post_write_hooks:
        post_write_hooks.append(_depois_de_gravar)


__all__ = ["categoria_do_cardapio", "sincronizar_do_produto", "trazer_do_catalogo", "resumo_do_catalogo"]
