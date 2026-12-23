"""Preço promocional de mercadorias do catálogo publicado.

O checkout usa apenas condições que pode verificar: o cupom informado e as
quantidades reais. Grupo de cliente ERP e forma pgto.forma não são presumidos
a partir do e-mail ou do identificador de pagamento público da loja.
"""
from __future__ import annotations

from decimal import Decimal

from mooduo import clock
from ..mooduo_catalogo import promocoes_uso as uso
from ..mooduo_catalogo.promocoes import Contexto, Item, dinheiro
from ..mooduo_catalogo.promocoes_precos import preco_legado

PRECISAO = Decimal("0.000001")


def contexto(env, cupom=""):
    return Contexto(str(env.company_id), "ecommerce", clock.now(), cupom=cupom)


def ativos(env):
    return bool(env.conn.execute(
        "SELECT 1 FROM catalogo_promocao WHERE company_id=%s AND estado='liberada' "
        "AND canal_ecommerce AND inicio<=%s AND fim>%s LIMIT 1", (env.company_id, clock.now(), clock.now())).fetchone())


def itens(env, linhas):
    """Constrói o contexto com custo e categoria internos, não dados do browser."""
    ids = [p["id"] for p in linhas]
    dados = env.conn.execute(
        "SELECT id,categoria_id,coalesce(nullif(custo_medio_compra,0),nullif(valor_compra,0)), "
        "em_promocao,preco_promocao,promocao_inicio,promocao_fim "
        "FROM core_produto WHERE company_id=%s AND id=ANY(%s::uuid[]) AND ativo AND deleted_at IS NULL",
        (env.company_id, ids)).fetchall()
    mapa = {pid: (cat, custo, {"em_promocao": ativa, "preco_promocao": preco,
                              "promocao_inicio": ini, "promocao_fim": fim})
            for pid, cat, custo, ativa, preco, ini, fim in dados}
    if len(mapa) != len(ids):
        raise ValueError("O catálogo mudou. Atualize seu carrinho.")
    entrada = []
    for p in linhas:
        cat, custo, cadastro = mapa[p["id"]]
        preco, legado = preco_legado(p["preco_base"], cadastro, clock.hoje(env))
        entrada.append(Item(str(p["id"]), str(p["id"]), str(cat or ""), Decimal(p.get("quantidade", 1)),
                            preco, custo if (custo or 0) > 0 else None, bloqueado=legado))
    return entrada


def precos_unitarios(env, linhas):
    """Indicação de preço para uma unidade, nunca promete a última cota."""
    if not linhas:
        return
    contexto_atual = contexto(env)
    entrada = itens(env, linhas)
    if not ativos(env) and not any(i.bloqueado for i in entrada):
        return
    for resultado, p in zip(uso.prever_independentes(env, entrada, contexto_atual), linhas):
        if resultado.liquido < p["preco_base"] and not resultado.brindes:
            p["preco_promocional"] = resultado.liquido


def calcular(env, linhas, cupom=""):
    if not linhas:
        return None, None
    entrada = itens(env, linhas)
    if not ativos(env) and not any(i.bloqueado for i in entrada):
        return None, None
    resultado = uso.prever(env, entrada, contexto(env, cupom))
    if resultado.brindes:
        # Brinde exige um fluxo fiscal/estoque próprio; não inserir linha zero.
        # Enquanto não houver adaptador não aplicar esse benefício no checkout.
        return None, None
    for p in linhas:
        total = resultado.totais_itens[str(p["id"])]
        if total < p["total"]:
            p["desconto_promocao"] = p["total"] - total
            p["preco_final"] = (total / p["quantidade"]).quantize(PRECISAO)
            p["total"] = total
    return entrada, resultado


def validar_precisao(linhas):
    """O pedido ERP usa preço unitário de seis casas; confira antes da cobrança."""
    valores = [(Decimal(p.get("preco_final", p["preco_base"])) * Decimal(p["quantidade"]), p["total"])
               for p in linhas]
    if (any(dinheiro(a) != b for a, b in valores)
            or dinheiro(sum(a for a, _ in valores)) != sum(b for _, b in valores)):
        raise ValueError("Não foi possível representar o desconto com precisão. Atualize o carrinho.")


def reservar(env, pid, linhas, entrada, resultado, cupom=""):
    if resultado is None:
        return
    validar_precisao(linhas)
    if not resultado.descontos:
        return
    reserva = uso.reservar(env, str(pid), entrada, contexto(env, cupom), total_esperado=resultado.liquido)
    totais = {str(p["id"]): p["total"] for p in linhas}
    if any(Decimal(reserva["snapshot"]["totais_itens"][pid]) != total for pid, total in totais.items()):
        raise ValueError("Os descontos mudaram. Atualize o carrinho.")


def finalizar(env, pedido_id, destino):
    """Após confirmação do pagamento ou cancelamento manual sem cobrança.

    Pedidos históricos não têm reserva promocional e permanecem inalterados.
    A confirmação do provedor e seu valor integral são verificados no chamador.
    """
    row = env.conn.execute(
        "SELECT u.estado,p.subtotal,p.venda_id FROM catalogo_promocao_uso u JOIN ecommerce_pedido p "
        "ON p.company_id=u.company_id AND p.id::text=u.referencia "
        "WHERE u.company_id=%s AND u.canal='ecommerce' AND p.id=%s",
        (env.company_id, pedido_id)).fetchone()
    if row:
        estado, subtotal, venda_id = row
        if destino == "liberado" and venda_id:
            venda = env["venda.pedido"].browse(venda_id)
            if venda and venda.estado != "cancelado":
                raise ValueError("Cancele primeiro o pedido de venda vinculado para liberar a promoção.")
        if destino == "confirmado" or (destino == "liberado" and estado == "reservado"):
            uso.transicionar(env, "ecommerce", str(pedido_id), destino,
                             total_confirmado=subtotal if destino == "confirmado" else None)
