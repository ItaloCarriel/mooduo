"""Preparação da cota offline de uma cesta exata, antes de desconectar.

Primitiva interna, sem rota, agendamento, emissão de voucher ou entrega ao
navegador. A futura integração deverá autorizar terminal/sessão e construir
itens e pagamento pelos cadastros reais. Até existir comprovante de resgate e
sincronização, as cotas preparadas são imutáveis e não expiram no ledger.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta, timezone
from uuid import UUID

from mooduo import clock
from mooduo.orm import AccessError

from . import promocoes_uso as U
from .promocoes import dinheiro, simular

PREFIXO = "offline:"
VIGENCIA_MAXIMA = timedelta(minutes=30)


def _uuid(valor):
    try:
        return str(UUID(str(valor)))
    except (ValueError, TypeError) as exc:
        raise ValueError("Identificação da reserva offline inválida.") from exc


def _instante(valor):
    return valor.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _preparar(env, itens, ctx, *,
              caixa_id, sessao_id, venda_id, uuid_local, total_esperado):
    """Congela uma reserva por UUID local, limitada à vigência da campanha.

    Somente cesta anônima sem cupom, sem brinde, sem preço legado e com uma
    forma dinheiro ativa da empresa. Retorna metadados internos, NÃO permissão
    de cobrar offline. Repetição precisa corresponder a todos os dados.
    """
    if ctx.canal != "pdv" or ctx.empresa != str(env.company_id):
        raise AccessError("Reserva offline pertence ao PDV da empresa ativa.")
    if ctx.cupom.strip() or ctx.grupos_clientes or len(ctx.formas_pagamento) != 1:
        raise ValueError("Cota offline exige cesta sem cupom/grupo e uma forma de pagamento.")
    if not itens or len(itens) > 500 or len({i.id for i in itens}) != len(itens) or any(i.bloqueado for i in itens):
        raise ValueError("Cesta offline inválida ou com preço legado.")
    cid = U._empresa(env, "pdv")
    caixa, sessao, venda, local = map(_uuid, (caixa_id, sessao_id, venda_id, uuid_local))
    forma = _uuid(next(iter(ctx.formas_pagamento)))
    # Mesma ordem do caixa conectado: forma antes da trava de cota.
    if not env.conn.execute(
        "SELECT 1 FROM pgto_forma WHERE company_id=%s AND id=%s "
        "AND ativo AND tipo='dinheiro' FOR SHARE", (cid, forma),
    ).fetchone():
        raise ValueError("Cota offline exige forma dinheiro ativa desta empresa.")
    U._lock(env, "pdv")
    ref = PREFIXO + local
    total = dinheiro(total_esperado)
    agora = clock.now()
    doc = {"tipo": "cota_offline_v1", "caixa": caixa, "sessao": sessao,
           "uuid_local": local, "forma": forma, "venda": venda}
    anterior = U._buscar(env, cid, "pdv", ref)
    if anterior:
        congelado = anterior["snapshot"]["documento"]
        impressao, _ = U._impressao_documento(itens, ctx, total, congelado)
        if (any(congelado.get(k) != v for k, v in doc.items())
                or anterior["impressao"] != impressao
                or anterior["estado"] != "reservado"):
            raise ValueError("A reserva offline já existe com outros dados.")
        return _metadados(anterior, agora)
    if env.conn.execute(
        "SELECT 1 FROM catalogo_promocao_uso WHERE company_id=%s AND canal='pdv' "
        "AND referencia LIKE 'offline:%%' AND snapshot->'documento'->>'venda'=%s",
        (cid, venda),
    ).fetchone():
        raise ValueError("Esta venda já possui uma reserva offline.")
    ctx = replace(ctx, agora=agora)
    regras, saldos, nomes = U._regras_e_saldos(env, ctx, cid)
    resultado = simular(itens, regras, ctx, saldo_limites=saldos)
    if not resultado.descontos or resultado.brindes or resultado.liquido != total:
        raise ValueError("Não há desconto offline disponível para o total aceito.")
    aplicadas = {b.regra for b in resultado.descontos}
    # Não se faz fallback para campanha alternativa: o desconto aceito deve
    # continuar idêntico. A vigência de cada desconto limita o compromisso.
    fim = min([agora + VIGENCIA_MAXIMA] +
              [r.campanha.fim for r in regras if r.id in aplicadas])
    if fim <= agora:
        raise ValueError("Vigência offline encerrada.")
    doc["emitida_em"] = _instante(agora)
    doc["expira_em"] = _instante(fim)
    impressao, doc = U._impressao_documento(itens, ctx, total, doc)
    with env.conn.transaction():
        U._gravar(env, cid, ref, itens, ctx, resultado, nomes, impressao, doc)
    return _metadados(U._buscar(env, cid, "pdv", ref), agora)


def _metadados(uso, agora):
    doc = uso["snapshot"]["documento"]
    return {"uso_id": str(uso["id"]), "referencia": uso["referencia"],
            "impressao": uso["impressao"], "expira_em": doc["expira_em"],
            "vigente": _instante(agora) < doc["expira_em"],
            "permite_cobrar_offline": False}
