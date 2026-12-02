"""Lembrete e confirmação do horário (salão e barbearia).

Cada mensagem fica na fila de mensagens ao cliente (``svc.notificacao``), pronta para enviar: nada sai daqui. O envio é
o de sempre: o botão da fila, ou o envio automático se a empresa ligou o canal em Configurações › Serviços. O texto leva
um link público (sem login) em que a cliente confirma ou cancela o horário.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets

from mooduo import clock
from mooduo.orm import Filter

from . import agenda as AG
from . import mensagens as MS
from .servico import OsErro

# Modelos de mensagem do salão. Chaves: {cliente} {servico} {profissional} {dia} {hora} {empresa} {link}
MODELOS = {
    "confirmacao": {
        "rotulo": "Pedir confirmação",
        "assunto": "Seu horário em {empresa}",
        "texto": ("Olá {cliente}! Seu horário de {servico} está marcado para {dia} às {hora}{com}. "
                  "Para confirmar ou cancelar: {link} {empresa}"),
    },
    "lembrete": {
        "rotulo": "Enviar lembrete",
        "assunto": "Lembrete do seu horário em {empresa}",
        "texto": ("Olá {cliente}! Passando para lembrar do seu horário de {servico}: {dia} às {hora}{com}. "
                  "Confirme ou cancele por aqui: {link} {empresa}"),
    },
}
DIAS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
ESTADOS_COM_LINK = ("agendado",)


def link_do(ag) -> str:
    return f"/aprovar/horario/{ag.company_id}/{ag.token_confirmacao}"


def garantir_token(env, ag):
    ag = env["svc.agendamento"].browse([ag.id])
    if not ag.token_confirmacao:
        ag.write({"token_confirmacao": secrets.token_urlsafe(18)})
        ag = env["svc.agendamento"].browse([ag.id])
    return ag


def _nome_curto(pessoa) -> str:
    """Nome da pessoa sem o CPF/CNPJ do ``display_name``: vai no texto para a cliente e na ficha."""
    if not pessoa:
        return ""
    return (getattr(pessoa, "nome", "") or pessoa.display_name or "").strip()


def _dados(env, ag) -> dict:
    cliente = env["core.parceiro"].browse([ag.cliente_id]) if ag.cliente_id else None
    tipo = env["svc.tipo"].browse([ag.tipo_id]) if ag.tipo_id else None
    pro = env["core.parceiro"].browse([ag.tecnico_id]) if ag.tecnico_id else None
    empresa = env["core.company"].browse([ag.company_id])
    ini = AG._sem_tz(ag.inicio)
    nome = _nome_curto(cliente)
    return {"cliente": nome.split()[0].title() if nome else "cliente",
            "servico": (tipo.nome if tipo else "") or (ag.titulo or "atendimento"),
            "profissional": _nome_curto(pro),
            "com": f" com {_nome_curto(pro)}" if pro and _nome_curto(pro) else "",
            "dia": f"{DIAS[ini.weekday()]}, {ini:%d/%m}", "hora": f"{ini:%H:%M}",
            "empresa": ((empresa.nome_fantasia or empresa.razao_social) if empresa else "") or "",
            "link": "{link}"}                                      # o endereço completo entra na hora de mostrar


def _contato(env, ag) -> tuple[str, str]:
    """(canal, destino): WhatsApp se a cliente tem telefone, senão e-mail."""
    pessoa = env["core.parceiro"].browse([ag.cliente_id]) if ag.cliente_id else None
    tel = re.sub(r"\D", "", (getattr(pessoa, "telefone", "") or "")) if pessoa else ""
    email = (getattr(pessoa, "email", "") or "").strip() if pessoa else ""
    if tel:
        return "whatsapp", tel
    if email:
        return "email", email
    return "whatsapp", ""


def preparar_mensagem(env, ag, modelo: str):
    """Deixa na fila a mensagem do horário (``confirmacao`` ou ``lembrete``). Já havendo uma igual para enviar, devolve
    essa em vez de repetir. Não envia nada."""
    if modelo not in MODELOS:
        raise OsErro("Modelo de mensagem desconhecido.")
    ag = env["svc.agendamento"].browse([ag.id])
    if not ag:
        raise OsErro("Agendamento não encontrado nesta empresa.")
    if ag.estado not in ESTADOS_COM_LINK:
        raise OsErro("Só horário agendado recebe lembrete ou pedido de confirmação.")
    if not ag.cliente_id:
        raise OsErro("Informe o cliente no agendamento.")
    ag = garantir_token(env, ag)
    assunto_modelo = MODELOS[modelo]["assunto"]
    ja = env["svc.notificacao"].search(Filter.and_(
        Filter.eq("agendamento_id", ag.id), Filter.eq("estado", "pendente"), Filter.eq("assunto", MS.preencher(
            assunto_modelo, _dados(env, ag)))), limit=1)
    if ja:
        return ja
    dados = _dados(env, ag)
    canal, destino = _contato(env, ag)
    return env["svc.notificacao"].create({
        "agendamento_id": ag.id, "canal": canal, "destino": destino or None,
        "assunto": MS.preencher(assunto_modelo, dados), "texto": MS.preencher(MODELOS[modelo]["texto"], dados),
        "link": link_do(ag), "estado": "pendente", "criada_em": clock.now(), "usuario": MS._usuario(env)})


def gerar_lembretes(env, dia: dt.date, modelo: str = "lembrete") -> list:
    """Uma mensagem na fila para cada horário agendado do dia, com cliente. Para a rotina do dia anterior."""
    feitas = []
    for ag in AG.do_periodo(env, dia, dia + dt.timedelta(days=1)):
        if ag.estado in ESTADOS_COM_LINK and ag.cliente_id:
            feitas.append(preparar_mensagem(env, ag, modelo))
    return feitas


def mensagens_do_agendamento(env, ag_id) -> list:
    return list(env["svc.notificacao"].search(Filter.eq("agendamento_id", ag_id), order="criada_em desc, id",
                                              limit=200))


# ------------------------------------------------------------------ resposta da cliente (link público)
def do_token(env, token: str):
    if not token:
        return None
    ag = env["svc.agendamento"].search(Filter.eq("token_confirmacao", token), limit=1)
    return ag or None


def _conferir_aberto(env, ag) -> None:
    if ag.estado == "cancelado":
        raise OsErro("Este horário já foi cancelado.")
    if ag.estado != "agendado":
        raise OsErro("Este horário já foi atendido ou encerrado.")
    if AG._sem_tz(ag.inicio).date() < AG.hoje(env):
        raise OsErro("Este horário já passou. Fale com a empresa para marcar outro.")


def responder_horario(env, token: str, confirmar: bool):
    """A cliente confirma ou cancela pelo link. Confirmar de novo não faz mal; cancelar libera o horário na agenda."""
    ag = do_token(env, token)
    if ag is None:
        raise OsErro("Este link não existe mais.")
    if confirmar and ag.confirmacao == "confirmado" and ag.estado == "agendado":
        return ag
    _conferir_aberto(env, ag)
    agora = clock.now()
    if confirmar:
        ag.write({"confirmacao": "confirmado", "confirmacao_em": agora})
    else:
        nota = f"Cancelado pela cliente pelo link em {agora:%d/%m/%Y %H:%M}."
        obs = ((ag.observacao or "").strip() + "\n" + nota).strip()
        AG.mudar_estado(env, ag, "cancelado")
        env["svc.agendamento"].browse([ag.id]).write({"confirmacao": "cancelado", "confirmacao_em": agora,
                                                      "observacao": obs})
    return env["svc.agendamento"].browse([ag.id])
