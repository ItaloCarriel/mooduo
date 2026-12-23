"""Admissão transacional interna de um plano de brindes.

Ainda não é chamada por PDV, vendas ou loja: sem conciliação fiscal e de
estoque, a campanha de brinde permanece indisponível. Não há pagamento,
emissão fiscal ou movimento de saída neste serviço.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from psycopg.errors import CheckViolation, LockNotAvailable

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_catalogo.promocoes import Brinde, Contexto, Item, decimal, dinheiro, simular
from mooduo.addons.mooduo_financeiro.custo import custo_medio
from mooduo.addons.mooduo_financeiro.regras_contabeis import tipo_sem_estoque
from mooduo.orm import AccessError


def _qtd(valor):
    qtd = decimal(valor)
    if qtd <= 0 or qtd >= Decimal("10000000000000") or qtd != qtd.quantize(Decimal(".001")):
        raise ValueError("Quantidade de brinde fora da precisão de estoque.")
    return U._numero(qtd)


def _plano(brindes):
    if not brindes:
        raise ValueError("Informe o plano de brindes aceito.")
    linhas = [{"campanha": str(UUID(str(b.campanha))), "regra": str(UUID(str(b.regra))),
               "item": b.item, "produto": str(UUID(str(b.produto))),
               "quantidade": _qtd(b.quantidade), "quantidade_elegivel": _qtd(b.quantidade_elegivel)}
              for b in brindes]
    chaves = [(b["regra"], b["item"]) for b in linhas]
    if any(not i for _, i in chaves) or len(set(chaves)) != len(chaves):
        raise ValueError("Identidades de brindes duplicadas ou inválidas.")
    return sorted(linhas, key=lambda b: (b["regra"], b["item"]))


def _custos(env, cid, ponto, plano):
    if not env.conn.execute(
        "SELECT 1 FROM estoque_ponto WHERE company_id=%s AND id=%s AND ativo FOR SHARE NOWAIT",
        (cid, ponto),
    ).fetchone():
        raise ValueError("Ponto de estoque de brinde inválido.")
    custos = {}
    for produto in sorted({b["produto"] for b in plano}):
        # Uma ordem de travas previsível; a mesma chave do trigger protege
        # contra movimento ordinário, inclusive transferência/estorno.
        env.conn.execute("SELECT estoque_travar_reserva_brinde(%s,%s,%s)", (cid, ponto, produto))
        row = env.conn.execute(
            "SELECT 1 FROM core_produto WHERE id=%s AND (company_id IS NULL OR company_id=%s) "
            "AND ativo AND deleted_at IS NULL AND NOT controla_lote AND NOT mao_de_obra FOR SHARE NOWAIT",
            (produto, cid),
        ).fetchone()
        if not row or tipo_sem_estoque(env, UUID(produto)):
            raise ValueError("Brinde precisa ser produto físico ativo, sem controle de lote.")
        custo = decimal(custo_medio(env, UUID(produto)))
        if custo <= 0 or custo >= Decimal("10000000000") or custo != custo.quantize(Decimal(".000001")):
            raise ValueError("Brinde sem custo unitário positivo válido.")
        custos[produto] = U._numero(custo)
    return [{**b, "ponto": str(ponto), "custo_unitario": custos[b["produto"]]} for b in plano]


def _conferir_anterior(env, cid, anterior, plano, ponto):
    # Retentativa nunca altera preço/custo nem insere outro hold. A prova
    # persistida deve continuar inteira, da mesma empresa e mesmo depósito.
    if anterior["estado"] != "reservado":
        raise ValueError("Reserva de brinde encerrada ou já em conciliação.")
    snapshot = anterior["snapshot"].get("brindes") or []
    if [{k: b.get(k) for k in plano[0]} for b in snapshot] != plano:
        raise ValueError("O plano de brinde reservado não corresponde à operação.")
    rows = U._rows(env, "SELECT b.regra_id,b.item,b.produto_id,b.quantidade_brinde,b.quantidade_elegivel,"
                   "b.custo_unitario,e.ponto_id,e.quantidade FROM catalogo_promocao_brinde b "
                   "LEFT JOIN estoque_promocao_brinde e ON (e.company_id,e.uso_id,e.regra_id,e.item)="
                   "(b.company_id,b.uso_id,b.regra_id,b.item) "
                   "WHERE b.company_id=%s AND b.uso_id=%s ORDER BY b.regra_id,b.item", (cid, anterior["id"]))
    if len(rows) != len(snapshot):
        raise ValueError("Reserva física de brinde incompleta.")
    rows.sort(key=lambda r: (str(r["regra_id"]), r["item"]))
    for b, row in zip(snapshot, rows, strict=True):
        if (str(row["regra_id"]), row["item"], str(row["produto_id"]), U._numero(row["quantidade_brinde"]),
            U._numero(row["quantidade_elegivel"]), U._numero(row["custo_unitario"]),
            str(row["ponto_id"]), U._numero(row["quantidade"])) != (
            b["regra"], b["item"], b["produto"], b["quantidade"], b["quantidade_elegivel"],
            b["custo_unitario"], str(ponto), b["quantidade"]):
            raise ValueError("Reserva física de brinde incompleta ou divergente.")
    return anterior


def _reservar_plano(env, referencia: str, itens: list[Item], ctx: Contexto, *,
                    total_esperado, brindes_esperados: tuple[Brinde, ...], ponto_id, documento):
    """Somente infraestrutura privada, sem fluxo comercial habilitado.

    O adaptador futuro deve fornecer o plano aceito e dados comerciais do
    servidor após validar configuração fiscal. Retorna a intenção e o hold
    num único savepoint; se não houver estoque, nada fica reservado.
    """
    U._identificar(referencia)
    cid = U._empresa(env, ctx.canal)
    if ctx.empresa != str(cid):
        raise AccessError("Contexto de promoção de outra empresa.")
    if not itens or not isinstance(documento, dict) or not documento:
        raise ValueError("Informe o documento comercial e os itens do brinde.")
    ponto = UUID(str(ponto_id))
    plano = _plano(brindes_esperados)
    total = dinheiro(total_esperado)
    fingerprint, doc = U._impressao_documento(itens, ctx, total, documento)
    # Domínio próprio: nem uma chamada normal a reservar() pode reutilizar
    # uma utilização de brinde como se fosse somente desconto monetário.
    fingerprint = hashlib.sha256(json.dumps(
        ["brinde-fisico-v1", fingerprint, str(ponto), plano], sort_keys=True).encode()).hexdigest()
    try:
        with env.conn.transaction():
            U._lock(env, ctx.canal)
            anterior = U._buscar(env, cid, ctx.canal, referencia)
            if anterior:
                if anterior["impressao"] != fingerprint:
                    raise ValueError("A operação já foi reservada com outros dados.")
                return _conferir_anterior(env, cid, anterior, plano, ponto)
            ctx = replace(ctx, agora=clock.now())
            regras, saldos, nomes = U._regras_e_saldos(env, ctx, cid, planejar_brindes=True)
            resultado = simular(itens, regras, ctx, saldo_limites=saldos)
            if not resultado.brindes or _plano(resultado.brindes) != plano or resultado.liquido != total:
                raise ValueError("O preço ou o plano de brindes mudou. Faça uma nova cotação.")
            congelados = _custos(env, cid, ponto, plano)
            uid = U._gravar(env, cid, referencia, itens, ctx, resultado, nomes, fingerprint, doc,
                            brindes=congelados)
            for b in congelados:
                env.conn.execute(
                    "INSERT INTO catalogo_promocao_brinde "
                    "(company_id,uso_id,regra_id,item,produto_id,quantidade_elegivel,quantidade_brinde,custo_unitario) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (cid, uid, b["regra"], b["item"], b["produto"], b["quantidade_elegivel"],
                     b["quantidade"], b["custo_unitario"]))
                env.conn.execute(
                    "INSERT INTO estoque_promocao_brinde(company_id,uso_id,regra_id,item,ponto_id,produto_id,quantidade) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (cid, uid, b["regra"], b["item"], ponto, b["produto"], b["quantidade"]))
            return U._buscar(env, cid, ctx.canal, referencia)
    except LockNotAvailable as exc:
        raise ValueError("Estoque em atualização. Faça uma nova cotação.") from exc
    except CheckViolation as exc:
        if "Estoque disponível insuficiente" not in str(exc):
            raise
        raise ValueError("Estoque insuficiente para o brinde. Faça uma nova cotação.") from exc
