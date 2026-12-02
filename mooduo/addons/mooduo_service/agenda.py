"""Agenda de serviços: horário, recurso (box, bancada, banhista) e técnico, sem choque.

O agendamento não é a OS: ele reserva o horário. "Gerar OS" abre a ordem de serviço com o cliente, o ativo e o
tipo já preenchidos, e liga as duas.
"""

from __future__ import annotations

import datetime as dt

from mooduo.orm import Filter

from .servico import OsErro, _hoje

ESTADOS_QUE_OCUPAM = ("agendado", "chegou", "concluido")
ANO_MIN, ANO_MAX = 2000, 2100                              # janela aceita para o horário (e para o dia do quadro)


def _sem_tz(v):
    return v.replace(tzinfo=None) if isinstance(v, dt.datetime) else v


def conflitos(env, inicio, fim, *, recurso_id=None, tecnico_id=None, ignorar_id=None) -> list:
    """Agendamentos que ocupam o mesmo recurso ou o mesmo técnico no intervalo."""
    quem = []
    if recurso_id:
        quem.append(Filter.eq("recurso_id", recurso_id))
    if tecnico_id:
        quem.append(Filter.eq("tecnico_id", tecnico_id))
    if not quem:
        return []
    dom = Filter.and_(Filter.in_("estado", list(ESTADOS_QUE_OCUPAM)), Filter.lt("inicio", fim), Filter.gt("fim", inicio),
                      Filter.or_(*quem) if len(quem) > 1 else quem[0])
    achados = list(env["svc.agendamento"].search(dom, limit=20))
    return [a for a in achados if not ignorar_id or a.id != ignorar_id]


def preparar_agendamento(model, vals, rec):
    env = model.env
    inicio = vals.get("inicio", rec.inicio if rec else None)
    fim = vals.get("fim", rec.fim if rec else None)
    tipo_id = vals.get("tipo_id", rec.tipo_id if rec else None)
    if not tipo_id and not rec:                              # sem tipo: o do ramo da empresa
        from .servico import tipo_do_ramo

        padrao = tipo_do_ramo(env)
        if padrao:
            tipo_id = vals["tipo_id"] = padrao.id
    for rotulo, campo in (("início", "inicio"), ("fim", "fim")):       # só o que está sendo gravado: horário antigo ainda cancela
        valor = vals.get(campo)
        if isinstance(valor, dt.datetime) and not ANO_MIN <= valor.year <= ANO_MAX:
            raise OsErro(f"O {rotulo} do agendamento precisa estar entre os anos {ANO_MIN} e {ANO_MAX}.")
    if inicio and not fim and tipo_id:                        # a duração padrão do tipo sugere o fim
        tipo = env["svc.tipo"].browse([tipo_id])
        if tipo and tipo.duracao_min:
            fim = vals["fim"] = inicio + dt.timedelta(minutes=int(tipo.duracao_min))
    if not inicio:
        raise OsErro("Informe o início do agendamento.")
    if not fim:
        raise OsErro("Informe o fim do agendamento.")
    if fim <= inicio:
        raise OsErro("O fim precisa ser depois do início.")
    estado = vals.get("estado", rec.estado if rec else "agendado")
    if estado in ESTADOS_QUE_OCUPAM:
        recurso_id = vals.get("recurso_id", rec.recurso_id if rec else None)
        tecnico_id = vals.get("tecnico_id", rec.tecnico_id if rec else None)
        for c in conflitos(env, inicio, fim, recurso_id=recurso_id, tecnico_id=tecnico_id,
                           ignorar_id=rec.id if rec else None):
            onde = "o recurso" if recurso_id and c.recurso_id == recurso_id else "o técnico"
            raise OsErro(f"Choque de horário: {onde} já está ocupado das {_sem_tz(c.inicio):%H:%M} às "
                         f"{_sem_tz(c.fim):%H:%M} de {_sem_tz(c.inicio):%d/%m} ({c.titulo or 'agendamento'}).")
    if not vals.get("titulo") and not (rec and rec.titulo):
        cli = vals.get("cliente_id") or (rec.cliente_id if rec else None)
        ativo = vals.get("ativo_id") or (rec.ativo_id if rec else None)
        partes = []
        if ativo:
            partes.append(env["svc.ativo"].browse([ativo]).nome)
        if cli:
            partes.append(env["core.parceiro"].browse([cli]).display_name)
        vals["titulo"] = " · ".join(p for p in partes if p) or "Agendamento"
    return vals


_ESTADOS_DESTINO = {"chegou": ("agendado",), "cancelado": ("agendado", "chegou"), "faltou": ("agendado",),
                    "concluido": ("chegou",)}


def mudar_estado(env, ag, novo: str):
    ag = env["svc.agendamento"].browse([ag.id])
    if not ag:
        raise OsErro("Agendamento não encontrado nesta empresa.")
    if ag.estado not in _ESTADOS_DESTINO.get(novo, ()):
        raise OsErro("Este agendamento não pode ir para esse estado agora.")
    ag.write({"estado": novo})
    return env["svc.agendamento"].browse([ag.id])


def iniciar(env, ag):
    """Começa o atendimento: a cliente chegou e a comanda (ou OS) abre com o serviço do agendamento."""
    ag = env["svc.agendamento"].browse([ag.id])
    if not ag:
        raise OsErro("Agendamento não encontrado nesta empresa.")
    if ag.ordem_id:
        if ag.estado == "agendado":
            mudar_estado(env, ag, "chegou")
        return env["svc.ordem"].browse([ag.ordem_id])
    return gerar_os(env, ag)


def finalizar(env, ag):
    """Termina o atendimento: garante a comanda, conclui o horário e devolve a comanda para cobrar."""
    ag = env["svc.agendamento"].browse([ag.id])
    if not ag:
        raise OsErro("Agendamento não encontrado nesta empresa.")
    if ag.estado in ("cancelado", "faltou"):
        raise OsErro("Agendamento cancelado ou com falta não é finalizado.")
    ordem = iniciar(env, ag)
    ag = env["svc.agendamento"].browse([ag.id])
    if ag.estado == "chegou":
        mudar_estado(env, ag, "concluido")
    return env["svc.ordem"].browse([ordem.id])


def gerar_os(env, ag):
    """Abre a OS do agendamento e marca que o cliente chegou."""
    ag = env["svc.agendamento"].browse([ag.id])
    if not ag:
        raise OsErro("Agendamento não encontrado nesta empresa.")
    if ag.ordem_id:
        raise OsErro("Este agendamento já tem uma OS.")
    if ag.estado in ("cancelado", "faltou"):
        raise OsErro("Agendamento cancelado ou com falta não gera OS.")
    if not ag.cliente_id:
        raise OsErro("Informe o cliente no agendamento antes de gerar a OS.")
    vals = {"parceiro_id": ag.cliente_id, "defeito": (ag.observacao or ag.titulo or "Atendimento agendado").strip(),
            "funcionario_id": ag.tecnico_id}
    if ag.tipo_id:
        vals["tipo_id"] = ag.tipo_id
    if ag.ativo_id:
        vals["ativo_id"] = ag.ativo_id
        vals["atende"] = "ativo"
    elif ag.tipo_id:
        vals["atende"] = "nenhum"
    ordem = env["svc.ordem"].create({k: v for k, v in vals.items() if v})
    novos = {"ordem_id": ordem.id}
    if ag.estado == "agendado":
        novos["estado"] = "chegou"
    ag.write(novos)
    return env["svc.ordem"].browse([ordem.id])


def do_periodo(env, dia: dt.date, fim: dt.date, recurso_id=None) -> list:
    """Agendamentos que começam em [dia, fim), do mais cedo ao mais tarde (cancelados incluídos)."""
    dom = Filter.and_(Filter.ge("inicio", dt.datetime.combine(dia, dt.time.min)),
                      Filter.lt("inicio", dt.datetime.combine(fim, dt.time.min)))
    if recurso_id:
        dom = Filter.and_(dom, Filter.eq("recurso_id", recurso_id))
    return list(env["svc.agendamento"].search(dom, order="inicio, id", limit=500))


def hoje(env) -> dt.date:
    return _hoje(env)
