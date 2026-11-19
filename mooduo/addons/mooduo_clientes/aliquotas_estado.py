"""Alíquotas de ICMS de cada estado (interna e interestadual), as mesmas do cadastro de estados do Odoo.

Roda na subida e só preenche o estado que ainda está sem alíquota: quem ajustou na mão não perde o valor.
A interna é a do estado de destino; a interestadual é a que vale para a mercadoria que sai dele (7% do Sul/Sudeste
para o resto, menos ES, e 12% nos demais)."""

from __future__ import annotations

import logging

from mooduo.orm.domain import Filter

log = logging.getLogger("mooduo.clientes.aliquotas")

# UF: (interna, interestadual)
ALIQUOTAS = {
    "AC": (19, 12), "AL": (19, 12), "AM": (20, 12), "AP": (18, 12), "BA": (20.5, 12), "CE": (20, 12), "DF": (20, 12),
    "ES": (17, 12), "GO": (19, 12), "MA": (22, 12), "MG": (18, 7), "MS": (17, 12), "MT": (17, 12), "PA": (19, 12),
    "PB": (20, 12), "PE": (20.5, 12), "PI": (21, 12), "PR": (19.5, 7), "RJ": (20, 7), "RN": (18, 12), "RO": (19.5, 12),
    "RR": (20, 12), "RS": (17, 7), "SC": (17, 7), "SE": (19, 12), "SP": (18, 7), "TO": (20, 12),
}


def aplicar(env) -> int:
    """Grava a alíquota nos estados que estão sem ela. Devolve quantos estados mudaram."""
    from decimal import Decimal

    n = 0
    for e in env["clientes.estado"].search(Filter.TRUE, limit=500):
        padrao = ALIQUOTAS.get((e.codigo or "").upper())
        if not padrao:
            continue
        vals = {}
        if e.aliquota_interna is None:
            vals["aliquota_interna"] = Decimal(str(padrao[0]))
        if e.aliquota_interestadual is None:
            vals["aliquota_interestadual"] = Decimal(str(padrao[1]))
        if vals:
            e.write(vals)
            n += 1
    return n


def garantir(conn) -> None:
    from mooduo.db import env_transaction
    from mooduo.orm.registry import registry

    if "clientes.estado" not in registry:
        return
    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    with env_transaction(conn, user_id=None, company_id=ids[0] if ids else None, company_ids=ids) as env:
        n = aplicar(env)
    if n:
        log.info("%s estados receberam as alíquotas de ICMS", n)
