"""Fundação de laboratório para avaliar uma empresa na homologação compartilhada.

Não provisiona empresa, usuário, SMTP ou licença. Não habilitar em produção.
O grant deve ser confirmado em cada contexto e só dá direito a UMA empresa.
A RLS de dados empresariais e o canal de escrita ainda serão revisados.
"""
from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from .orm.env import AccessError

DURACAO = timedelta(hours=72)
FLAG = "MOODUO_CLOUD_SHARED_TRIAL_LAB"


def modo_lab(conn=None):
    if os.getenv(FLAG) != "1":
        return False
    if conn is not None:
        row = conn.execute("SELECT current_database()").fetchone()
        if not row or not re.fullmatch(r"mooduo_test[a-zA-Z0-9_]*", row[0] or ""):
            raise AccessError("Avaliação compartilhada disponível somente no laboratório isolado.")
    return True


@dataclass(frozen=True)
class Grant:
    usuario: uuid.UUID
    empresa: uuid.UUID
    modulos: frozenset[str]
    inicio: datetime
    expira: datetime


def _uid(valor):
    try:
        return uuid.UUID(str(valor))
    except (ValueError, TypeError, AttributeError):
        raise AccessError("Sessão de avaliação inválida.") from None


def resolver(*, usuario, marcado, grant, ativo, administrador, desenvolvedor,
             debug, empresa_padrao, empresas, agora):
    """Recebe metadados persistidos pelo servidor; nunca do cliente."""
    if not marcado and grant is None:
        return None
    from .web.trial_policy import MODULOS_TRIAL

    if (not marcado or not grant or not ativo or administrador or desenvolvedor or debug
            or grant[0] != "ativo" or not isinstance(agora, datetime) or agora.tzinfo is None):
        raise AccessError("A avaliação não está disponível.")
    _, empresa, mods, inicio, expira = grant
    if (empresa_padrao != empresa or tuple(empresas) != (empresa,)
            or not isinstance(mods, (list, tuple)) or not mods
            or not all(type(m) is str for m in mods) or len(set(mods)) != len(mods)
            or not set(mods) <= MODULOS_TRIAL
            or not isinstance(inicio, datetime) or inicio.tzinfo is None
            or not isinstance(expira, datetime) or expira.tzinfo is None
            or expira - inicio != DURACAO or not inicio <= agora < expira):
        raise AccessError("A avaliação não está disponível.")
    return Grant(usuario, empresa, frozenset(mods), inicio, expira)


def ler(conn, usuario):
    if not modo_lab(conn) or usuario is None:
        return None
    usuario = _uid(usuario)
    # Identidade distinta de empresa; incluir vínculos inativos, porque um
    # cadastro trial com vínculo alheio nunca deve cair no perfil normal.
    # O middleware lê antes de abrir o contexto de empresa. A política da
    # tabela permite somente seu próprio ator. Nunca deixar esta identidade
    # temporária no pool nem confiar em um GUC vindo de parâmetro HTTP.
    with conn.transaction():
        anterior = conn.execute("SELECT current_setting('mooduo.user_id', true)").fetchone()[0]
        conn.execute("SELECT set_config('mooduo.user_id', %s, true)", (str(usuario),))
        row = conn.execute("""SELECT u.trial_controlado,u.ativo,u.is_admin,u.is_developer,u.developer_mode,
                u.company_id,g.estado,g.company_id,g.modulos,g.inicio,g.expira,
                COALESCE(c.ativo,false),statement_timestamp()
            FROM core_user u LEFT JOIN core_trial_grant g ON g.user_id=u.id
            LEFT JOIN core_company c ON c.id=g.company_id WHERE u.id=%s""", (usuario,)).fetchone()
        if not row:
            raise AccessError("A avaliação não está disponível.")
        if not row[0] and row[6] is None:
            conn.execute("SELECT set_config('mooduo.user_id', %s, true)", (anterior or "",))
            return None  # não modificar usuário normal
        empresas = [r[0] for r in conn.execute(
            "SELECT company_id FROM core_user_company WHERE user_id=%s ORDER BY company_id", (usuario,)).fetchall()]
        conn.execute("SELECT set_config('mooduo.user_id', %s, true)", (anterior or "",))
    return resolver(usuario=usuario, marcado=row[0], ativo=row[1] and row[11],
                    administrador=row[2], desenvolvedor=row[3], debug=row[4],
                    empresa_padrao=row[5], empresas=empresas, agora=row[12],
                    grant=None if row[6] is None else row[6:11])


def validar_sessao(grant, sessao):
    if grant is None:
        return
    if (_uid(sessao.get("uid")) != grant.usuario
            or _uid(sessao.get("company_id")) != grant.empresa
            or sessao.get("modo") or sessao.get("show_all") or sessao.get("visiveis")
            or sessao.get("debug")):
        raise AccessError("A avaliação não permite acessar outra empresa.")


def contexto(conn, usuario, empresa, empresas):
    """Reconsulta a autorização na transação do ORM, antes dos GUCs de RLS."""
    grant = ler(conn, usuario)
    if grant is not None and (empresa != grant.empresa or tuple(empresas) != (grant.empresa,)):
        raise AccessError("A avaliação não permite acessar outra empresa.")
    return grant
