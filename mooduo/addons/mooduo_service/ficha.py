"""Ficha da cliente do salão e da barbearia: o que a recepção e o profissional precisam saber antes de atender.

Reúne o cadastro (anamnese, alergias, preferências), o histórico de atendimentos, os próximos horários e as fotos
anexadas aos atendimentos (o anexo que a comanda já tem). Só leitura: o cadastro se edita no formulário da cliente.
"""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Filter

from . import agenda as AG
from . import lembrete as LB
from .servico import OsErro

ZERO = Decimal("0.00")
LIMITE_FOTOS = 48


def _din(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def _servicos_da_ordem(env, ordem) -> str:
    nomes = []
    for it in env["svc.item"].search(Filter.eq("ordem_id", ordem.id), order="sequencia, id", limit=200):
        if it.tipo == "servico" and (it.descricao or "").strip():
            nomes.append(it.descricao.strip())
    if not nomes and ordem.tipo_id:
        tipo = env["svc.tipo"].browse([ordem.tipo_id])
        if tipo:
            nomes.append(tipo.nome)
    return ", ".join(nomes)


def ficha_da_cliente(env, cliente_id, filtro_ordens=None) -> dict:
    """Dados da ficha. ``filtro_ordens`` limita o histórico (o profissional só vê os atendimentos dele)."""
    pessoa = env["core.parceiro"].browse([cliente_id])
    if not pessoa:
        raise OsErro("Cliente não encontrada nesta empresa.")
    dom = Filter.eq("parceiro_id", pessoa.id)
    if filtro_ordens is not None:
        dom = Filter.and_(dom, filtro_ordens)
    ordens = list(env["svc.ordem"].search(dom, order="data_entrada desc, nome", limit=300))
    historico, gasto, pagas, ultima = [], ZERO, 0, None
    for o in ordens:
        total = _din(o.total)
        pro = env["core.parceiro"].browse([o.funcionario_id]) if o.funcionario_id else None
        if o.estado == "fechada":
            pagas += 1
            gasto += total
            ultima = ultima or o.data_entrada
        historico.append({"id": o.id, "nome": o.nome or "", "data": o.data_entrada, "estado": o.estado,
                          "servicos": _servicos_da_ordem(env, o), "profissional": LB._nome_curto(pro),
                          "total": total})
    hoje = AG.hoje(env)
    proximos = []
    for a in env["svc.agendamento"].search(Filter.and_(Filter.eq("cliente_id", pessoa.id),
                                                       Filter.eq("estado", "agendado")), order="inicio", limit=50):
        ini = AG._sem_tz(a.inicio)
        if ini.date() >= hoje:
            tipo = env["svc.tipo"].browse([a.tipo_id]) if a.tipo_id else None
            pro = env["core.parceiro"].browse([a.tecnico_id]) if a.tecnico_id else None
            proximos.append({"id": a.id, "quando": ini, "servico": tipo.nome if tipo else (a.titulo or ""),
                             "profissional": LB._nome_curto(pro), "confirmacao": a.confirmacao or ""})
    fotos = []
    ids = [o.id for o in ordens]
    if ids:
        nomes = {o.id: (o.nome or "") for o in ordens}
        for fid, oid, legenda, criado in env.conn.execute(
                "SELECT id, ordem_id, legenda, criado_em FROM svc_anexo WHERE tipo = 'foto' AND ordem_id = ANY(%s) "
                "ORDER BY criado_em DESC NULLS LAST LIMIT %s", (ids, LIMITE_FOTOS)).fetchall():
            fotos.append({"id": fid, "ordem_id": oid, "ordem": nomes.get(oid, ""), "legenda": legenda or "",
                          "quando": criado})
    return {"id": pessoa.id, "nome": pessoa.display_name, "telefone": getattr(pessoa, "telefone", "") or "",
            "email": getattr(pessoa, "email", "") or "",
            "alergias": (pessoa.salao_alergias or "").strip(), "anamnese": (pessoa.salao_anamnese or "").strip(),
            "preferencias": (pessoa.salao_preferencias or "").strip(),
            "resumo": {"atendimentos": len(ordens), "pagos": pagas, "gasto": gasto, "ultima": ultima,
                       "ticket": (gasto / pagas).quantize(Decimal("0.01")) if pagas else ZERO},
            "historico": historico, "proximos": proximos, "fotos": fotos}
