"""Cotações e aplicação de campanhas no caixa conectado.

O rascunho não muda ao pré-visualizar. Depois que as formas e o total tiverem
sido aceitos, a finalização trava/reserva as campanhas e grava descontos exatos
por item na mesma transação dos movimentos da venda. Offline não recalcula
campanhas no servidor depois do recebimento.
"""
from __future__ import annotations

from decimal import Decimal as D

from mooduo import clock
from mooduo.orm import Filter
from ..mooduo_catalogo import promocoes_uso as uso
from ..mooduo_catalogo.promocoes import Contexto, Item, dinheiro
from ..mooduo_catalogo.promocoes_precos import preco_legado


def campanhas_ativas(env):
    return bool(env.conn.execute("SELECT 1 FROM catalogo_promocao WHERE company_id=%s AND estado='liberada' "
                                 "AND canal_pdv AND inicio<=%s AND fim>%s LIMIT 1",
                                 (env.company_id, clock.now(), clock.now())).fetchone())


def cotar(env, venda, *, formas=(), cupom=""):
    if venda.company_id != env.company_id:
        raise ValueError("A venda não pertence à loja ativa.")
    linhas = list(env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), order="sequencia,id", limit=5000))
    if not linhas or venda.estado != "rascunho":
        return None
    # Descontos manuais continuam seguindo os limites de autorização do PDV.
    # Não acumulamos campanha com desconto manual automaticamente.
    if venda.desconto_tipo not in ("nenhum", None) or any(i.desconto for i in linhas):
        return None
    entrada = []
    for i in linhas:
        prod = env["core.produto"].browse(i.produto_id)
        if not prod:
            return None
        bruto = dinheiro(i.quantidade * i.preco_unitario)
        if bruto <= 0:
            # Mantém o aviso específico da validação do caixa para rascunhos antigos.
            return None
        if prod.company_id not in (None, env.company_id):
            # Produto de outra empresa visível por compartilhamento: preservar o
            # preço já lançado, sem usar seu custo ou aplicar campanha daqui.
            entrada.append(Item(str(i.id), str(prod.id), "", i.quantidade, i.preco_unitario, bloqueado=True))
            continue
        preco, legado = preco_legado(i.preco_unitario, prod._records[0], clock.hoje(env))
        if dinheiro(i.quantidade * preco) <= 0:
            preco, legado = i.preco_unitario, False
        custo = getattr(prod, "custo_medio_compra", None) or getattr(prod, "valor_compra", None)
        entrada.append(Item(str(i.id), str(prod.id), str(getattr(prod, "categoria_id", None) or ""),
                            i.quantidade, preco, custo if (custo or 0) > 0 else None, bloqueado=legado))
    if not campanhas_ativas(env) and not any(i.bloqueado for i in entrada):
        return None
    cliente = env["core.parceiro"].browse(venda.cliente_id) if venda.cliente_id else None
    grupo = getattr(cliente, "grupo_cliente_id", None) if cliente else None
    if cliente and cliente.company_id != env.company_id:
        grupo = None
    ids = set()
    for fid in formas:
        f = env["pgto.forma"].browse(fid)
        if not f or not f.ativo or f.company_id != env.company_id:
            raise ValueError("Forma de pagamento inválida nesta loja.")
        ids.add(str(f.id))
    ctx = Contexto(str(env.company_id), "pdv", clock.now(),
                   grupos_clientes=frozenset({str(grupo)}) if grupo else frozenset(),
                   formas_pagamento=frozenset(ids), cupom=cupom)
    resultado = uso.prever(env, entrada, ctx)
    if resultado.brindes:
        # Sem fluxo de estoque/fiscal de brinde, não converter em linha gratuita.
        return None
    bruto = sum((dinheiro(i.quantidade * i.preco_unitario) for i in linhas), D(0))
    return {"entrada": entrada, "ctx": ctx, "resultado": resultado, "linhas": linhas,
            "totais": {"total_bruto": bruto, "total_liquido": resultado.liquido,
                       "desconto": bruto-resultado.liquido, "itens": len(linhas)}}


def aplicar(env, venda, cotacao):
    if cotacao is None:
        return
    resultado = cotacao["resultado"]
    if resultado.descontos:
        reserva = uso.reservar(env, str(venda.id), cotacao["entrada"], cotacao["ctx"],
                               total_esperado=resultado.liquido)
        if any(D(v) != resultado.totais_itens[k] for k, v in reserva["snapshot"]["totais_itens"].items()):
            raise ValueError("As promoções mudaram. Confira os valores antes de cobrar.")
    for i in cotacao["linhas"]:
        total = resultado.totais_itens[str(i.id)]
        bruto = dinheiro(i.quantidade * i.preco_unitario)
        if total <= 0:
            raise ValueError("Item sem valor líquido positivo.")
        if total < bruto:
            i.write({"desconto_tipo": "valor", "desconto_percentual": 0, "desconto_valor": bruto-total})


def confirmar(env, venda, cotacao):
    if cotacao and cotacao["resultado"].descontos:
        uso.transicionar(env, "pdv", str(venda.id), "confirmado",
                         total_confirmado=cotacao["resultado"].liquido)


def estornar(env, venda):
    if env.conn.execute("SELECT 1 FROM catalogo_promocao_uso WHERE company_id=%s AND canal='pdv' "
                        "AND referencia=%s AND estado='confirmado'", (env.company_id, str(venda.id))).fetchone():
        uso.transicionar(env, "pdv", str(venda.id), "estornado")
