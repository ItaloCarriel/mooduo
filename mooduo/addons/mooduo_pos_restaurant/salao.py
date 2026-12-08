"""Salão: mapa das mesas, QR da mesa e o pedido que o cliente faz pelo celular.

O pedido do cliente entra na comanda da mesa como item "novo" (origem "cliente"). Ele só vai para a cozinha quando o
garçom clica em "Enviar à cozinha", que é a aprovação. Mesa, QR e cardápio são da empresa do código; o código da mesa é
aleatório e pode ser trocado (o QR impresso antes deixa de valer).
"""

from __future__ import annotations

import secrets
from decimal import Decimal

from mooduo import clock
from mooduo.orm import Filter

from .pizza import tamanhos_do_item
from .servico import (
    RestauranteErro,
    _d,
    abrir_comanda,
    adicionar_item,
    avisar_kds,
    etiquetas_do_item,
    item_disponivel_agora,
)

MAX_QTD_CLIENTE = 10
MAX_PENDENTES_CLIENTE = 20


def _cfg(env, chave: str):
    from ..mooduo_settings.models import get_value

    try:
        return get_value(env, "restaurante." + chave)
    except Exception:  # noqa: BLE001
        return None


def cardapio_disponivel(env) -> list[tuple[str, list[dict]]]:
    """Itens que podem ser pedidos agora, por categoria, com os grupos de modificadores e as opções ativas."""
    cats = {c.id: c.nome for c in env["rest.categoria"].search(Filter.eq("ativo", True), order="sequencia, nome", limit=200)}
    from .midia import versoes_das_fotos

    itens = []
    agora = [it for it in env["rest.item"].search(Filter.eq("ativo", True), order="nome", limit=500) if item_disponivel_agora(it)]
    versoes = versoes_das_fotos(env, [it.id for it in agora if it.tem_foto])
    for it in agora:
        grupos = []
        for lig in env["rest.item_grupo"].search(Filter.eq("item_id", it.id), order="sequencia, id", limit=50):
            g = env["rest.grupo_mod"].browse([lig.grupo_id])
            if not g.ativo:
                continue
            ops = [{"id": m.id, "nome": m.nome, "extra": m.preco_extra}
                   for m in env["rest.modificador"].search(Filter.and_(Filter.eq("grupo_id", g.id), Filter.eq("ativo", True)),
                                                           order="sequencia, nome", limit=100)]
            grupos.append({"id": g.id, "nome": g.nome, "minimo": g.minimo, "maximo": g.maximo, "opcoes": ops})
        et = etiquetas_do_item(it)
        itens.append({"id": it.id, "nome": it.nome, "preco": it.preco, "descricao": it.descricao or "",
                      "categoria": cats.get(it.categoria_id, "Sem categoria"), "grupos": grupos,
                      "foto": bool(it.tem_foto), "n_fotos": it.n_fotos or 0, "v": versoes.get(it.id, ""),
                      "tempo": it.tempo_preparo or None, "porcao": it.porcao or "", "calorias": it.calorias or None,
                      "ingredientes": it.ingredientes or "", "contem": et["contem"], "dieta": et["dieta"], "alcool": et["alcool"],
                      "pizza": bool(it.pizza), "meio_a_meio": bool(it.meio_a_meio and it.pizza),
                      "tamanhos": tamanhos_do_item(it) if it.pizza else []})
    ordem = list(dict.fromkeys(list(cats.values()) + ["Sem categoria"]))
    por_cat = [(c, [i for i in itens if i["categoria"] == c]) for c in ordem]
    return [(c, lista) for c, lista in por_cat if lista]


def fotos_das_categorias(env) -> dict:
    """Nome da categoria do cardápio → id da categoria do catálogo, só das que têm foto."""
    saida = {}
    for c in env["rest.categoria"].search(Filter.eq("ativo", True), limit=200):
        if c.categoria_catalogo_id and env["catalogo.categoria"].browse([c.categoria_catalogo_id]).imagem:
            saida[c.nome] = c.categoria_catalogo_id
    return saida


def comanda_aberta_da_mesa(env, mesa_id):
    return env["rest.comanda"].search(Filter.and_(Filter.eq("mesa_id", mesa_id), Filter.eq("estado", "aberta")), limit=1)


def mapa(env) -> list[dict]:
    """Mesas na ordem do mapa, com a situação: livre ou ocupada (comanda, total e pedidos do cliente à espera)."""
    saida = []
    for m in env["rest.mesa"].search(Filter.eq("ativo", True), order="linha, coluna, nome", limit=500):
        c = comanda_aberta_da_mesa(env, m.id)
        esperando = 0
        if c:
            esperando = env["rest.comanda_item"].search_count(Filter.and_(
                Filter.eq("comanda_id", c.id), Filter.eq("origem", "cliente"), Filter.eq("estado", "novo")))
        saida.append({"id": m.id, "nome": m.nome, "lugares": m.lugares, "coluna": m.coluna or 0, "linha": m.linha or 0,
                      "area_id": m.area_id,
                      "comanda_id": c.id if c else None, "comanda": c.nome if c else "", "total": c.total if c else Decimal("0"),
                      "esperando": esperando, "chamado": m.chamado_motivo if m.chamado_em else None,
                      "chamado_min": int((clock.now() - m.chamado_em).total_seconds() // 60) if m.chamado_em else 0})
    # sem posição: preenche os vazios do mapa pela ordem do nome
    for area in {x["area_id"] for x in saida}:
        da_area = [x for x in saida if x["area_id"] == area]
        ocupados = {(x["linha"], x["coluna"]) for x in da_area if x["linha"] and x["coluna"]}
        livres = ((r, c) for r in range(1, 100) for c in range(1, 7) if (r, c) not in ocupados)
        for x in da_area:
            if not (x["linha"] and x["coluna"]):
                x["linha"], x["coluna"] = next(livres)
    return saida


def mapa_por_area(env) -> list[dict]:
    """O mapa dividido por área do salão. Sem nenhuma área cadastrada, uma só seção sem título."""
    mesas = mapa(env)
    areas = list(env["rest.area"].search(Filter.eq("ativo", True), order="sequencia, nome", limit=100))
    if not areas:
        return [{"id": None, "nome": None, "mesas": mesas}]
    saida = []
    for a in areas:
        mm = [m for m in mesas if m["area_id"] == a.id]
        saida.append({"id": a.id, "nome": a.nome, "mesas": mm})
    soltas = [m for m in mesas if m["area_id"] not in {a.id for a in areas}]
    if soltas:
        saida.append({"id": None, "nome": "Sem área", "mesas": soltas})
    return saida


def gerar_mesas(env, quantidade: int, prefixo: str = "Mesa", lugares: int = 4, por_fileira: int = 6, inicio: int | None = None,
                area_id=None, nova_area: str = "") -> list:
    """Cria várias mesas de uma vez, numeradas em sequência e já colocadas no mapa (depois das que existem)."""
    from .servico import RestauranteErro

    if not 1 <= quantidade <= 100:
        raise RestauranteErro("Gere de 1 a 100 mesas por vez.")
    if not 1 <= lugares <= 30:
        raise RestauranteErro("Lugares por mesa: de 1 a 30.")
    por_fileira = max(1, min(por_fileira, 6))
    prefixo = (prefixo or "Mesa").strip()[:40] or "Mesa"
    existentes = list(env["rest.mesa"].search(Filter.eq("ativo", True), limit=1000))
    nomes = {m.nome for m in existentes}
    if inicio is None:                                    # continua a numeração: Mesa 1…Mesa 8 → a próxima é a Mesa 9
        usados = [int(m.nome[len(prefixo):].strip()) for m in existentes
                  if m.nome.startswith(prefixo) and m.nome[len(prefixo):].strip().isdigit()]
        inicio = max(usados, default=0) + 1
    nova_area = (nova_area or "").strip()[:60]
    if nova_area:                                         # a área nova nasce junto, com a ordem depois das que existem
        ja = env["rest.area"].search(Filter.eq("nome", nova_area), limit=1)
        if ja:
            area_id = ja.id
        else:
            ordem = max((a.sequencia or 0 for a in env["rest.area"].search(Filter.TRUE, limit=200)), default=0) + 10
            area_id = env["rest.area"].create({"nome": nova_area, "sequencia": ordem}).id
    elif area_id and not env["rest.area"].browse([area_id]):
        raise RestauranteErro("Área do salão não encontrada.")
    ocupadas = [x for x in mapa(env) if x["area_id"] == (area_id or None)]
    linha0 = max((x["linha"] for x in ocupadas), default=0) + 1
    criadas, n = [], inicio
    while len(criadas) < quantidade:
        nome = f"{prefixo} {n}"
        n += 1
        if nome in nomes:
            continue
        i = len(criadas)
        criadas.append(env["rest.mesa"].create({"nome": nome, "lugares": lugares, "linha": linha0 + i // por_fileira,
                                                "coluna": 1 + i % por_fileira, "area_id": area_id or None}))
    return criadas


def abrir_mesa(env, mesa_id):
    """Comanda aberta da mesa; abre uma se não houver."""
    c = comanda_aberta_da_mesa(env, mesa_id)
    if c:
        return c
    c = abrir_comanda(env, tipo="salao", mesa_id=mesa_id)
    avisar_kds(env)
    return c


def novo_codigo(env, mesa_id) -> str:
    mesa = env["rest.mesa"].browse([mesa_id])
    if not mesa:
        raise RestauranteErro("Mesa não encontrada.")
    codigo = secrets.token_urlsafe(16)
    mesa.write({"token": codigo})
    return codigo


def mesa_por_codigo(env, codigo: str):
    if not codigo or len(codigo) > 80:
        return None
    mesa = env["rest.mesa"].search(Filter.eq("token", codigo), limit=1)
    return mesa if mesa and mesa.ativo else None


def url_da_mesa(env, mesa, base: str = "") -> str:
    from ..mooduo_settings.models import endereco_publico

    raiz = endereco_publico(env, "restaurante.url_publica", base=base)[0]
    return f"{raiz}/m/{env.company_id}/{mesa.token}"


def pedido_do_cliente(env, mesa, item_id, *, quantidade=1, modificadores=None, observacao: str = ""):
    """Item pedido pelo cliente: vai para a comanda da mesa como "novo", à espera do garçom."""
    if not _cfg(env, "pedido_pelo_cliente"):
        raise RestauranteErro("Esta casa não aceita pedido pelo QR. Chame o garçom.")
    qtd = _d(quantidade)
    if qtd <= 0 or qtd > MAX_QTD_CLIENTE:
        raise RestauranteErro(f"Peça de 1 a {MAX_QTD_CLIENTE} unidades por vez.")
    comanda = comanda_aberta_da_mesa(env, mesa.id)
    if comanda:
        espera = env["rest.comanda_item"].search_count(Filter.and_(
            Filter.eq("comanda_id", comanda.id), Filter.eq("origem", "cliente"), Filter.eq("estado", "novo")))
        if espera >= MAX_PENDENTES_CLIENTE:
            raise RestauranteErro("Há muitos pedidos esperando o garçom. Chame o garçom para confirmar.")
    else:
        comanda = abrir_comanda(env, tipo="salao", mesa_id=mesa.id)
    linha = adicionar_item(env, comanda.id, item_id, quantidade=qtd, modificadores=modificadores,
                           observacao=(observacao or "").strip()[:120], origem="cliente")
    avisar_kds(env)
    return linha


def pedidos_da_mesa(env, mesa) -> list[dict]:
    """O que a mesa já pediu (sem preços de outros, só descrição e situação), para o cliente acompanhar."""
    c = comanda_aberta_da_mesa(env, mesa.id)
    if not c:
        return []
    nomes = {"novo": "Aguardando o garçom", "enviado": "Enviado à cozinha", "preparando": "Preparando", "pronto": "Pronto",
             "entregue": "Entregue"}
    return [{"descricao": i.descricao, "quantidade": f"{i.quantidade.normalize():f}", "situacao": nomes[i.estado]}
            for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c.id), order="sequencia, id", limit=200)
            if i.estado != "cancelado"]
