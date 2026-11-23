"""Avisos do dia do pet shop (Fase 3): vacina a vencer, pacote acabando e aniversário do pet.

Nesta versão os avisos são calculados na hora e mostrados numa tela, com um link de WhatsApp já com o texto pronto.
Não há envio automático: a empresa manda pelo próprio WhatsApp, como já acontece nas mensagens do módulo de Serviços.
O envio automático, com consentimento do tutor, é a próxima etapa.
"""

from __future__ import annotations

import re
import urllib.parse
from datetime import date, timedelta

from mooduo import clock
from mooduo.orm import Filter

from . import pacotes as PK


def _telefone(env, cliente_id) -> str:
    if not cliente_id:
        return ""
    pessoa = env["core.parceiro"].browse([cliente_id])
    tel = re.sub(r"\D", "", (getattr(pessoa, "telefone", "") or "")) if pessoa else ""
    if tel and len(tel) in (10, 11):
        tel = "55" + tel
    return tel


def _nome_cliente(env, cliente_id) -> str:
    if not cliente_id:
        return ""
    pessoa = env["core.parceiro"].browse([cliente_id])
    return (pessoa.nome if pessoa else "") or ""


def _link_whatsapp(tel: str, texto: str) -> str:
    if not tel:
        return ""
    return f"https://wa.me/{tel}?text={urllib.parse.quote(texto)}"


def _aniversario(atributos: dict | None, hoje: date, dias: int) -> date | None:
    """Próximo aniversário do pet, se cai nos próximos ``dias``."""
    nasc = (atributos or {}).get("nascimento")
    if not nasc:
        return None
    try:
        d = date.fromisoformat(str(nasc)[:10])
    except ValueError:
        return None
    try:
        proximo = d.replace(year=hoje.year)
    except ValueError:                         # 29/02 em ano que não tem
        proximo = d.replace(year=hoje.year, day=28)
    if proximo < hoje:
        try:
            proximo = proximo.replace(year=hoje.year + 1)
        except ValueError:
            proximo = proximo.replace(year=hoje.year + 1, day=28)
    return proximo if proximo <= hoje + timedelta(days=dias) else None


def avisos(env, dias: int = 30) -> list[dict]:
    """Lista ordenada por data: o que a recepção deve avisar nos próximos ``dias``."""
    hoje = clock.now().date()
    out = []

    for v in env["petshop.vacina"].search(Filter.and_(Filter.eq("ativo", True), Filter.not_null("proxima_em"),
                                                     Filter.le("proxima_em", hoje + timedelta(days=dias))),
                                          order="proxima_em", limit=500):
        pet = env["svc.ativo"].browse([v.ativo_id])
        cliente = pet.cliente_id if pet else None
        tel = _telefone(env, cliente)
        texto = (f"Olá, {_nome_cliente(env, cliente)}! A vacina {v.nome} do(a) {pet.nome} vence em "
                 f"{v.proxima_em.strftime('%d/%m/%Y')}. Vamos agendar?")
        out.append({"tipo": "vacina", "data": v.proxima_em, "pet": pet.nome if pet else "", "cliente": _nome_cliente(env, cliente),
                    "titulo": f"Vacina {v.nome} vence", "texto": texto, "link": _link_whatsapp(tel, texto),
                    "atrasada": v.proxima_em < hoje})

    for o in env["svc.ordem"].search(Filter.and_(Filter.not_null("retorno_em"), Filter.le("retorno_em", hoje + timedelta(days=dias))),
                                     order="retorno_em", limit=500):
        if not o.ativo_id:
            continue
        pet = env["svc.ativo"].browse([o.ativo_id])
        cliente = pet.cliente_id if pet else None
        tel = _telefone(env, cliente)
        texto = (f"Olá, {_nome_cliente(env, cliente)}! Está na hora do retorno do(a) {pet.nome if pet else 'seu pet'}. "
                 f"Quer marcar um horário?")
        out.append({"tipo": "retorno", "data": o.retorno_em, "pet": pet.nome if pet else "",
                    "cliente": _nome_cliente(env, cliente), "titulo": "Retorno da consulta",
                    "texto": texto, "link": _link_whatsapp(tel, texto), "atrasada": o.retorno_em < hoje})

    for venda in PK.pacotes_a_renovar(env, dias):
        pet = env["svc.ativo"].browse([venda.ativo_id])
        cliente = pet.cliente_id if pet else None
        tel = _telefone(env, cliente)
        if venda.saldo <= 0:
            motivo = "as sessões acabaram"
        elif venda.saldo == 1:
            motivo = "resta 1 sessão"
        else:
            motivo = f"vence em {venda.validade_ate.strftime('%d/%m/%Y')}"
        texto = (f"Olá, {_nome_cliente(env, cliente)}! O pacote do(a) {pet.nome if pet else 'seu pet'} está acabando: "
                 f"{motivo}. Quer renovar?")
        out.append({"tipo": "pacote", "data": venda.validade_ate, "pet": pet.nome if pet else "",
                    "cliente": _nome_cliente(env, cliente), "titulo": f"Pacote acabando: {motivo}",
                    "texto": texto, "link": _link_whatsapp(tel, texto), "atrasada": venda.validade_ate < hoje})

    for pet in env["svc.ativo"].search(Filter.eq("ativo", True), limit=2000):
        prox = _aniversario(pet.atributos, hoje, dias)
        if not prox:
            continue
        cliente = pet.cliente_id
        tel = _telefone(env, cliente)
        texto = f"Olá, {_nome_cliente(env, cliente)}! Hoje é aniversário do(a) {pet.nome}! Um banho de presente?"
        out.append({"tipo": "aniversario", "data": prox, "pet": pet.nome, "cliente": _nome_cliente(env, cliente),
                    "titulo": "Aniversário do pet", "texto": texto, "link": _link_whatsapp(tel, texto), "atrasada": False})

    if "estoque.movimento" in env:                 # medicamento e vacina com lote (módulo de estoque/entrada)
        from ..mooduo_entrada import lotes as LT
        for item in LT.vencendo(env, dias):
            out.append({"tipo": "lote", "data": item["validade"], "pet": "", "cliente": "",
                        "titulo": f"{item['produto']}: lote {item['lote']} vence",
                        "texto": f"{item['produto']}: lote {item['lote']}, saldo {item['saldo']}, "
                                 f"vence em {item['validade'].strftime('%d/%m/%Y')}",
                        "link": "", "atrasada": item["validade"] < hoje})

    out.sort(key=lambda a: (a["data"], a["tipo"]))
    return out
