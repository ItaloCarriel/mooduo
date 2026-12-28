"""Preço promocional de mercadorias do catálogo publicado.

Grupo de cliente ERP só é considerado por vínculo administrativo explícito
da conta autenticada da loja. Formas são classificadas explicitamente.
"""
from __future__ import annotations

from decimal import Decimal

from mooduo import clock
from ..mooduo_catalogo import promocoes_uso as uso
from ..mooduo_catalogo.promocoes import Contexto, Item, dinheiro
from ..mooduo_catalogo.promocoes_precos import preco_legado
from ..mooduo_catalogo.promocoes_identidade import cliente_identificado

PRECISAO = Decimal("0.000001")


def contexto(env, cupom="", *, identidade=None):
    dados = identidade or {}  # produzidos pelo vínculo comercial autenticado, não pelo browser
    grupo = dados.get("grupo_cliente_id")
    cliente_id = cliente_identificado(env, dados.get("parceiro_id")) if dados.get("cliente_loja_id") else ""
    return Contexto(str(env.company_id), "ecommerce", clock.now(), cupom=cupom,
                    grupos_clientes=frozenset({grupo}) if grupo else frozenset(), cliente_id=cliente_id,
                    formas_pagamento=frozenset((identidade or {}).get("formas_pagamento", ())))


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


def precos_unitarios(env, linhas, *, identidade=None):
    """Indicação de preço para uma unidade, nunca promete a última cota."""
    if not linhas:
        return
    contexto_atual = contexto(env, identidade=identidade)
    entrada = itens(env, linhas)
    if not ativos(env) and not any(i.bloqueado for i in entrada):
        return
    for resultado, p in zip(uso.prever_independentes(env, entrada, contexto_atual), linhas):
        if resultado.liquido < p["preco_base"] and not resultado.brindes:
            p["preco_promocional"] = resultado.liquido


def calcular(env, linhas, cupom="", *, identidade=None):
    if not linhas:
        return None, None
    entrada = itens(env, linhas)
    if not ativos(env) and not any(i.bloqueado for i in entrada):
        return None, None
    resultado = uso.prever(env, entrada, contexto(env, cupom, identidade=identidade))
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


def reservar(env, pid, linhas, entrada, resultado, cupom="", *, identidade=None):
    if resultado is None:
        return
    validar_precisao(linhas)
    if not resultado.descontos:
        return
    reserva = uso.reservar(env, str(pid), entrada, contexto(env, cupom, identidade=identidade),
                           total_esperado=resultado.liquido, documento=dict(identidade or {}))
    totais = {str(p["id"]): p["total"] for p in linhas}
    if any(Decimal(reserva["snapshot"]["totais_itens"][pid]) != total for pid, total in totais.items()):
        raise ValueError("Os descontos mudaram. Atualize o carrinho.")
    beneficios = [(b.regra, b.item, b.quantidade, b.desconto) for b in resultado.descontos]
    gravados = [(b["regra"], b["item"], Decimal(b["quantidade"]), Decimal(b["desconto"]))
                for b in reserva["snapshot"]["descontos"]]
    if gravados != beneficios:
        raise ValueError("As condições da promoção mudaram. Atualize o carrinho.")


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



def _prova_reembolso(env, pedido_id, checkout_id):
    """Evidência persistida no GET autenticado, nunca parâmetro vindo do navegador."""
    row = env.conn.execute("""SELECT p.estado,p.venda_id,p.subtotal,p.frete,
        c.centavos,c.reembolsado_centavos,c.reembolso_verificado_em,c.pago_em,c.financeiro,c.baixa_ids,
        p.online_provedor,c.estado,c.pagamento_id FROM ecommerce_mp_checkout c JOIN ecommerce_pedido p
          ON p.company_id=c.company_id AND p.id=c.pedido_id
        WHERE c.company_id=%s AND c.id=%s AND p.id=%s FOR UPDATE OF c,p NOWAIT""",
        (env.company_id,checkout_id,pedido_id)).fetchone()
    if not row:
        return None
    estado,venda,subtotal,frete,centavos,reembolso,verificado,pago,financeiro,baixas,provedor,checkout,pagamento = row
    if provedor not in (None, "mercado_pago") or env.conn.execute(
            "SELECT 1 FROM ecommerce_infinitepay_checkout WHERE company_id=%s AND pedido_id=%s",
            (env.company_id,pedido_id)).fetchone():
        return None
    hist = uso._buscar(env,env.company_id,"ecommerce",str(pedido_id))
    if (not hist or not verificado or not pago or not pagamento or checkout != "divergencia"
            or reembolso != centavos or Decimal(centavos) != (subtotal+frete)*100
            or dinheiro(subtotal) != hist["liquido"] or financeiro != "pendente" or baixas is not None):
        return None
    return estado, venda, hist["estado"]


def estornar_reembolsado(env, pedido_id, checkout_id):
    """Reconcilia exclusivamente um pagamento integralmente devolvido sem baixa.

    O worker já conferiu o provedor. Se houver venda vinculada, é indispensável
    encerrar a venda e seus documentos SEM faturamento ou entrega comprovados.
    Um bloqueio mantém a evidência do reembolso, mas não altera a utilização.
    """
    from ..mooduo_fatura import promocoes as vendas

    with env.conn.transaction():
        prova = _prova_reembolso(env, pedido_id, checkout_id)
        if not prova:
            return False
        estado, venda, hist = prova
        if hist == "estornado" and estado == "cancelado":
            return True
        if hist != "confirmado" or estado != "pago":
            return False
        env.conn.execute("UPDATE ecommerce_pedido SET estado='cancelado' WHERE company_id=%s AND id=%s",
                         (env.company_id,pedido_id))
        if venda:
            vendas.cancelar_venda_da_loja(env, venda, origem_id=pedido_id, checkout_reembolso=checkout_id)
        uso.transicionar(env,"ecommerce",str(pedido_id),"estornado")
        return True
