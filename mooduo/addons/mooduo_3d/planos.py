"""Planos do Personalizador 3D (decisão D21 do Italo, 14/12/2026).

* ``m3d_parametro.plano_exigido`` guarda um código técnico estável (ex.: ``"pro"``); vazio = campo livre.
* O nome do plano e o texto do selo vêm de configuração: a linha global ``personalizador_3d.planos`` de
  ``settings_value`` (JSON ``{"pro": {"nome": "Pro", "selo": "Pro"}}``); sem ela vale o padrão abaixo. O selo mostra "Pro".
* Campo bloqueado aparece desativado e a peça sai com o valor padrão (o servidor repõe o padrão ao salvar e exportar).
* No MVP tudo fica liberado (D10): ``planos_da_empresa`` devolve None (= todos os planos).
"""

from __future__ import annotations

import re

CHAVE_CONFIG = "personalizador_3d.planos"
PADRAO: dict[str, dict[str, str]] = {"pro": {"nome": "Pro", "selo": "Pro"}}
CODIGO = re.compile(r"^[a-z][a-z0-9_]{0,29}$")       # o mesmo CHECK de m3d_parametro.plano_exigido


def planos(conn) -> dict[str, dict[str, str]]:
    """Planos conhecidos: o padrão com o que estiver configurado por cima (códigos inválidos são ignorados)."""
    out = {k: dict(v) for k, v in PADRAO.items()}
    try:
        row = conn.execute("SELECT value FROM settings_value WHERE key = %s AND company_id IS NULL AND deleted_at IS NULL "
                           "AND value IS NOT NULL LIMIT 1", (CHAVE_CONFIG,)).fetchone()
    except Exception:  # noqa: BLE001 — banco sem a tabela de configurações
        row = None
    if row and isinstance(row[0], dict):
        for codigo, info in row[0].items():
            if CODIGO.match(str(codigo)) and isinstance(info, dict):
                atual = out.setdefault(codigo, {"nome": codigo.title(), "selo": codigo.title()})
                atual.update({k: str(v) for k, v in info.items() if k in ("nome", "selo") and str(v).strip()})
    return out


def selo(conn, codigo: str | None) -> str | None:
    """Texto do selo do plano (ex.: "Pro"), ou None para campo livre."""
    if not codigo:
        return None
    info = planos(conn).get(codigo)
    return info["selo"] if info else codigo.title()


def planos_da_empresa(env) -> set[str] | None:
    """Planos que a empresa tem. None = todos liberados (MVP, decisão D10)."""
    return None


def campo_liberado(env, plano_exigido: str | None) -> bool:
    if not plano_exigido:
        return True
    tem = planos_da_empresa(env)
    return tem is None or plano_exigido in tem


def valor_efetivo(env, parametro: dict, valor):
    """Valor que a peça usa: o informado, ou o padrão da receita quando o plano bloqueia o campo."""
    return valor if campo_liberado(env, parametro.get("plano_exigido")) else parametro.get("padrao")
