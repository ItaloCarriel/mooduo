"""Serviço da loja de roupas (Fase A): gerar variações a partir da grade e avisar estoque mínimo por variação.

Tudo roda na transação de quem chama: ou nascem todas as variações (com o produto e os eventos de cada uma), ou nenhuma.
O estoque não tem tabela própria: o saldo da variação é a soma de ``estoque_movimento`` do produto dela, na empresa.
"""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Filter

from . import models as _loja  # noqa: F401  (registra os modelos)
from .models import codigo_sku

ZERO = Decimal("0")
# Do modelo para o produto de cada variação nova (mesmos nomes de campo do Cadastro de Produto).
CAMPOS_HERDADOS = ("categoria_id", "ncm_id", "grupo_tributacao_id")


class LojaErro(ValueError):
    pass


def _ordem_da_grade(modelo, tipo: str) -> list[str]:
    linhas = modelo.env["loja.grade"].search(
        Filter.and_(Filter.eq("modelo_id", modelo.id), Filter.eq("tipo", tipo)), order="sequencia, id", limit=1000)
    return [g.valor for g in linhas]


def _escolhidos(da_grade: list[str], pedidos, rotulo: str) -> list[str]:
    if pedidos is None:
        return da_grade
    por_codigo = {codigo_sku(v): v for v in da_grade}
    fora = [p for p in pedidos if codigo_sku(p) not in por_codigo]
    if fora:
        raise LojaErro(f"{rotulo} fora da grade do modelo: {', '.join(str(f) for f in fora)}.")
    return list(dict.fromkeys(por_codigo[codigo_sku(p)] for p in pedidos))


def _sku_livre(env, base: str) -> str:
    """O SKU ``base`` ou, se já existe um produto visível na empresa com ele, ``base-2``, ``base-3``…

    "Visível" inclui os produtos compartilhados do grupo: o operador não pode ter dois itens com o mesmo código."""
    rows = env.conn.execute(
        "SELECT upper(sku) FROM core_produto WHERE deleted_at IS NULL AND (company_id = %s OR company_id IS NULL)"
        " AND (upper(sku) = %s OR upper(sku) LIKE %s)", (env.company_id, base, base + "-%")).fetchall()
    usados = {r[0] for r in rows}
    if base not in usados:
        return base
    n = 2
    while f"{base}-{n}" in usados:
        n += 1
    return f"{base}-{n}"


def gerar_variacoes(env, modelo_id, *, cores=None, tamanhos=None, estoque_minimo=None) -> dict:
    """Cria, na empresa ativa, uma variação para cada cor × tamanho da grade do modelo que ainda não existe.

    Cada variação nova ganha um ``core.produto`` da empresa com SKU ``REFERENCIA-COR-TAMANHO`` (único na empresa: se o
    código já está em uso, recebe ``-2``, ``-3``…), o nome, o preço, a categoria, o NCM e o grupo de tributação do
    modelo (que traz CFOP, CST e PIS/COFINS da NFC-e), e o estoque mínimo informado (ou o sugerido no modelo). Repetir não duplica: o que já existe volta em ``existentes``.

    ``cores``/``tamanhos`` limitam a geração a parte da grade. Devolve ``{"criadas": [...], "existentes": [...]}``.
    """
    if env.company_id is None:
        raise LojaErro("Escolha a empresa antes de gerar as variações: SKU e estoque são de cada empresa.")
    modelo = env["loja.modelo"].browse(modelo_id) if modelo_id else env["loja.modelo"].browse([])
    if not modelo:
        raise LojaErro("Modelo não encontrado nesta empresa.")
    cores_ = _escolhidos(_ordem_da_grade(modelo, "cor"), cores, "Cor")
    tamanhos_ = _escolhidos(_ordem_da_grade(modelo, "tamanho"), tamanhos, "Tamanho")
    if not cores_ or not tamanhos_:
        raise LojaErro(f"A grade do modelo {modelo.nome} precisa de pelo menos uma cor e um tamanho.")
    minimo = Decimal(str(estoque_minimo)) if estoque_minimo not in (None, "") else Decimal(str(modelo.estoque_minimo or 0))
    if minimo < ZERO:
        raise LojaErro("O estoque mínimo não pode ser negativo.")

    # Uma geração por vez na empresa: duas abas gerando juntas não escolhem o mesmo SKU.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext('loja_roupas.sku:' || %s::text))", (str(env.company_id),))
    existentes = {(codigo_sku(v.cor), codigo_sku(v.tamanho)): v for v in env["loja.variacao"].search(
        Filter.and_(Filter.eq("modelo_id", modelo.id), Filter.eq("company_id", env.company_id)), limit=100000)}

    criadas, ja = [], []
    for cor in cores_:
        for tam in tamanhos_:
            chave = (codigo_sku(cor), codigo_sku(tam))
            if chave in existentes:
                ja.append(existentes[chave])
                continue
            sku = _sku_livre(env, f"{modelo.referencia}-{chave[0]}-{chave[1]}")
            vals = {"company_id": env.company_id, "sku": sku, "nome": f"{modelo.nome} {cor} {tam}",
                    "preco_base": Decimal(str(modelo.preco_base or 0)), "estoque_minimo": minimo}
            for campo in CAMPOS_HERDADOS:
                if getattr(modelo, campo):
                    vals[campo] = getattr(modelo, campo)
            # O grupo entra pelo mesmo campo do Cadastro de Produto: o hook do catálogo (produto_vals_hook) copia dele
            # CFOP, CST/CSOSN (alinhado ao regime da empresa), PIS/COFINS e IBS/CBS. Sem grupo, vale a do NCM.
            produto = env["core.produto"].create(vals)
            criadas.append(env["loja.variacao"].create({
                "company_id": env.company_id, "modelo_id": modelo.id, "produto_id": produto.id,
                "cor": cor, "tamanho": tam}))
    return {"criadas": criadas, "existentes": ja}


def _saldos(env, produto_ids) -> dict:
    if not produto_ids:
        return {}
    rows = env.conn.execute(
        "SELECT produto_id, coalesce(sum(quantidade), 0) FROM estoque_movimento"
        " WHERE company_id = %s AND produto_id = ANY(%s::uuid[]) GROUP BY produto_id",
        (env.company_id, [str(p) for p in produto_ids])).fetchall()
    return {r[0]: Decimal(r[1]) for r in rows}


def saldo_variacao(env, variacao) -> Decimal:
    """Saldo da variação na empresa ativa: a soma dos movimentos de estoque do produto dela."""
    return _saldos(env, [variacao.produto_id]).get(variacao.produto_id, ZERO)


def variacoes_abaixo_do_minimo(env, modelo_id=None) -> list[dict]:
    """Variações da empresa ativa com estoque mínimo definido e saldo que chegou nele ou ficou abaixo.

    Mesma regra do aviso do Estoque (``mooduo_estoque.servico._baixo``): mínimo > 0 e saldo ≤ mínimo. A lista vem da
    mais crítica (maior falta) para a menos."""
    if env.company_id is None:
        raise LojaErro("Escolha a empresa: o estoque é de cada empresa.")
    cond = [Filter.eq("company_id", env.company_id)]
    if modelo_id:
        cond.append(Filter.eq("modelo_id", modelo_id))
    variacoes = list(env["loja.variacao"].search(Filter.and_(*cond), limit=100000))
    if not variacoes:
        return []
    produtos = {p.id: p for p in env["core.produto"].browse([v.produto_id for v in variacoes])}
    modelos = {m.id: m for m in env["loja.modelo"].browse(list({v.modelo_id for v in variacoes}))}
    saldos = _saldos(env, list(produtos))
    out = []
    for v in variacoes:
        p = produtos.get(v.produto_id)
        if p is None or not p.ativo:
            continue
        minimo = Decimal(str(p.estoque_minimo or 0))
        saldo = saldos.get(p.id, ZERO)
        if minimo > ZERO and saldo <= minimo:
            m = modelos.get(v.modelo_id)
            out.append({"variacao_id": v.id, "modelo_id": v.modelo_id, "modelo": m.nome if m else None,
                        "cor": v.cor, "tamanho": v.tamanho, "produto_id": p.id, "sku": p.sku,
                        "saldo": saldo, "minimo": minimo, "falta": minimo - saldo})
    out.sort(key=lambda r: (-r["falta"], r["modelo"] or "", r["cor"], r["tamanho"]))
    return out
