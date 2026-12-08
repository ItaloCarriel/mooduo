"""Sequências de numeração (igual ao ir.sequence do Odoo).

Cada documento tem um *código* (``venda.pedido``, ``fin.movimento.venda``…). A sequência desse código, por
empresa, diz como o campo número nasce: prefixo, sufixo, quantidade de dígitos, próximo número, incremento e
quando recomeça (nunca, todo ano ou todo mês). Os módulos registram o seu padrão com ``registrar_padrao``; a
sequência é criada na primeira vez que o documento pede um número (ou ao abrir Configurações › Sequências) e o
administrador ajusta depois.

Variáveis aceitas no prefixo e no sufixo: ``{ano}`` (2026), ``{ano2}`` (26), ``{mes}`` (01–12), ``{dia}`` e
``{no}`` (o código de numeração deste computador, ex.: K7QM). Os lançamentos (``fin.movimento.*``) levam ``{no}``:
cada nó numera offline na própria série e o número não se repete entre nós (plano contábil, Etapa 11a).
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from typing import Callable

from psycopg import sql

from mooduo import clock
from mooduo.orm import Filter

REINICIAR = [("nunca", "Nunca"), ("ano", "Todo ano"), ("mes", "Todo mês")]

PADROES: dict[str, dict] = {}


def registrar_padrao(codigo: str, nome: str, prefixo: str = "", *, digitos: int = 5, reiniciar: str = "ano",
                     sufixo: str = "", modelo: str | None = None, campo: str = "nome") -> None:
    """O módulo diz como o número dele nasce enquanto o administrador não mudar.

    ``modelo``/``campo`` dizem onde o número é gravado: assim a sequência nunca entrega um número que já existe
    (por exemplo, quando ela é criada depois de já haver documentos numerados)."""
    PADROES[codigo] = {"nome": nome, "prefixo": prefixo, "sufixo": sufixo, "digitos": digitos, "reiniciar": reiniciar,
                       "modelo": modelo, "campo": campo}


class SemCodigoDoNo(ValueError):
    pass


def exige_no(codigo: str) -> bool:
    """Sequências que precisam de {no}: as dos lançamentos (o número viaja entre nós)."""
    return (codigo or "").startswith("fin.movimento.")


def codigo_no(env) -> str | None:
    from mooduo.db import codigo_numeracao

    return codigo_numeracao(env.conn)


def _vars(texto: str, dia: dt.date, no: str | None = None) -> str:
    texto = (texto or "").replace("{ano}", f"{dia.year:04d}").replace("{ano2}", f"{dia.year % 100:02d}") \
        .replace("{mes}", f"{dia.month:02d}").replace("{dia}", f"{dia.day:02d}")
    if "{no}" in texto:
        if not no:
            raise SemCodigoDoNo("Este computador não tem código de numeração: o número do lançamento precisa dele. "
                                "Peça ao administrador: python -m mooduo no codigo --definir XXXX.")
        texto = texto.replace("{no}", no)
    return texto


def periodo(reiniciar: str, dia: dt.date) -> str:
    return {"ano": f"{dia.year:04d}", "mes": f"{dia.year:04d}{dia.month:02d}"}.get(reiniciar or "nunca", "")


def formatar(prefixo, sufixo, digitos, numero: int, dia: dt.date, no: str | None = None) -> str:
    return f"{_vars(prefixo, dia, no)}{int(numero):0{max(int(digitos or 1), 1)}d}{_vars(sufixo, dia, no)}"


def previa(rec, dia: dt.date | None = None) -> str:
    return formatar(rec.prefixo, rec.sufixo, rec.digitos, rec.proximo or 1, dia or clock.hoje(rec.env),
                    codigo_no(rec.env) or "????")


def obter(env, codigo: str, dia: dt.date | None = None, inicio: Callable[[], int] | None = None):
    """A sequência da empresa para o código; cria pelo padrão do módulo se ainda não existe."""
    S = env["settings.sequencia"]
    achou = S.search(Filter.and_(Filter.eq("codigo", codigo), Filter.eq("company_id", env.company_id)), limit=1)
    if achou:
        return achou
    # Duas transações na primeira vez (empresa nova): a segunda espera a primeira e reaproveita a sequência criada.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"sequencia:{env.company_id}:{codigo}",))
    achou = S.search(Filter.and_(Filter.eq("codigo", codigo), Filter.eq("company_id", env.company_id)), limit=1)
    if achou:
        return achou
    p = PADROES.get(codigo, {"nome": codigo, "prefixo": "", "sufixo": "", "digitos": 5, "reiniciar": "ano"})
    dia = dia or clock.hoje(env)
    return S.create({"codigo": codigo, "nome": p["nome"], "prefixo": p["prefixo"], "sufixo": p["sufixo"],
                     "digitos": p["digitos"], "reiniciar": p["reiniciar"], "incremento": 1,
                     "proximo": max(int(inicio() if inicio else 1), 1), "periodo_atual": periodo(p["reiniciar"], dia)})


def garantir_padroes(env) -> None:
    """Cria, para a empresa ativa, as sequências que os módulos instalados registraram."""
    if env.company_id is None:
        return
    for codigo in PADROES:
        obter(env, codigo)


def _livre(env, codigo: str, seq, prox: int, inc: int, dia: dt.date, no: str | None = None) -> int:
    """Primeiro número a partir de ``prox`` que ainda não está gravado no documento.

    Consulta a tabela direto (não pelo ORM): o índice único do número enxerga também os documentos arquivados
    (``deleted_at``) e os que o usuário não vê pelas regras de acesso; pelo ORM eles sumiam e o número se repetia."""
    pad = PADROES.get(codigo) or {}
    modelo, campo = pad.get("modelo"), pad.get("campo", "nome")
    if not modelo or modelo not in env:
        return prox
    M = env[modelo]
    tabela, coluna = sql.Identifier(M._table), sql.Identifier(campo)
    por_empresa = "company_id" in M._fields
    filtro = sql.SQL("company_id = %s AND ") if por_empresa else sql.SQL("")
    base = (env.company_id,) if por_empresa else ()

    def usado(n: int) -> bool:
        q = sql.SQL("SELECT 1 FROM {} WHERE ").format(tabela) + filtro + sql.SQL("{} = %s LIMIT 1").format(coluna)
        return env.conn.execute(q, base + (formatar(seq.prefixo, seq.sufixo, seq.digitos, n, dia, no),)).fetchone() is not None

    if not usado(prox):
        return prox
    # já existe: salta para depois do maior número gravado com esse prefixo (arquivados incluídos)
    pref, suf = _vars(seq.prefixo, dia, no), _vars(seq.sufixo, dia, no)
    rx = re.compile("^" + re.escape(pref) + r"(\d+)" + re.escape(suf) + "$")
    like = pref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    q = sql.SQL("SELECT {} FROM {} WHERE ").format(coluna, tabela) + filtro + sql.SQL("{} LIKE %s").format(coluna)
    maior = prox
    for (valor,) in env.conn.execute(q, base + (like,)).fetchall():
        m = rx.match(valor or "")
        if m:
            maior = max(maior, int(m.group(1)))
    prox = maior + max(inc, 1)
    while usado(prox):
        prox += max(inc, 1)
    return prox


def na_empresa(env, company_id):
    """Ambiente na empresa do documento. O número segue a empresa do documento, não a ativa: o pedido da filial
    usa a sequência da filial mesmo com a matriz ativa (ela precisa estar entre as empresas permitidas)."""
    if not company_id:
        return env
    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    return env if cid == env.company_id else env.with_company(cid)


def proximo(env, codigo: str, dia: dt.date | None = None, inicio: Callable[[], int] | None = None, *,
            company_id=None) -> str:
    """Próximo número do documento. Atômico: a linha da sequência fica travada até o fim da transação.

    ``company_id``: empresa do documento (padrão: a ativa)."""
    env = na_empresa(env, company_id)
    dia = dia or clock.hoje(env)
    seq = obter(env, codigo, dia, inicio)
    row = env.conn.execute(
        "SELECT proximo, incremento, periodo_atual FROM settings_sequencia WHERE id = %s FOR UPDATE", (seq.id,)).fetchone()
    prox, inc, per = int(row[0]), int(row[1] or 1), row[2]
    no = codigo_no(env)
    if exige_no(codigo) and "{no}" not in (seq.prefixo or "") + (seq.sufixo or ""):
        raise ValueError(f"A sequência {codigo} precisa de {{no}} no prefixo ou no sufixo (Configurações › Sequências).")
    chave = periodo(seq.reiniciar, dia)
    if seq.reiniciar != "nunca" and per and per != chave:
        prox = 1                                   # virou o ano (ou o mês): recomeça
    prox = _livre(env, codigo, seq, prox, inc, dia, no)
    env.conn.execute("UPDATE settings_sequencia SET proximo = %s, periodo_atual = %s WHERE id = %s",
                     (prox + max(inc, 1), chave, seq.id))
    return formatar(seq.prefixo, seq.sufixo, seq.digitos, prox, dia, no)
