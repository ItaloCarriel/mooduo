"""Cotação de campanha para pedidos internos; nunca reprecifica vendas de outro canal."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal as D, ROUND_HALF_UP

from psycopg.errors import LockNotAvailable

from mooduo import clock
from mooduo.orm import Filter
from ..mooduo_catalogo import promocoes_uso as uso
from ..mooduo_catalogo.promocoes import Contexto, Item, dinheiro
from ..mooduo_catalogo.promocoes_precos import preco_legado
from ..mooduo_catalogo.promocoes_identidade import cliente_identificado


def instalado(env):
    from ..mooduo_core.segmentos import desligados

    return ("catalogo.promocao" in env and env.company_id is not None
            and bool(env.conn.execute("SELECT 1 FROM mooduo_module_state WHERE name='mooduo_catalogo' "
                                      "AND state='installed'").fetchone())
            and "mooduo_catalogo" not in desligados(env.conn, env.company_id))


def _web(env, pedido):
    # A existência de um vínculo real, não um prefixo de referência, identifica a origem.
    if not env.conn.execute("SELECT to_regclass('ecommerce_pedido') IS NOT NULL").fetchone()[0]:
        return None
    return env.conn.execute("SELECT id,itens,subtotal,frete,estado FROM ecommerce_pedido "
                            "WHERE company_id=%s AND venda_id=%s",
                            (env.company_id, pedido.id)).fetchone()


def _historico(env, canal, referencia):
    if not env.conn.execute("SELECT to_regclass('catalogo_promocao_uso') IS NOT NULL").fetchone()[0]:
        return None
    return env.conn.execute("SELECT estado,liquido,snapshot FROM catalogo_promocao_uso "
                            "WHERE company_id=%s AND canal=%s AND referencia=%s",
                            (env.company_id, canal, str(referencia))).fetchone()


def _itens(env, pedido):
    return list(env["venda.item"].search(Filter.eq("pedido_id", pedido.id), order="sequencia,id", limit=5001))


def _chave(produto, qtd, preco):
    return (str(produto or ""), D(str(qtd)), dinheiro(D(str(qtd))*D(str(preco))))


def conferir_web(env, pedido):
    """Pedidos promocionais encaminhados mantêm EXATAMENTE itens e frete pagos."""
    web = _web(env, pedido)
    if web is None:
        return False
    uid, itens, subtotal, frete, estado = web
    hist = _historico(env, "ecommerce", uid)
    if hist:
        if estado == "cancelado" or hist[0] not in ("reservado", "confirmado"):
            raise ValueError("A promoção do pedido da loja foi cancelada.")
        if env.conn.execute("SELECT to_regclass('ecommerce_mp_checkout') IS NOT NULL").fetchone()[0]:
            try:
                with env.conn.transaction():
                    mp = env.conn.execute("SELECT reembolsado_centavos FROM ecommerce_mp_checkout WHERE company_id=%s "
                                          "AND pedido_id=%s FOR SHARE NOWAIT", (env.company_id, uid)).fetchone()
            except LockNotAvailable:
                raise ValueError("O pagamento da loja está em conferência. Aguarde e tente novamente.") from None
            if mp and mp[0]:
                raise ValueError("Há reembolso confirmado do pedido da loja. Confira antes de faturar.")
        origem = [_chave(i["id"], i["quantidade"], i["preco"]) for i in itens]
        if frete:
            origem.append(_chave(None, 1, frete))
        linhas = _itens(env, pedido)
        atual = [_chave(i.produto_id, i.quantidade, i.preco_unitario) for i in linhas]
        if (sorted(origem) != sorted(atual) or any(i.desconto for i in linhas)
                or pedido.desconto_percentual or pedido.cupom_desconto_valor or pedido.frete_valor
                or dinheiro(pedido.total) != dinheiro(subtotal+frete)):
            raise ValueError("O pedido da loja diverge do preço contratado. Não altere o snapshot.")
    return True


def cotar(env, pedido):
    if pedido.company_id != env.company_id or pedido.estado != "rascunho" or not instalado(env):
        return None
    if _web(env, pedido):
        return None
    linhas = _itens(env, pedido)
    if len(linhas) > 5000:
        raise ValueError("Limite de itens da cotação excedido.")
    if not linhas or pedido.desconto_percentual or pedido.cupom_desconto_valor or any(i.desconto for i in linhas):
        return None
    entrada = []
    for i in linhas:
        p = env["core.produto"].browse(i.produto_id) if i.produto_id else None
        if (i.quantidade or 0) <= 0 or (i.preco_unitario or 0) <= 0 or dinheiro(i.quantidade*i.preco_unitario) <= 0:
            return None  # mantém validações legadas de pedidos não promocionais
        bloqueado = not p or p.company_id not in (None, env.company_id)
        preco, legado = (i.preco_unitario, False) if bloqueado else preco_legado(
            i.preco_unitario, p._records[0], clock.hoje(env))
        custo = (getattr(p, "custo_medio_compra", None) or getattr(p, "valor_compra", None)) if not bloqueado else None
        entrada.append(Item(str(i.id), str(i.produto_id or i.id),
                            str(getattr(p, "categoria_id", None) or "") if not bloqueado else "",
                            i.quantidade, preco, custo if (custo or 0) > 0 else None, bloqueado=bloqueado or legado))
    cli = env["core.parceiro"].browse(pedido.parceiro_id) if pedido.parceiro_id else None
    grupo = getattr(cli, "grupo_cliente_id", None) if cli and cli.company_id == env.company_id else None
    forma = env["pgto.forma"].browse(pedido.forma_pagamento_id) if pedido.forma_pagamento_id else None
    formas = {str(forma.id)} if forma and forma.ativo and forma.company_id == env.company_id else set()
    ctx = Contexto(str(env.company_id), "vendas", clock.now(),
                   grupos_clientes=frozenset({str(grupo)}) if grupo else frozenset(),
                   cliente_id=cliente_identificado(env, pedido.parceiro_id),
                   formas_pagamento=frozenset(formas), cupom=pedido.cupom_promocao or "")
    resultado = uso.prever(env, entrada, ctx)
    bruto = sum((dinheiro(i.quantidade*i.preco_unitario) for i in linhas), D(0))
    if resultado.brindes or resultado.liquido >= bruto:
        return None
    precos = {}
    for i in linhas:
        total = resultado.totais_itens[str(i.id)]
        p = (total/i.quantidade).quantize(D("0.000001"), ROUND_HALF_UP)
        if total <= 0 or dinheiro(p*i.quantidade) != total:
            raise ValueError("A precisão do preço do item não permite esta promoção.")
        precos[str(i.id)] = p
    if dinheiro(sum((i.quantidade*precos[str(i.id)] for i in linhas), D(0))) != resultado.liquido:
        raise ValueError("A precisão do total não permite esta promoção.")
    frete = dinheiro(pedido.frete_valor or 0)
    final = resultado.liquido + frete
    # Inclui cada desconto e condição; um valor agregado idêntico não basta.
    dados = (str(pedido.id), str(pedido.parceiro_id), str(pedido.forma_pagamento_id), str(pedido.condicao_id),
             str(frete), [(str(i.id), str(i.produto_id), str(i.quantidade), str(i.preco_unitario)) for i in linhas],
             uso._impressao(entrada, ctx, resultado.liquido), resultado.totais_itens,
             [(b.regra, b.item, str(b.desconto), str(b.quantidade)) for b in resultado.descontos])
    token = hashlib.sha256(json.dumps(dados, default=str, sort_keys=True).encode()).hexdigest()
    return {"linhas": linhas, "entrada": entrada, "ctx": ctx, "resultado": resultado, "precos": precos,
            "token": token, "antes": bruto+frete, "desconto": bruto-resultado.liquido, "total": final}


def _documento(pedido):
    return {"parceiro": str(pedido.parceiro_id or ""), "forma": str(pedido.forma_pagamento_id or ""),
            "condicao": str(pedido.condicao_id or ""), "frete": str(dinheiro(pedido.frete_valor or 0)),
            "cupom": (pedido.cupom_promocao or "").strip().casefold()}


def aplicar(env, pedido, token):
    if conferir_web(env, pedido):
        if token:
            raise ValueError("Não aplique novamente uma promoção da loja.")
        return None
    cotacao = cotar(env, pedido)
    if not cotacao and not token:
        return None
    if not cotacao or cotacao["token"] != token:
        raise ValueError("Confira o preço atualizado e confirme novamente a promoção.")
    r = cotacao["resultado"]
    if r.descontos:
        hist = uso.reservar(env, str(pedido.id), cotacao["entrada"], cotacao["ctx"], total_esperado=r.liquido,
                            documento=_documento(pedido))
        if {k: D(v) for k, v in hist["snapshot"]["totais_itens"].items()} != r.totais_itens:
            raise ValueError("A distribuição do desconto mudou. Confirme novamente.")
        if [(b["regra"], b["item"], D(b["desconto"]), D(b["quantidade"])) for b in hist["snapshot"]["descontos"]] != [
                (b.regra, b.item, b.desconto, b.quantidade) for b in r.descontos]:
            raise ValueError("As condições da promoção mudaram. Confirme novamente.")
    for i in cotacao["linhas"]:
        if i.preco_unitario != cotacao["precos"][str(i.id)]:
            i.write({"preco_unitario": cotacao["precos"][str(i.id)]})
    if dinheiro(env["venda.pedido"].browse(pedido.id).total) != cotacao["total"]:
        raise ValueError("O total do pedido diverge da cotação aceita.")
    return cotacao


def antes_lancar(env, mov, linhas):
    """Só fatura de venda originária confirma a reserva, jamais o pagamento."""
    if mov.tipo != "venda" or not mov.venda_id or mov.estorno_de:
        return None
    hist = _historico(env, "vendas", mov.venda_id)
    ped = env["venda.pedido"].browse(mov.venda_id)
    if not hist:
        if ped and conferir_web(env, ped):
            web = _web(env, ped)
            if _historico(env, "ecommerce", web[0]):
                esperado = [_chave(i.produto_id, i.quantidade, i.preco_unitario) for i in _itens(env, ped)]
                fatura = [i for i in linhas if i.tipo_linha == "produto"]
                if (any(i.desconto for i in fatura)
                        or sorted(esperado) != sorted(_chave(i.produto_id, i.quantidade, i.preco_unitario) for i in fatura)):
                    raise ValueError("A fatura diverge do snapshot do pedido da loja.")
        return None
    estado, liquido, snapshot = hist
    if estado != "reservado" or not ped:
        raise ValueError("A utilização da campanha não está reservada.")
    documento = snapshot.get("documento")
    # Também valida o frete e as condições aceitas, não somente o desconto:
    # cancelar uma fatura em rascunho não permite trocar o cliente ou o frete
    # e gerar outra usando a mesma reserva.
    if (documento is None or documento != _documento(ped)
            or documento["parceiro"] != str(mov.parceiro_id or "")
            or documento["forma"] != str(mov.forma_pagamento_id or "")):
        raise ValueError("A fatura diverge das condições comerciais da promoção aceita.")
    if ped.estado not in ("confirmado", "faturado"):
        raise ValueError("O pedido da promoção não está confirmado.")
    orig = {i["id"]: (i["produto"], D(i["quantidade"]), D(snapshot["totais_itens"][i["id"]])) for i in snapshot["linhas"]}
    atuais = {}
    frete = D(0)
    for i in linhas:
        if i.tipo_linha != "produto":
            continue
        valor = dinheiro(D(i.quantidade)*D(i.preco_unitario)*(1-D(i.desconto or 0)/100))
        if i.venda_item_id:
            k = str(i.venda_item_id)
            if k in atuais:
                raise ValueError("Linha de promoção repetida na fatura.")
            atuais[k] = (str(i.produto_id or i.venda_item_id), D(i.quantidade), valor)
        else:
            frete += valor
    if atuais != orig or frete != dinheiro(ped.frete_valor or 0):
        raise ValueError("A fatura diverge dos itens e preços promocionais aceitos.")
    return liquido

def cancelavel_sem_faturamento(env, pedido):
    """Ação dedicada: reserva de Vendas, não uma compra externa nem faturada."""
    if pedido.company_id != env.company_id or pedido.estado != "confirmado":
        return False
    hist = _historico(env, "vendas", pedido.id)
    return bool(hist and hist[0] == "reservado" and not _web(env, pedido))


def cancelar_sem_faturamento(env, pedido):
    """Encerra a reserva apenas após cancelar todos os rascunhos e sem entrega/cobrança.

    Não cancela SEFAZ, não estorna pagamentos, não reutiliza preço da reserva.
    O savepoint cobre toda a operação, inclusive a verificação de ACL no write.
    """
    from . import servico as F

    env.acesso.exigir("venda.pedido", "write")
    if pedido.company_id != env.company_id:
        raise F.FaturaErro("Pedido não pertence à empresa ativa.")
    try:
        with env.conn.transaction():
            env.conn.execute("SELECT id FROM venda_pedido WHERE company_id=%s AND id=%s FOR UPDATE",
                             (env.company_id, pedido.id)).fetchone()
            pedido = env["venda.pedido"].browse(pedido.id)
            hist = _historico(env, "vendas", pedido.id)
            if pedido.estado == "cancelado" and hist and hist[0] == "liberado":
                return pedido  # repetição não libera novamente
            if not cancelavel_sem_faturamento(env, pedido):
                raise F.FaturaErro("Só pedidos promocionais internos ainda não faturados podem ser cancelados aqui.")
            _cancelar_documentos_sem_faturamento(env, pedido)
            uso.transicionar(env, "vendas", str(pedido.id), "liberado")
            pedido.write({"estado": "cancelado"})
            return pedido
    except LockNotAvailable:
        raise F.FaturaErro("O pedido está em processamento. Aguarde e tente novamente.") from None


def _cancelar_documentos_sem_faturamento(env, pedido):
    """Provas de ausência de faturamento, cobrança e entrega, sob trava do pedido."""
    from . import servico as F

    faturas = env.conn.execute("SELECT id,estado,emitido_id FROM fin_movimento "
                               "WHERE company_id=%s AND venda_id=%s ORDER BY id FOR UPDATE NOWAIT",
                               (env.company_id, pedido.id)).fetchall()
    if any(estado != "cancelado" or emitido for _, estado, emitido in faturas):
        raise F.FaturaErro("Cancele primeiro a fatura em rascunho, sem nota fiscal vinculada.")
    fids = [fid for fid, _, _ in faturas]
    # Estado cancelado sozinho não apaga histórico físico ou contábil.
    if fids and env.conn.execute("SELECT 1 FROM fin_movimento WHERE company_id=%s "
                                  "AND (estorno_de=ANY(%s::uuid[]) OR devolucao_de_id=ANY(%s::uuid[]))",
                                  (env.company_id, fids, fids)).fetchone():
        raise F.FaturaErro("Há estorno ou devolução vinculada. Confira no Financeiro.")
    if env.conn.execute("SELECT to_regclass('estoque_movimento') IS NOT NULL").fetchone()[0] and (
            env.conn.execute("SELECT 1 FROM estoque_movimento WHERE company_id=%s "
                             "AND origem_id=ANY(%s::uuid[])", (env.company_id, [pedido.id, *fids])).fetchone()):
        raise F.FaturaErro("Há movimentação de estoque vinculada. Confira antes de cancelar.")
    # Mesmo cobrança expirada/incerta ou pagamento histórico requer conciliação;
    # não inferir ausência de dinheiro pelo estado cancelado do rascunho.
    if fids:
        # Travar as linhas e parcelas impede uma nova cobrança/baixa via FK
        # durante o cancelamento. NOWAIT evita inverter a ordem de um lançamento.
        env.conn.execute("SELECT id FROM fin_movimento_linha WHERE company_id=%s "
                         "AND movimento_id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE NOWAIT",
                         (env.company_id, fids)).fetchall()
        parcelas = env.conn.execute("SELECT id FROM fin_parcela WHERE company_id=%s "
                                    "AND movimento_id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE NOWAIT",
                                    (env.company_id, fids)).fetchall()
        if len(parcelas) > 1000:
            raise F.FaturaErro("Há parcelas demais para cancelamento automático. Confira no Financeiro.")
        if env.conn.execute("SELECT 1 FROM fin_parcela p WHERE p.company_id=%s "
                            "AND p.movimento_id=ANY(%s::uuid[]) AND "
                            "(p.pago>0 OR EXISTS (SELECT 1 FROM fin_parcela_baixa b WHERE b.parcela_id=p.id))",
                            (env.company_id, fids)).fetchone():
            raise F.FaturaErro("Há pagamento ou baixa registrada. Confira no Financeiro.")
        if env.conn.execute("SELECT 1 FROM fin_cobranca_pix c JOIN fin_parcela p ON p.id=c.parcela_id "
                            "WHERE c.company_id=%s AND p.movimento_id=ANY(%s::uuid[])",
                            (env.company_id, fids)).fetchone():
            raise F.FaturaErro("Há cobrança Pix registrada. Confira no Financeiro.")
        if env.conn.execute("SELECT to_regclass('infinitepay_cobranca') IS NOT NULL").fetchone()[0] and (
                env.conn.execute("SELECT 1 FROM infinitepay_cobranca c JOIN fin_movimento_linha l ON l.id=c.linha_id "
                                 "WHERE c.company_id=%s AND l.movimento_id=ANY(%s::uuid[])",
                                 (env.company_id, fids)).fetchone()):
            raise F.FaturaErro("Há cobrança externa registrada. Confira no Financeiro.")
        if env.conn.execute("SELECT to_regclass('fiscal_emitido') IS NOT NULL").fetchone()[0] and (
                env.conn.execute("SELECT 1 FROM fiscal_emitido WHERE company_id=%s AND origem_modelo='fin.movimento' "
                                 "AND origem_id=ANY(%s::uuid[])", (env.company_id, fids)).fetchone()):
            raise F.FaturaErro("Há documento fiscal registrado. Confira no Fiscal.")
    if env.conn.execute("SELECT to_regclass('fiscal_emitido') IS NOT NULL").fetchone()[0] and (
            env.conn.execute("SELECT 1 FROM fiscal_emitido WHERE company_id=%s AND origem_modelo='venda.pedido' "
                             "AND origem_id=%s", (env.company_id, pedido.id)).fetchone()):
        raise F.FaturaErro("Há documento fiscal registrado. Confira no Fiscal.")
    carrinhos = env.conn.execute("SELECT id,estado FROM ped_carrinho "
                                 "WHERE company_id=%s AND venda_id=%s ORDER BY id FOR UPDATE NOWAIT",
                                 (env.company_id, pedido.id)).fetchall()
    for cid, estado in carrinhos:
        itens = env.conn.execute("SELECT quantidade_feita FROM ped_carrinho_item "
                                 "WHERE company_id=%s AND carrinho_id=%s ORDER BY id FOR UPDATE NOWAIT",
                                 (env.company_id, cid)).fetchall()
        if estado in ("parcial", "concluido") or any(qtd > 0 for (qtd,) in itens):
            raise F.FaturaErro("Há entrega registrada. Confira o retorno das mercadorias.")
    for fid in fids:
        F._cancelar_parcelas(env, env["fin.movimento"].browse(fid))
    for cid, estado in carrinhos:
        if estado != "cancelado":
            F.cancelar_carrinho(env, env["ped.carrinho"].browse(cid))


def cancelar_venda_da_loja(env, pedido_id, *, origem_id, checkout_reembolso=None):
    """Somente a ação de cancelamento da loja, na mesma transação.

    Confere a origem persistida já encerrada pelo chamador, e nunca cancela
    fatura válida, pagamento ou entrega. Não libera a utilização por conta própria.
    """
    from . import servico as F

    env.acesso.exigir("venda.pedido", "write")
    row = env.conn.execute("SELECT id FROM venda_pedido WHERE company_id=%s AND id=%s FOR UPDATE NOWAIT",
                           (env.company_id, pedido_id)).fetchone()
    pedido = env["venda.pedido"].browse(pedido_id) if row else None
    if not pedido:
        raise F.FaturaErro("Pedido de venda vinculado não encontrado nesta empresa.")
    web = _web(env, pedido)
    hist = _historico(env, "ecommerce", origem_id)
    if not web or web[0] != origem_id or web[4] != "cancelado" or not hist:
        raise F.FaturaErro("A origem promocional não permite este cancelamento.")
    if checkout_reembolso is not None:
        from ..mooduo_ecommerce.promocoes import _prova_reembolso

        if _prova_reembolso(env, origem_id, checkout_reembolso) != ("cancelado", pedido_id, "confirmado"):
            raise F.FaturaErro("Não há reembolso integral verificado e sem baixa para esta venda.")
    elif hist[0] != "reservado":
        raise F.FaturaErro("A origem promocional não permite este cancelamento.")
    if env.conn.execute("SELECT count(*) FROM ecommerce_pedido WHERE company_id=%s AND venda_id=%s",
                        (env.company_id, pedido_id)).fetchone()[0] != 1:
        raise F.FaturaErro("A venda tem mais de uma origem na loja. Confira os vínculos.")
    if pedido.estado not in ("rascunho", "confirmado", "cancelado"):
        raise F.FaturaErro("O pedido de venda vinculado foi faturado; confira no Financeiro.")
    _cancelar_documentos_sem_faturamento(env, pedido)
    if pedido.estado != "cancelado":
        pedido.write({"estado": "cancelado"})
