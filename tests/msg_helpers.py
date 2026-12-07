"""Apoio dos testes do módulo de mensagens: O.S., usuários (atendente, técnico) e ambientes com usuário."""

from __future__ import annotations

import io

from mooduo.orm import Environment, Filter

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def png(extra: bytes = b"") -> bytes:
    return PNG + extra


def os_(env, defeito="Não liga", funcionario_id=None):
    from mooduo.addons.mooduo_service import servico as S

    S.garantir_tipos(env)
    S.garantir_situacoes(env)
    t = env["svc.tipo"].search(Filter.eq("codigo", "oficina"), limit=1)
    t.write({"exige_ativo": False})
    cli = env["core.parceiro"].create({"nome": "Cliente Mensagens", "tipo_pessoa": "fisica", "eh_cliente": True,
                                       "email": "cliente@exemplo.com"})
    vals = {"parceiro_id": cli.id, "defeito": defeito, "tipo_id": t.id, "atende": "nenhum"}
    if funcionario_id:
        vals["funcionario_id"] = funcionario_id
    return env["svc.ordem"].create(vals)


def usuario(env, login, empresa_id, admin=False, parceiro_id=None):
    from mooduo.addons.mooduo_settings import acesso_padrao as AP
    from mooduo.security import hash_password

    env.conn.execute(
        """INSERT INTO core_user (id, login, nome, password_hash, company_id, is_admin, ativo, parceiro_id)
           VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, true, %s)""",
        (login, login.title(), hash_password("seg123456"), empresa_id, admin, parceiro_id))
    uid = env.conn.execute("SELECT id FROM core_user WHERE login = %s", (login,)).fetchone()[0]
    env.conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s, %s)", (uid, empresa_id))
    AP.grupos_padrao_para_novo_usuario(env.conn, uid)
    return uid


def funcionario(env, nome="Técnico Teste"):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_funcionario": True})


def tecnico(env, login="tec.msg"):
    """(user_id, parceiro do técnico) com papel técnico na empresa ativa."""
    func = funcionario(env, f"Técnico {login}")
    uid = usuario(env, login, env.company_id)
    env["svc.papel"].create({"user_id": uid, "papel": "tecnico", "tecnico_id": func.id})
    return uid, func


def como(env, user_id, company_ids=None):
    """Mesmo banco e transação, outra pessoa logada."""
    cids = tuple(company_ids or env.company_ids)
    e = Environment(env.conn, user_id=user_id, company_id=env.company_id if env.company_id in cids else cids[0],
                    company_ids=cids, node_id=env.node_id, node_tag=env.node_tag)
    e.apply_db_context()
    return e


def voltar(env):
    env.apply_db_context()
    return env


__all__ = ["PNG", "png", "os_", "usuario", "funcionario", "tecnico", "como", "voltar", "io"]
