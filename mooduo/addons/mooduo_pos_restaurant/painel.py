"""Telas por papel: painel de entrada, caixa (a receber e fechamento do dia) e gerente (indicadores).

Tudo é lido do que já existe (comandas, itens, pagamentos): não há tabela nova de resumo. O dia vai da meia-noite do
relógio local do servidor até agora, como no resto do sistema.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

from mooduo import clock
from mooduo.orm import Filter

from .conta import _ROTULO_FORMA, conta
from .servico import NA_COZINHA, RestauranteErro, avisar_kds

ZERO = Decimal("0")
ATRASO_COZINHA_MIN = 15
COMANDA_PARADA_H = 2
INTERVALO_CHAMADO_S = 60


def inicio_do_periodo(dias: int) -> dt.datetime:
    """Meia-noite local de ``dias - 1`` dias atrás (1 = hoje), com fuso."""
    hoje = dt.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return hoje - dt.timedelta(days=max(int(dias), 1) - 1)


def _mesas(env) -> dict:
    return {m.id: m.nome for m in env["rest.mesa"].search(Filter.TRUE, limit=1000)}


def _onde(c, mesas: dict) -> str:
    if c.tipo == "salao":
        nome = mesas.get(c.mesa_id, "")
        return nome if nome.lower().startswith("mesa") else f"Mesa {nome}"
    return ("Retirada" if c.tipo == "retirada" else "Delivery") + (f" · {c.cliente_nome}" if c.cliente_nome else "")


# ------------------------------------------------------------------ chamado do cliente
def chamar_garcom(env, mesa, motivo: str = "garcom") -> None:
    """O cliente toca em "Chamar o garçom" ou "Pedir a conta" no QR. Um chamado por minuto e mesa."""
    if motivo not in ("garcom", "conta"):
        raise RestauranteErro("Escolha chamar o garçom ou pedir a conta.")
    agora = clock.now()
    if mesa.chamado_em and (agora - mesa.chamado_em).total_seconds() < INTERVALO_CHAMADO_S:
        raise RestauranteErro("O garçom já foi chamado. Aguarde um instante.")
    mesa.write({"chamado_em": agora, "chamado_motivo": motivo})
    avisar_kds(env)


def atender_chamado(env, mesa_id) -> None:
    mesa = env["rest.mesa"].browse([mesa_id])
    if not mesa:
        raise RestauranteErro("Mesa não encontrada.")
    mesa.write({"chamado_em": None, "chamado_motivo": None})
    avisar_kds(env)


def chamados(env) -> list[dict]:
    return [{"id": m.id, "mesa": m.nome, "motivo": m.chamado_motivo or "garcom", "desde": m.chamado_em}
            for m in env["rest.mesa"].search(Filter.not_null("chamado_em"), order="chamado_em", limit=100)]


# ------------------------------------------------------------------ caixa
def fila_caixa(env) -> list[dict]:
    """Comandas abertas, as mais antigas primeiro, com o que falta pagar e se já podem fechar."""
    mesas = _mesas(env)
    agora = clock.now()
    saida = []
    for c in env["rest.comanda"].search(Filter.eq("estado", "aberta"), order="aberta_em, nome", limit=500):
        itens = [i for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c.id), limit=1000) if i.estado != "cancelado"]
        pendentes = sum(1 for i in itens if i.estado != "entregue")
        r = conta(env, c.id)
        minutos = int((agora - c.aberta_em).total_seconds() // 60) if c.aberta_em else 0
        saida.append({
            "id": c.id, "nome": c.nome, "onde": _onde(c, mesas), "tipo": c.tipo, "itens": len(itens), "pendentes": pendentes,
            "total": r["total"], "pago": r["pago"], "restante": r["restante"], "pix_aguardando": r["pendente"],
            "minutos": minutos, "pode_fechar": bool(itens) and pendentes == 0 and r["a_pagar"] <= 0 and r["pendente"] <= 0,
            "sem_itens": not itens, "parada": minutos >= COMANDA_PARADA_H * 60,
        })
    return saida


def resumo_caixa(env, inicio: dt.datetime) -> dict:
    """O que entrou no período: por forma de pagamento, comandas fechadas e ticket médio."""
    pagos = env["rest.pagamento"].search(Filter.and_(Filter.eq("estado", "pago"), Filter.ge("pago_em", inicio)), limit=20000)
    por_forma: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for p in pagos:
        por_forma[_ROTULO_FORMA.get(p.forma, p.forma)] += Decimal(str(p.valor))
    fechadas = list(env["rest.comanda"].search(Filter.and_(Filter.eq("estado", "fechada"), Filter.ge("fechada_em", inicio)), limit=5000))
    total_itens = sum((Decimal(str(c.total)) for c in fechadas), ZERO)
    return {"recebido": sum(por_forma.values(), ZERO), "por_forma": sorted(por_forma.items(), key=lambda kv: -kv[1]),
            "fechadas": len(fechadas), "vendas": total_itens,
            "ticket": (total_itens / len(fechadas)).quantize(Decimal("0.01")) if fechadas else ZERO}


# ------------------------------------------------------------------ gerente
def indicadores(env, dias: int = 1) -> dict:
    inicio = inicio_do_periodo(dias)
    agora = clock.now()
    fechadas = list(env["rest.comanda"].search(Filter.and_(Filter.eq("estado", "fechada"), Filter.ge("fechada_em", inicio)), limit=5000))
    canceladas = list(env["rest.comanda"].search(Filter.and_(Filter.eq("estado", "cancelada"), Filter.ge("aberta_em", inicio)), limit=5000))
    vendas, taxa_total = ZERO, ZERO
    por_tipo: dict[str, list] = {"salao": [0, ZERO], "retirada": [0, ZERO], "delivery": [0, ZERO]}
    picos: dict[int, int] = defaultdict(int)
    for c in fechadas:
        vendas += Decimal(str(c.total))
        taxa_total += conta(env, c.id)["taxa"]
        por_tipo[c.tipo][0] += 1
        por_tipo[c.tipo][1] += Decimal(str(c.total))
        if c.fechada_em:
            picos[c.fechada_em.astimezone().hour] += 1
    ids = [c.id for c in fechadas]
    pratos: dict[str, list] = {}
    cancelados_itens, motivos = 0, defaultdict(int)
    if ids:
        for i in env["rest.comanda_item"].search(Filter.in_("comanda_id", ids), limit=50000):
            if i.estado == "cancelado":
                continue
            d = pratos.setdefault(i.descricao, [ZERO, ZERO])
            d[0] += Decimal(str(i.quantidade))
            d[1] += Decimal(str(i.subtotal))
    do_periodo = [c.id for c in env["rest.comanda"].search(Filter.ge("aberta_em", inicio), limit=5000)]
    if do_periodo:                                   # item cancelado antes de ir à cozinha não tem horário de envio
        for i in env["rest.comanda_item"].search(Filter.and_(Filter.eq("estado", "cancelado"), Filter.in_("comanda_id", do_periodo)),
                                                 limit=20000):
            cancelados_itens += 1
            motivos[(i.motivo_cancelamento or "sem motivo")[:40]] += 1
    top = sorted(pratos.items(), key=lambda kv: -kv[1][1])[:8]
    maior = max((v[1] for _k, v in top), default=ZERO) or Decimal("1")
    abertas = fila_caixa(env)
    na_cozinha = [i for i in env["rest.comanda_item"].search(Filter.in_("estado", NA_COZINHA), limit=2000)]
    atrasados = sum(1 for i in na_cozinha if i.enviado_em and (agora - i.enviado_em).total_seconds() > ATRASO_COZINHA_MIN * 60)
    delivery = defaultdict(int)
    for p in env["rest.ifood_pedido"].search(Filter.ge("recebido_em", inicio), limit=5000):
        if p.estado != "CANCELLED":
            delivery[p.canal or "ifood"] += 1
    pico_max = max(picos.values(), default=0) or 1
    return {
        "dias": dias, "inicio": inicio, "vendas": vendas, "taxa_servico": taxa_total, "comandas": len(fechadas),
        "ticket": (vendas / len(fechadas)).quantize(Decimal("0.01")) if fechadas else ZERO,
        "por_tipo": [("Salão", *por_tipo["salao"]), ("Retirada", *por_tipo["retirada"]), ("Delivery", *por_tipo["delivery"])],
        "delivery_por_canal": {"iFood": delivery.get("ifood", 0), "Delivery Much": delivery.get("dmuch", 0),
                               "99Food": delivery.get("food99", 0)},
        "top": [{"nome": k, "qtd": v[0], "valor": v[1], "pct": int((v[1] / maior) * 100)} for k, v in top],
        "pico": [{"hora": h, "n": picos.get(h, 0), "pct": int(picos.get(h, 0) / pico_max * 100)} for h in range(24) if picos.get(h)],
        "canceladas": len(canceladas), "itens_cancelados": cancelados_itens,
        "motivos": sorted(motivos.items(), key=lambda kv: -kv[1])[:5],
        "abertas": len(abertas), "abertas_valor": sum((a["restante"] for a in abertas), ZERO),
        "paradas": [{"nome": a["nome"], "onde": a["onde"], "minutos": a["minutos"], "total": a["total"]} for a in abertas if a["parada"]],
        "cozinha": len(na_cozinha), "atrasados": atrasados, "chamados": len(chamados(env)),
        "caixa": resumo_caixa(env, inicio),
    }


def painel(env) -> dict:
    """Os números do painel de entrada: o que pede atenção agora."""
    abertas = env["rest.comanda"].search_count(Filter.eq("estado", "aberta"))
    cozinha = env["rest.comanda_item"].search_count(Filter.in_("estado", ("enviado", "preparando")))
    prontos = env["rest.comanda_item"].search_count(Filter.eq("estado", "pronto"))
    delivery = env["rest.ifood_pedido"].search_count(Filter.eq("estado", "PLACED"))
    return {"abertas": abertas, "cozinha": cozinha, "prontos": prontos, "delivery": delivery, "chamados": len(chamados(env))}
