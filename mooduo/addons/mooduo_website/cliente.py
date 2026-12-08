"""Mensagem do site vira cliente (core.parceiro), sem duplicar.

Trazido do trabalho do módulo ``mooduo_site`` (branch claude/stoic-hypatia-97814b), adaptado ao ``mooduo_website``:

* Procura pelo telefone e depois pelo e-mail, entre os clientes que a empresa enxerga (os da própria empresa primeiro).
* Achou: completa só o que estiver vazio (telefone, e-mail). Nunca troca um dado que já existe.
* Não achou: cria o cliente com nome, e-mail e telefone.
* Sem e-mail e sem telefone não cria nada: um nome solto só geraria cadastro duplicado.
"""

from __future__ import annotations

import re


def so_digitos(valor) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _variantes(fone: str) -> list[str]:
    """O mesmo número com e sem o DDI 55."""
    out = [fone]
    if fone.startswith("55") and len(fone) in (12, 13):
        out.append(fone[2:])
    if len(fone) in (10, 11):
        out.append("55" + fone)
    return out


def _achar(env, fone: str, email: str):
    conn = env.conn
    if fone:
        row = conn.execute(
            "SELECT id FROM core_parceiro WHERE deleted_at IS NULL "
            "AND regexp_replace(coalesce(telefone, ''), '\\D', '', 'g') = ANY(%s) "
            "ORDER BY (company_id = %s) DESC NULLS LAST LIMIT 1", (_variantes(fone), env.company_id)).fetchone()
        if row:
            return env["core.parceiro"].browse([row[0]])
    if email:
        row = conn.execute(
            "SELECT id FROM core_parceiro WHERE deleted_at IS NULL AND lower(email) = %s "
            "ORDER BY (company_id = %s) DESC NULLS LAST LIMIT 1", (email, env.company_id)).fetchone()
        if row:
            return env["core.parceiro"].browse([row[0]])
    return None


def cliente_do_envio(env, nome: str, email: str, telefone: str):
    """Acha ou cria o cliente da mensagem. Devolve o ``core.parceiro`` ou ``None`` sem contato para identificar."""
    email = (email or "").strip().lower()[:180]
    if "@" not in email:
        email = ""
    fone = so_digitos(telefone)
    if not (10 <= len(fone) <= 13):
        fone = ""
    if not email and not fone:
        return None
    parceiro = _achar(env, fone, email)
    if parceiro is None:
        return env["core.parceiro"].create({"nome": (nome or "").strip()[:120], "email": email or None,
                                            "telefone": fone or None})
    atual = parceiro._records[0]
    falta = {}
    if fone and not atual.get("telefone"):
        falta["telefone"] = fone
    if email and not atual.get("email"):
        falta["email"] = email
    if falta:
        parceiro.write(falta)
    return parceiro
