"""Relatórios dos serviços (OS, atendimentos e comandas) no menu Imprimir das listas.

Trazem para as listas o que a página Serviços › Relatórios mostrava: resumo, abertos por situação, por tipo de
atendimento, por profissional (com as horas), aprovação de orçamentos e o resumo da agenda. Cada um vale para as
linhas marcadas ou, sem marcação, para o filtro atual da lista (período, situação, busca). Registrados em
``relatorios_listas.RELATORIOS`` (o da comissão por profissional, do salão, continua lá).
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from mooduo.orm import Filter

ZERO = Decimal("0")
LIMITE = 5000


def _ramo(env) -> str:
    from ..views import ramo_do_env

    return ramo_do_env(env)


def _termos(env) -> dict:
    """Como o ramo chama a OS e quem atende (pet shop, salão e barbearia falam em atendimento e profissional)."""
    ramo = _ramo(env)
    atendimento = ramo in ("petshop", "salao", "barbearia")
    pessoa = {"barbearia": "Barbeiro", "petshop": "Profissional", "salao": "Profissional"}.get(ramo, "Técnico")
    return {"os": "Atendimentos" if atendimento else "OS", "pessoa": pessoa, "cliente": "Tutor" if ramo == "petshop" else "Cliente"}


def _din(v) -> Decimal:
    return Decimal(str(v or 0))


def _nomes(env, model: str, ids) -> dict:
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    return {r.id: r.display_name for r in env[model].browse(ids)}


def _ordens(env, ids):
    from .relatorios_listas import _registros

    return _registros(env, "svc.ordem", ids, "data_entrada, nome")


def resumo_periodo(env, ids):
    from .relatorios_listas import _brl, _data, _tabela

    t = _termos(env)
    ordens = _ordens(env, ids)
    por_estado = defaultdict(int)
    faturado = ZERO
    for o in ordens:
        por_estado[o.estado] += 1
        if o.estado == "fechada":
            faturado += _din(o.total)
    fechadas = por_estado["fechada"]
    datas = [o.data_entrada for o in ordens if o.data_entrada]
    linhas = [
        ["Período (data de entrada)", f"{_data(min(datas))} a {_data(max(datas))}" if datas else "—"],
        [f"{t['os']} no recorte", len(ordens)],
        ["Abertas", por_estado["aberta"]],
        ["Fechadas (recebidas)", fechadas],
        ["Canceladas", por_estado["cancelada"]],
        ["Faturado (fechadas)", _brl(faturado)],
        ["Ticket médio", _brl((faturado / fechadas).quantize(Decimal("0.01")) if fechadas else ZERO)],
    ]
    return _tabela(["Indicador", "Valor"], linhas, None, {1}), len(ordens)


def abertos_por_situacao(env, ids):
    from .relatorios_listas import _tabela

    t = _termos(env)
    ordens = [o for o in _ordens(env, ids) if o.estado == "aberta"]
    nomes = _nomes(env, "svc.situacao", [o.situacao_id for o in ordens])
    contagem = defaultdict(int)
    for o in ordens:
        contagem[nomes.get(o.situacao_id) or "Sem situação"] += 1
    linhas = [[n, q] for n, q in sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0]))]
    return _tabela(["Situação", f"{t['os']} abertos" if t["os"] == "Atendimentos" else "OS abertas"], linhas,
                   ["Total", len(ordens)], {1}), len(ordens)


def por_tipo(env, ids):
    from .relatorios_listas import _brl, _tabela

    t = _termos(env)
    ordens = _ordens(env, ids)
    nomes = _nomes(env, "svc.tipo", [o.tipo_id for o in ordens])
    grupos: dict = defaultdict(lambda: {"os": 0, "fechadas": 0, "faturado": ZERO, "dias": 0})
    for o in ordens:
        g = grupos[nomes.get(o.tipo_id) or "Sem tipo"]
        g["os"] += 1
        if o.estado == "fechada":
            g["fechadas"] += 1
            g["faturado"] += _din(o.total)
            if o.data_situacao and o.data_entrada:
                g["dias"] += max((o.data_situacao - o.data_entrada).days, 0)
    linhas, tot_os, tot_f, tot_v = [], 0, 0, ZERO
    for nome, g in sorted(grupos.items(), key=lambda kv: (-kv[1]["os"], kv[0])):
        ticket = (g["faturado"] / g["fechadas"]).quantize(Decimal("0.01")) if g["fechadas"] else ZERO
        dias = f"{g['dias'] / g['fechadas']:.1f}".replace(".", ",") if g["fechadas"] else "—"
        linhas.append([nome, g["os"], g["fechadas"], _brl(g["faturado"]), _brl(ticket), dias])
        tot_os, tot_f, tot_v = tot_os + g["os"], tot_f + g["fechadas"], tot_v + g["faturado"]
    cab = ["Tipo de atendimento", t["os"], "Recebidos" if t["os"] == "Atendimentos" else "Recebidas", "Faturado",
           "Ticket médio", "Dias até receber"]
    return _tabela(cab, linhas, ["Total", tot_os, tot_f, _brl(tot_v), "", ""], {1, 2, 3, 4, 5}), len(ordens)


def por_profissional(env, ids):
    """OS por profissional (funcionário da OS) e as horas apontadas nessas OS, por quem apontou."""
    from .relatorios_listas import _tabela

    t = _termos(env)
    ordens = _ordens(env, ids)
    oids = [o.id for o in ordens]
    apont = list(env["svc.apontamento"].search(Filter.in_("ordem_id", oids), limit=LIMITE)) if oids else []
    nomes = _nomes(env, "core.parceiro", [o.funcionario_id for o in ordens] + [a.tecnico_id for a in apont])
    sem = f"(sem {t['pessoa'].lower()})"
    grupos: dict = defaultdict(lambda: {"os": 0, "fechadas": 0, "minutos": 0, "apontadas": set()})
    for o in ordens:
        g = grupos[nomes.get(o.funcionario_id) or sem]
        g["os"] += 1
        g["fechadas"] += 1 if o.estado == "fechada" else 0
    for a in apont:
        g = grupos[nomes.get(a.tecnico_id) or sem]
        g["minutos"] += a.minutos or 0
        g["apontadas"].add(a.ordem_id)

    def horas(m):
        return f"{m / 60:.1f}".replace(".", ",")

    linhas = [[n, g["os"], g["fechadas"], len(g["apontadas"]), horas(g["minutos"])]
              for n, g in sorted(grupos.items(), key=lambda kv: (-kv[1]["os"], kv[0]))]
    tot_min = sum(g["minutos"] for g in grupos.values())
    cab = [t["pessoa"], t["os"], "Fechadas", "Com horas apontadas", "Horas"]
    return _tabela(cab, linhas, ["Total", len(ordens), sum(g["fechadas"] for g in grupos.values()), "", horas(tot_min)],
                   {1, 2, 3, 4}), len(ordens)


_ROTULO_APROVACAO = {"aprovado": "Aprovados", "recusado": "Recusados", "pendente": "Pendentes", "cancelado": "Cancelados"}


def aprovacoes(env, ids):
    from .relatorios_listas import _tabela

    ordens = _ordens(env, ids)
    oids = [o.id for o in ordens]
    contagem = defaultdict(int)
    if oids:
        for a in env["svc.aprovacao"].search(Filter.in_("ordem_id", oids), limit=LIMITE):
            contagem[a.estado] += 1
    decididas = contagem["aprovado"] + contagem["recusado"]
    linhas = [[r, contagem[k]] for k, r in _ROTULO_APROVACAO.items()]
    taxa = f"{100 * contagem['aprovado'] / decididas:.1f}%".replace(".", ",") if decididas else "—"
    linhas.append(["Taxa de aprovação (aprovados ÷ decididos)", taxa])
    return _tabela(["Orçamentos", "Quantidade"], linhas, None, {1}), len(ordens)


_ESTADOS_AGENDA = (("agendado", "Agendados"), ("chegou", "Chegaram"), ("concluido", "Concluídos"),
                   ("cancelado", "Cancelados"), ("faltou", "Faltas"))


def resumo_agenda(env, ids):
    """Agendamentos por profissional e situação, com a taxa de falta (faltas ÷ concluídos, chegadas e faltas)."""
    from .relatorios_listas import _data, _registros, _tabela

    t = _termos(env)
    ags = _registros(env, "svc.agendamento", ids, "inicio")
    nomes = _nomes(env, "core.parceiro", [a.tecnico_id for a in ags])
    sem = f"(sem {t['pessoa'].lower()})"
    grupos: dict = defaultdict(lambda: defaultdict(int))
    total = defaultdict(int)
    for a in ags:
        grupos[nomes.get(a.tecnico_id) or sem][a.estado] += 1
        total[a.estado] += 1

    def taxa(c):
        passados = c["concluido"] + c["chegou"] + c["faltou"]
        return f"{100 * c['faltou'] / passados:.1f}%".replace(".", ",") if passados else "—"

    linhas = [[n] + [c[k] for k, _r in _ESTADOS_AGENDA] + [taxa(c)] for n, c in sorted(grupos.items())]
    datas = [a.inicio for a in ags if a.inicio]
    nota = (f'<p class="rel-resumo">Agendamentos de {_data(min(datas))} a {_data(max(datas))}.</p>' if datas else "")
    cab = [t["pessoa"]] + [r for _k, r in _ESTADOS_AGENDA] + ["Taxa de falta"]
    tot = ["Total"] + [total[k] for k, _r in _ESTADOS_AGENDA] + [taxa(total)]
    return nota + _tabela(cab, linhas, tot, {1, 2, 3, 4, 5, 6}), len(ags)


def registrar_todos() -> None:
    from .relatorios_listas import registrar

    registrar("svc.ordem", "resumo", "Resumo do período", resumo_periodo)
    registrar("svc.ordem", "abertas_situacao", "Abertos por situação", abertos_por_situacao)
    registrar("svc.ordem", "por_tipo", "Por tipo de atendimento (faturado, ticket e dias)", por_tipo)
    registrar("svc.ordem", "por_profissional", "Por profissional (atendimentos e horas)", por_profissional)
    registrar("svc.ordem", "aprovacoes", "Aprovação de orçamentos", aprovacoes)
    registrar("svc.agendamento", "resumo_agenda", "Resumo da agenda (situação e faltas)", resumo_agenda)
