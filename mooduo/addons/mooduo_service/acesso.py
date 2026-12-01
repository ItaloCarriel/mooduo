"""Papéis do serviço e acesso do técnico.

* gerente: tudo, inclusive os acessos; o administrador do sistema vale como gerente;
* atendente: abre, orça, recebe e agenda; não mexe nos acessos;
* técnico: vê só as OS dele (funcionário da OS ou técnico dela) e age nelas (situação, horas, fotos, assinatura).

Sem linha em "Acesso aos serviços", o usuário é atendente (como era antes dos papéis).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid

import psycopg

from mooduo.orm import Filter

PAPEIS = ("atendente", "tecnico", "gerente")
MENUS_SO_GERENTE = {"Acesso aos serviços"}
MENUS_DO_TECNICO = {"Ordens de serviço", "Agenda"}
VALIDADE_TOKEN_DIAS = 30


def papel_do_usuario(conn, user_id, company_id, is_admin: bool = False):
    """(papel, tecnico_id). O administrador do sistema é gerente."""
    if is_admin:
        return "gerente", None
    if not company_id:
        return "atendente", None
    sql_papel = "SELECT papel, tecnico_id FROM svc_papel WHERE user_id = %s AND company_id = %s AND ativo"
    try:
        if conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE:
            # Conexão solta (login, menu, token do app): svc_papel tem RLS, então a consulta precisa da empresa
            # na transação. Dentro de um env (transação aberta) o contexto de empresas já está aplicado.
            with conn.transaction():
                conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{%s}" % company_id,))
                linha = conn.execute(sql_papel, (user_id, company_id)).fetchone()
        else:
            linha = conn.execute(sql_papel, (user_id, company_id)).fetchone()
    except Exception:  # noqa: BLE001 — módulo ainda sem a tabela
        return "atendente", None
    return (linha[0], linha[1]) if linha else ("atendente", None)


def menus_do_papel(menus: list, papel: str) -> list:
    if papel == "gerente":
        return menus
    out = []
    for label, href in menus:
        if isinstance(href, (list, tuple)):
            if papel == "tecnico":
                continue                                        # as tabelas (cadastros) são do gerente e do atendente
            sub = [m for m in href if m[0] not in MENUS_SO_GERENTE]
            if sub:
                out.append((label, sub))
        elif papel == "tecnico":
            if label in MENUS_DO_TECNICO:
                out.append((label, href))
        elif label not in MENUS_SO_GERENTE:
            out.append((label, href))
    return out


def ordens_do_tecnico(env, tecnico_id) -> Filter:
    """Domínio das OS em que o técnico trabalha: é o funcionário da OS ou está na lista de técnicos dela."""
    if not tecnico_id:
        return Filter.in_("id", [])
    ids = {t.ordem_id for t in env["svc.ordem_tecnico"].search(Filter.eq("tecnico_id", tecnico_id), limit=2000)}
    cond = Filter.eq("funcionario_id", tecnico_id)
    return Filter.or_(cond, Filter.in_("id", list(ids))) if ids else cond


def tecnico_pode(env, tecnico_id, ordem_id) -> bool:
    ordem = env["svc.ordem"].browse([ordem_id])
    if not ordem:
        return False
    if ordem.funcionario_id == tecnico_id:
        return True
    return env["svc.ordem_tecnico"].search_count(
        Filter.and_(Filter.eq("ordem_id", ordem_id), Filter.eq("tecnico_id", tecnico_id))) > 0


# ------------------------------------------------------------------ tokens da API
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def criar_token(conn, user_id, empresa_id, dispositivo: str = "") -> tuple[str, str]:
    """Token novo (aparece uma vez). Guarda só o hash. Devolve (token, expira_em ISO)."""
    token = "mdu_" + secrets.token_urlsafe(32)
    with conn.transaction():
        linha = conn.execute(
            """INSERT INTO svc_token (id, user_id, empresa_id, token_hash, dispositivo, expira_em)
               VALUES (%s, %s, %s, %s, %s, now() + make_interval(days => %s)) RETURNING expira_em""",
            (uuid.uuid4(), user_id, empresa_id, _hash(token), (dispositivo or "")[:80] or None,
             VALIDADE_TOKEN_DIAS)).fetchone()
    return token, linha[0].isoformat(timespec="seconds")


def resolver_token(conn, token: str):
    """Dados do token válido (e marca o uso), ou None."""
    if not token:
        return None
    with conn.transaction():
        linha = conn.execute(
            """UPDATE svc_token SET ultimo_uso = now()
                WHERE token_hash = %s AND revogado_em IS NULL AND expira_em > now()
            RETURNING id, user_id, empresa_id""", (_hash(token),)).fetchone()
        if not linha:
            return None
        usuario = conn.execute("SELECT is_admin FROM core_user WHERE id = %s AND ativo", (linha[1],)).fetchone()
    if not usuario:
        return None
    papel, tecnico_id = papel_do_usuario(conn, linha[1], linha[2], bool(usuario[0]))
    return {"token_id": linha[0], "user_id": linha[1], "empresa_id": linha[2], "papel": papel, "tecnico_id": tecnico_id}


def revogar_token(conn, token_id) -> None:
    with conn.transaction():
        conn.execute("UPDATE svc_token SET revogado_em = now() WHERE id = %s", (token_id,))


def preparar_papel(model, vals, rec):
    from .servico import OsErro

    env = model.env
    papel = vals.get("papel", rec.papel if rec else "atendente")
    tecnico_id = vals.get("tecnico_id", rec.tecnico_id if rec else None)
    if papel == "tecnico" and not tecnico_id:
        raise OsErro("Para o papel técnico, escolha o funcionário que ele é: as OS aparecem por esse vínculo.")
    if tecnico_id:
        pessoa = env["core.parceiro"].browse([tecnico_id])
        if not pessoa or not pessoa.ativo or not pessoa.eh_funcionario:
            raise OsErro("O técnico precisa estar ativo e com a marca de funcionário.")
    user_id = vals.get("user_id", rec.user_id if rec else None)
    outros = env["svc.papel"].search(Filter.eq("user_id", user_id), limit=5) if user_id else []
    if any(not rec or o.id != rec.id for o in outros):
        raise OsErro("Este usuário já tem acesso cadastrado nesta empresa.")
    return vals


# ------------------------------------------------------------------------------------------------ comissão (salão)
# Salão e barbearia: só o administrador, o gerente (papel do Serviços) ou o grupo Administrador/Gerente do ramo gravam
# o % de comissão. Recepção e Profissional só leem. Nos outros ramos nada muda.
CAMPOS_COMISSAO_PARCEIRO = ("comissao_extra_servico", "comissao_extra_venda", "meta_comissao", "comissionado")
CAMPOS_COMISSAO_ITEM = ("comissao_percentual", "comissao_valor")


def pode_mexer_comissao(env) -> bool:
    """True para quem grava a comissão. Vale só no salão e na barbearia; sem usuário (sistema, seed) pode."""
    if getattr(env, "_comissao_sistema", False) or getattr(env, "user_id", None) is None:
        return True
    cache = getattr(env, "_pode_comissao", None)
    if cache is not None:
        return cache
    from .servico import RAMOS_ATENDIMENTO, ramo

    pode = True
    if ramo(env) in RAMOS_ATENDIMENTO:
        from mooduo.addons.mooduo_core.models import is_admin

        pode = bool(is_admin(env))
        if not pode:
            pode = papel_do_usuario(env.conn, env.user_id, env.company_id, False)[0] == "gerente"
        if not pode:
            try:
                pode = any(env.acesso.tem_grupo(cat, nome)
                           for cat, nome in (("servicos", "Administrador"), ("salao", "Gerente"), ("barbearia", "Gerente")))
            except Exception:  # noqa: BLE001 — sem a conferência de acesso: não libera
                pode = False
    try:
        env._pode_comissao = pode
    except AttributeError:
        pass
    return pode


def pode_receber_pagamento(env) -> bool:
    """Quem recebe o pagamento da comanda. No salão e na barbearia: a recepção e o gerente (o profissional não
    mexe no caixa). Nos outros ramos: todo mundo, menos o técnico. Sem usuário (sistema, seed) pode."""
    if getattr(env, "user_id", None) is None:
        return True
    from mooduo.addons.mooduo_core.models import is_admin

    if is_admin(env):
        return True
    papel = papel_do_usuario(env.conn, env.user_id, env.company_id, False)[0]
    if papel == "tecnico":
        return False
    from .servico import RAMOS_ATENDIMENTO, ramo

    if ramo(env) not in RAMOS_ATENDIMENTO or papel == "gerente":
        return True
    try:
        return any(env.acesso.tem_grupo(cat, nome)
                   for cat, nome in (("servicos", "Administrador"), ("salao", "Gerente"), ("salao", "Recepção"),
                                     ("barbearia", "Gerente"), ("barbearia", "Recepção")))
    except Exception:  # noqa: BLE001 — sem a conferência de acesso: não libera
        return False


class comissao_do_sistema:
    """Gravações da própria regra (copiar a comissão do cadastro para as linhas) não passam pela trava da tela."""

    def __init__(self, env):
        self.env = env

    def __enter__(self):
        self._antes = getattr(self.env, "_comissao_sistema", False)
        self.env._comissao_sistema = True
        return self

    def __exit__(self, *exc):
        self.env._comissao_sistema = self._antes
        return False


def _igual(a, b) -> bool:
    from decimal import Decimal, InvalidOperation

    try:
        return Decimal(str(a or 0)) == Decimal(str(b or 0))
    except (InvalidOperation, ValueError):
        return str(a) == str(b)


def conferir_comissao(env, vals: dict, rec, campos) -> None:
    """Recusa a mudança de comissão de quem só lê. Valor igual ao que já está gravado (a tela reenviou) passa."""
    from .servico import OsErro

    if pode_mexer_comissao(env):
        return
    for campo in campos:
        if campo in vals and not _igual(vals[campo], getattr(rec, campo, 0) if rec else 0):
            raise OsErro("Só o gerente ou o administrador altera a comissão.")
