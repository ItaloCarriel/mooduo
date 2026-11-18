"""Sequências de numeração (igual ao ir.sequence do Odoo).

Cada documento tem um *código* (``venda.pedido``, ``fin.movimento.venda``…). A sequência desse código, por
empresa, diz como o campo número nasce: prefixo, sufixo, quantidade de dígitos, próximo número, incremento e
quando recomeça (nunca, todo ano ou todo mês). Os módulos registram o seu padrão com ``registrar_padrao``; a
sequência é criada na primeira vez que o documento pede um número (ou ao abrir Configurações › Sequências) e o
administrador ajusta depois.

Variáveis aceitas no prefixo e no sufixo: ``{ano}`` (2026), ``{ano2}`` (26), ``{mes}`` (01–12), ``{dia}``.
"""

from __future__ import annotations

import datetime as dt
from typing import Callable

from mooduo import clock
from mooduo.orm import Filter

REINICIAR = [("nunca", "Nunca"), ("ano", "Todo ano"), ("mes", "Todo mês")]

PADROES: dict[str, dict] = {}


def registrar_padrao(codigo: str, nome: str, prefixo: str = "", *, digitos: int = 5, reiniciar: str = "ano",
                     sufixo: str = "") -> None:
    """O módulo diz como o número dele nasce enquanto o administrador não mudar."""
    PADROES[codigo] = {"nome": nome, "prefixo": prefixo, "sufixo": sufixo, "digitos": digitos, "reiniciar": reiniciar}


def _vars(texto: str, dia: dt.date) -> str:
    return (texto or "").replace("{ano}", f"{dia.year:04d}").replace("{ano2}", f"{dia.year % 100:02d}") \
        .replace("{mes}", f"{dia.month:02d}").replace("{dia}", f"{dia.day:02d}")


def periodo(reiniciar: str, dia: dt.date) -> str:
    return {"ano": f"{dia.year:04d}", "mes": f"{dia.year:04d}{dia.month:02d}"}.get(reiniciar or "nunca", "")


def formatar(prefixo, sufixo, digitos, numero: int, dia: dt.date) -> str:
    return f"{_vars(prefixo, dia)}{int(numero):0{max(int(digitos or 1), 1)}d}{_vars(sufixo, dia)}"


def previa(rec, dia: dt.date | None = None) -> str:
    return formatar(rec.prefixo, rec.sufixo, rec.digitos, rec.proximo or 1, dia or clock.now().date())


def obter(env, codigo: str, dia: dt.date | None = None, inicio: Callable[[], int] | None = None):
    """A sequência da empresa para o código; cria pelo padrão do módulo se ainda não existe."""
    S = env["settings.sequencia"]
    achou = S.search(Filter.and_(Filter.eq("codigo", codigo), Filter.eq("company_id", env.company_id)), limit=1)
    if achou:
        return achou
    p = PADROES.get(codigo, {"nome": codigo, "prefixo": "", "sufixo": "", "digitos": 5, "reiniciar": "ano"})
    dia = dia or clock.now().date()
    return S.create({"codigo": codigo, "nome": p["nome"], "prefixo": p["prefixo"], "sufixo": p["sufixo"],
                     "digitos": p["digitos"], "reiniciar": p["reiniciar"], "incremento": 1,
                     "proximo": max(int(inicio() if inicio else 1), 1), "periodo_atual": periodo(p["reiniciar"], dia)})


def garantir_padroes(env) -> None:
    """Cria, para a empresa ativa, as sequências que os módulos instalados registraram."""
    if env.company_id is None:
        return
    for codigo in PADROES:
        obter(env, codigo)


def proximo(env, codigo: str, dia: dt.date | None = None, inicio: Callable[[], int] | None = None) -> str:
    """Próximo número do documento. Atômico: a linha da sequência fica travada até o fim da transação."""
    dia = dia or clock.now().date()
    seq = obter(env, codigo, dia, inicio)
    row = env.conn.execute(
        "SELECT proximo, incremento, periodo_atual FROM settings_sequencia WHERE id = %s FOR UPDATE", (seq.id,)).fetchone()
    prox, inc, per = int(row[0]), int(row[1] or 1), row[2]
    chave = periodo(seq.reiniciar, dia)
    if seq.reiniciar != "nunca" and per and per != chave:
        prox = 1                                   # virou o ano (ou o mês): recomeça
    env.conn.execute("UPDATE settings_sequencia SET proximo = %s, periodo_atual = %s WHERE id = %s",
                     (prox + max(inc, 1), chave, seq.id))
    return formatar(seq.prefixo, seq.sufixo, seq.digitos, prox, dia)
