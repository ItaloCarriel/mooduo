"""Reserva e histórico de descontos, na transação do pedido/pagamento.

API exclusivamente interna: o adaptador deve autorizar o documento e construir as
linhas, preços e condições no servidor. Não é uma API para receber preços do cliente.
Nenhuma função comita nem chama gateway. Reservas pendentes não expiram sozinhas:
é o adaptador que deve confirmar a ausência/estorno do pagamento antes de liberá-las.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from decimal import Decimal
from uuid import uuid4

from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from mooduo import clock
from mooduo.orm import AccessError

from .promocoes import Contexto, Item, decimal, dinheiro, simular
from .promocoes_identidade import cliente_identificado
from .promocoes_models import _campanha, _regra, faixas_da_campanha

CANAIS = frozenset({"pdv", "vendas", "ecommerce"})


def _empresa(env, canal):
    if not env.company_id or env.company_id not in env.company_ids:
        raise AccessError("Empresa ativa obrigatória.")
    if canal not in CANAIS:
        raise ValueError("Canal sem integração de promoções.")
    if env.conn.info.transaction_status != TransactionStatus.INTRANS:
        raise RuntimeError("Promoções exigem a transação do documento.")
    return env.company_id


def _lock(env, canal):
    cid = _empresa(env, canal)
    # Uma única ordem de aquisição para todos os canais e regras da empresa.
    # Concorrência de reservas, confirmação e estorno fica serializada.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                     (f"catalogo.promocao.uso:{cid}",))
    return cid


def _rows(env, sql, args):
    with env.conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def _buscar(env, cid, canal, referencia):
    rows = _rows(env, "SELECT * FROM catalogo_promocao_uso WHERE company_id=%s AND canal=%s "
                 "AND referencia=%s", (cid, canal, referencia))
    return rows[0] if rows else None


def _identificar(referencia):
    if not isinstance(referencia, str) or not referencia.strip() or len(referencia) > 200:
        raise ValueError("Identificação da operação inválida.")


def _numero(v):
    return format(decimal(v).normalize(), "f") if v is not None else None


def _linhas(itens):
    # Ordem faz parte da simulação quando várias linhas disputam a última cota.
    return [{"id": i.id, "produto": i.produto, "categoria": i.categoria,
             "quantidade": _numero(i.quantidade), "preco_unitario": _numero(i.preco_unitario),
             "custo_unitario": _numero(i.custo_unitario), "bloqueado": i.bloqueado} for i in itens]


def _impressao(itens, ctx, total):
    dados = {"linhas": _linhas(itens), "empresa": ctx.empresa, "canal": ctx.canal,
             "grupos": sorted(ctx.grupos_clientes), "formas": sorted(ctx.formas_pagamento),
             "cupom": ctx.cupom.strip().casefold(), "total": _numero(total)}
    if ctx.cliente_id:
        dados["cliente_id"] = ctx.cliente_id
    return hashlib.sha256(json.dumps(dados, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _regras_e_saldos(env, ctx, cid, *, bloquear=True, planejar_brindes=False):
    # Lock das campanhas liberadas impede que pausa/encerramento concorram com
    # a leitura de regras. Regra de campanha liberada é imutável pelo ORM.
    campanhas = _rows(env, "SELECT * FROM catalogo_promocao WHERE company_id=%s AND estado='liberada' "
                       "AND inicio<=%s AND fim>%s ORDER BY id" + (" FOR SHARE" if bloquear else ""),
                       (cid, ctx.agora, ctx.agora))
    formas = {}
    for row in _rows(env, "SELECT r.promocao_id,r.forma_id FROM catalogo_promocao_forma r "
                     "JOIN catalogo_promocao c ON c.id=r.promocao_id "
                     "WHERE c.company_id=%s AND c.id=ANY(%s::uuid[])", (cid, [c["id"] for c in campanhas])):
        formas.setdefault(row["promocao_id"], []).append(row["forma_id"])
    regras = []
    nomes = {}
    for c in campanhas:
        campanha = _campanha({**c, "forma_ids": formas.get(c["id"], [])})
        if ctx.canal not in campanha.canais:
            continue
        # A oferta comercial não pode prometer brinde sem reserva física e
        # tratamento fiscal próprios. Excluí-la ANTES do motor preserva os
        # descontos elegíveis de outras campanhas, inclusive não acumuláveis.
        if c["tipo"] == "brinde" and not planejar_brindes:
            continue
        linhas = _rows(env, "SELECT * FROM catalogo_promocao_regra WHERE company_id=%s "
                       "AND promocao_id=%s ORDER BY id", (cid, c["id"]))
        if len(linhas) > 1000:
            raise ValueError("Limite de regras por campanha excedido.")
        faixas = faixas_da_campanha(env, cid, c["id"]) if c["tipo"] == "faixas" else ()
        regras.extend(_regra(r, campanha, c, faixas) for r in linhas)
        nomes[campanha.id] = campanha.nome
    consumo = _rows(env, "SELECT c.regra_id, sum(c.quantidade) AS quantidade FROM ("
                    "SELECT company_id,uso_id,regra_id,quantidade FROM catalogo_promocao_consumo "
                    "WHERE company_id=%s UNION ALL "
                    "SELECT company_id,uso_id,regra_id,quantidade_elegivel FROM catalogo_promocao_brinde "
                    "WHERE company_id=%s) c JOIN catalogo_promocao_uso u "
                    "ON (u.company_id,u.id)=(c.company_id,c.uso_id) "
                    "WHERE u.estado IN ('reservado','confirmado') "
                    "GROUP BY c.regra_id", (cid,cid))
    usados = {str(c["regra_id"]): c["quantidade"] for c in consumo}
    saldos = {r.id: max(Decimal(0), r.limite_itens - usados.get(r.id, Decimal(0)))
              for r in regras if r.limite_itens is not None}
    return regras, saldos, nomes


def _calcular(env, itens, ctx, cid, *, bloquear=True):
    regras, saldos, nomes = _regras_e_saldos(env, ctx, cid, bloquear=bloquear)
    return simular(itens, regras, ctx, saldo_limites=saldos), nomes


def prever(env, itens: list[Item], ctx: Contexto):
    """Prévia sem gravar, sem bloquear cota nem prometer o preço para o futuro."""
    cid = _empresa(env, ctx.canal)
    if ctx.empresa != str(cid):
        raise AccessError("Contexto de promoção de outra empresa.")
    ctx = replace(ctx, agora=clock.now(), cliente_id=cliente_identificado(env, ctx.cliente_id))
    resultado, _ = _calcular(env, itens, ctx, cid, bloquear=False)
    return resultado


def prever_independentes(env, itens: list[Item], ctx: Contexto):
    """Cada item representa uma compra alternativa, a cota não é consumida."""
    cid = _empresa(env, ctx.canal)
    if ctx.empresa != str(cid):
        raise AccessError("Contexto de promoção de outra empresa.")
    ctx = replace(ctx, agora=clock.now(), cliente_id=cliente_identificado(env, ctx.cliente_id))
    regras, saldos, _ = _regras_e_saldos(env, ctx, cid, bloquear=False)
    return [simular([item], regras, ctx, saldo_limites=saldos) for item in itens]


def _impressao_documento(itens, ctx, total, documento):
    fingerprint = _impressao(itens, ctx, total)
    if documento is not None:
        # Dados comerciais adicionais do próprio adaptador (não do navegador),
        # vinculados à mesma tentativa e ao snapshot imutável.
        documento = json.loads(json.dumps(documento, sort_keys=True))
        fingerprint = hashlib.sha256(json.dumps(
            [fingerprint, documento], sort_keys=True).encode()).hexdigest()
    return fingerprint, documento


def reservar(env, referencia: str, itens: list[Item], ctx: Contexto, *, total_esperado, documento=None):
    """Recalcular no servidor e reservar exatamente o preço aceito pelo comprador.

    Mesmo identificador + mesmos dados devolve o snapshot anterior, inclusive após
    encerramento da campanha. Mudança de carrinho exige nova tentativa/referência
    depois de liberar a anterior. Um preço alterado exige nova aceitação.
    """
    _identificar(referencia)
    if ctx.canal == "pdv" and referencia.startswith("offline:"):
        raise ValueError("Reserva offline exige preparação própria.")
    cid = _lock(env, ctx.canal)
    if ctx.empresa != str(cid):
        raise AccessError("Contexto de promoção de outra empresa.")
    if not itens:
        raise ValueError("Informe os itens do pedido.")
    total = dinheiro(total_esperado)
    fingerprint, documento = _impressao_documento(itens, ctx, total, documento)
    anterior = _buscar(env, cid, ctx.canal, referencia)
    if anterior:
        if anterior["impressao"] != fingerprint:
            raise ValueError("A operação já foi reservada com outros dados.")
        if anterior["estado"] not in ("reservado", "confirmado"):
            raise ValueError("Operação encerrada; inicie uma nova tentativa.")
        return anterior
    if ctx.cliente_id and cliente_identificado(env, ctx.cliente_id, bloquear=True) != ctx.cliente_id:
        raise ValueError("O cadastro do cliente mudou. Revise o pedido antes de cobrar.")
    # Hora da primeira aceitação é do servidor, nunca fornecida pelo navegador.
    ctx = replace(ctx, agora=clock.now())
    resultado, nomes = _calcular(env, itens, ctx, cid)
    if resultado.brindes:
        raise ValueError("Brinde requer o fluxo fiscal e de estoque próprio, ainda não disponível neste canal.")
    if resultado.liquido != total:
        raise ValueError("O preço mudou. Revise o pedido antes de cobrar.")
    _gravar(env, cid, referencia, itens, ctx, resultado, nomes, fingerprint, documento)
    return _buscar(env, cid, ctx.canal, referencia)


def _gravar(env, cid, referencia, itens, ctx, resultado, nomes, fingerprint, documento, *, brindes=None):
    """Writer interno compartilhado; o chamador deve adquirir a trava da cota."""
    if bool(resultado.brindes) != bool(brindes):
        raise ValueError("O histórico de brindes exige o plano físico correspondente.")
    # Histórico comercial imutável; não depende do preço/custo futuro do cadastro.
    snapshot = json.loads(json.dumps({
        "linhas": _linhas(itens), "totais_itens": resultado.totais_itens,
        "descontos": [asdict(b) for b in resultado.descontos],
        "campanhas": nomes, "alertas": resultado.alertas,
    }, default=str, ensure_ascii=False))
    if ctx.cliente_id:
        snapshot["cliente_id"] = ctx.cliente_id
    if documento is not None:
        snapshot["documento"] = documento
    if brindes is not None:
        snapshot["brindes"] = brindes
    uid = uuid4()
    env.conn.execute("INSERT INTO catalogo_promocao_uso "
                     "(id,company_id,canal,referencia,impressao,estado,bruto,liquido,snapshot,reservado_em) "
                     "VALUES (%s,%s,%s,%s,%s,'reservado',%s,%s,%s,%s)",
                     (uid, cid, ctx.canal, referencia, fingerprint, resultado.bruto,
                      resultado.liquido, Jsonb(snapshot), ctx.agora))
    for b in resultado.descontos:
        env.conn.execute("INSERT INTO catalogo_promocao_consumo "
                         "(company_id,uso_id,regra_id,item,quantidade,desconto) VALUES (%s,%s,%s,%s,%s,%s)",
                         (cid, uid, b.regra, b.item, b.quantidade, b.desconto))
    return uid


def transicionar(env, canal, referencia, destino, *, total_confirmado=None):
    """Somente o adaptador autorizado após confirmar pagamento/cancelamento real.

    Estorno integral é terminal. Estorno parcial exige outro contrato, não deve
    chamar este método. Não altera preços nem cria estorno financeiro.
    """
    _identificar(referencia)
    if canal == "pdv" and referencia.startswith("offline:"):
        raise ValueError("Reserva offline exige conciliação própria.")
    cid = _lock(env, canal)
    uso = _buscar(env, cid, canal, referencia)
    if not uso:
        raise ValueError("Reserva não encontrada nesta empresa.")
    if destino == "confirmado" and (total_confirmado is None or dinheiro(total_confirmado) != uso["liquido"]):
        raise ValueError("O valor confirmado difere do reservado.")
    if destino == uso["estado"]:
        return uso
    permitidos = {"reservado": {"confirmado", "liberado"}, "confirmado": {"estornado"}}
    if destino not in permitidos.get(uso["estado"], set()):
        raise ValueError("Transição de utilização não permitida.")
    # Um uso com brinde terá sua própria confirmação/baixa e estorno
    # fiscal e de estoque. Até que essa prova esteja implementada, o
    # adaptador monetário nunca pode confirmar nem devolver a cota do brinde.
    if env.conn.execute("SELECT 1 FROM catalogo_promocao_brinde WHERE company_id=%s "
                        "AND uso_id=%s LIMIT 1", (cid, uso["id"])).fetchone():
        raise ValueError("Brinde exige conciliação fiscal e de estoque própria.")
    agora = clock.now()
    env.conn.execute("UPDATE catalogo_promocao_uso SET estado=%s, "
                     "confirmado_em=CASE WHEN %s='confirmado' THEN %s ELSE confirmado_em END, "
                     "encerrado_em=CASE WHEN %s IN ('liberado','estornado') THEN %s ELSE encerrado_em END "
                     "WHERE company_id=%s AND id=%s",
                     (destino, destino, agora, destino, agora, cid, uso["id"]))
    return _buscar(env, cid, canal, referencia)
