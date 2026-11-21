"""Relatórios dos serviços: OS por situação, faturamento por tipo, horas por técnico, aprovação de orçamentos e agenda."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

from mooduo.orm import Filter

LIMITE = 5000
ZERO = Decimal("0")


def _dinheiro(v) -> Decimal:
    return Decimal(str(v or 0))


def periodo_padrao(hoje: dt.date) -> tuple[dt.date, dt.date]:
    return hoje.replace(day=1), hoje


def resumo(env, de: dt.date, ate: dt.date, tipo_id=None) -> dict:
    """Números do período [de, ate] pela data de entrada da OS (e pelo início, nos apontamentos e agendamentos)."""
    dom = Filter.and_(Filter.ge("data_entrada", de), Filter.le("data_entrada", ate))
    if tipo_id:
        dom = Filter.and_(dom, Filter.eq("tipo_id", tipo_id))
    ordens = list(env["svc.ordem"].search(dom, limit=LIMITE))
    situacoes = {s.id: s.nome for s in env["svc.situacao"].search(Filter.TRUE, limit=500)}
    tipos = {t.id: t.nome for t in env["svc.tipo"].search(Filter.TRUE, limit=200)}
    nomes = {p.id: p.display_name for p in env["core.parceiro"].search(Filter.eq("eh_funcionario", True), limit=500)}

    por_situacao: dict[str, int] = defaultdict(int)
    por_tipo: dict[str, dict] = defaultdict(lambda: {"os": 0, "fechadas": 0, "faturado": ZERO, "dias": 0})
    for o in ordens:
        if o.estado == "aberta":
            por_situacao[situacoes.get(o.situacao_id) or "Sem situação"] += 1
        t = por_tipo[tipos.get(o.tipo_id) or "Sem tipo"]
        t["os"] += 1
        if o.estado == "fechada":
            t["fechadas"] += 1
            t["faturado"] += _dinheiro(o.total)
            if o.data_situacao and o.data_entrada:
                t["dias"] += max((o.data_situacao - o.data_entrada).days, 0)
    for t in por_tipo.values():
        t["ticket"] = (t["faturado"] / t["fechadas"]).quantize(Decimal("0.01")) if t["fechadas"] else ZERO
        t["dias_medios"] = round(t["dias"] / t["fechadas"], 1) if t["fechadas"] else None
    faturado = sum((t["faturado"] for t in por_tipo.values()), ZERO)

    ids = {o.id for o in ordens}
    minutos: dict[str, int] = defaultdict(int)
    apontadas: dict[str, set] = defaultdict(set)
    for a in env["svc.apontamento"].search(
            Filter.and_(Filter.ge("inicio", dt.datetime.combine(de, dt.time.min)),
                        Filter.lt("inicio", dt.datetime.combine(ate + dt.timedelta(days=1), dt.time.min))), limit=LIMITE):
        nome = nomes.get(a.tecnico_id) or "Sem técnico"
        minutos[nome] += a.minutos or 0
        apontadas[nome].add(a.ordem_id)
    os_por_tecnico: dict[str, int] = defaultdict(int)
    for o in ordens:
        if o.funcionario_id:
            os_por_tecnico[nomes.get(o.funcionario_id) or "Sem técnico"] += 1
    tecnicos = [{"nome": n, "os": os_por_tecnico.get(n, 0), "horas": round(minutos.get(n, 0) / 60, 1),
                 "os_apontadas": len(apontadas.get(n, ()))}
                for n in sorted(set(os_por_tecnico) | set(minutos))]

    aprov = defaultdict(int)
    for a in env["svc.aprovacao"].search(Filter.TRUE, limit=LIMITE):
        if a.ordem_id in ids:
            aprov[a.estado] += 1
    decididas = aprov["aprovado"] + aprov["recusado"]

    ag = defaultdict(int)
    for a in env["svc.agendamento"].search(
            Filter.and_(Filter.ge("inicio", dt.datetime.combine(de, dt.time.min)),
                        Filter.lt("inicio", dt.datetime.combine(ate + dt.timedelta(days=1), dt.time.min))), limit=LIMITE):
        ag[a.estado] += 1
    passados = ag["concluido"] + ag["chegou"] + ag["faltou"]

    return {
        "de": de, "ate": ate, "total_os": len(ordens), "faturado": faturado,
        "por_situacao": sorted(por_situacao.items(), key=lambda kv: -kv[1]),
        "por_tipo": sorted(por_tipo.items(), key=lambda kv: -kv[1]["os"]),
        "tecnicos": tecnicos,
        "aprovacoes": {"pendente": aprov["pendente"], "aprovado": aprov["aprovado"], "recusado": aprov["recusado"],
                       "cancelado": aprov["cancelado"],
                       "taxa": round(100 * aprov["aprovado"] / decididas, 1) if decididas else None},
        "agenda": {"agendado": ag["agendado"], "chegou": ag["chegou"], "concluido": ag["concluido"],
                   "cancelado": ag["cancelado"], "faltou": ag["faltou"],
                   "taxa_falta": round(100 * ag["faltou"] / passados, 1) if passados else None},
    }
