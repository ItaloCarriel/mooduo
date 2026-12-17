"""Parâmetros fiscais com vigência (tabela ``fiscal_parametro``): o código pergunta o valor, nunca o guarda.

Hoje serve ao PDV (CPF-1): ``nfce_identificacao_valor`` (a partir daqui a NFC-e exige CPF/CNPJ do adquirente) e
``nfce_vedada_valor`` (a partir daqui a NFC-e não pode ser usada). Sem a tabela (módulo fiscal não instalado neste nó)
ou sem linha vigente, devolve ``None`` e quem chama não aplica a regra: nada de valor fixo no código.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from mooduo import clock

CHAVE_IDENTIFICACAO = "nfce_identificacao_valor"
CHAVE_VEDADA = "nfce_vedada_valor"


def _tabela_existe(env) -> bool:
    return bool(env.conn.execute("SELECT to_regclass('fiscal_parametro') IS NOT NULL").fetchone()[0])


def valor(env, chave: str, *, company_id=None, em: dt.date | None = None) -> Decimal | None:
    """Valor vigente de ``chave`` em ``em`` (padrão: hoje, no fuso da empresa).

    A linha da própria empresa vence a nacional (empresa vazia); entre linhas vigentes vale a de início mais recente.
    Só conta linha revisada pelo Fiscal (``revisado_por_fiscal`` preenchido): valor sem revisão não é aplicado.
    Sem linha vigente: ``None``."""
    if not _tabela_existe(env):
        return None
    dia = em or clock.hoje(env)
    linhas = env.conn.execute(
        "SELECT company_id, valor, vigencia_ini FROM fiscal_parametro WHERE chave = %s AND vigencia_ini <= %s "
        "AND (vigencia_fim IS NULL OR vigencia_fim >= %s) AND revisado_por_fiscal IS NOT NULL", (chave, dia, dia)).fetchall()
    empresa = str(company_id) if company_id else None
    candidatas = [(1 if str(c) == empresa else 0, ini, v) for c, v, ini in linhas
                  if c is None or (empresa is not None and str(c) == empresa)]
    if not candidatas:
        return None
    return Decimal(str(max(candidatas, key=lambda x: (x[0], x[1]))[2]))


def limites_nfce(env, company_id=None, em: dt.date | None = None) -> dict[str, Decimal | None]:
    """{"identificacao": valor, "vedada": valor} da NFC-e vigentes (cada um ``None`` se não houver)."""
    return {"identificacao": valor(env, CHAVE_IDENTIFICACAO, company_id=company_id, em=em),
            "vedada": valor(env, CHAVE_VEDADA, company_id=company_id, em=em)}
