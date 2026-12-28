"""Ensaio descartável de release com quatro papéis reais e rollback Studio.

Não é bootstrap produtivo nem executor de pedidos DDL da web.
"""
from contextlib import ExitStack
import secrets
from types import SimpleNamespace
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest

from mooduo.addons.mooduo_studio import models as studio
from mooduo.config import settings
from mooduo.db_papeis import PapeisErro, verificar_executor_brinde
from mooduo.modules.installer import install_all
from tests._banco_teste import e_banco_de_teste, papeis_protegidos


def test_release_quatro_papeis_instalacao_e_rollback():
    banco = "mooduo_test_release_" + uuid4().hex[:16]
    dono, migrador, runtime, fiscal = (banco + "_" + p for p in ("dono", "migrador", "erp", "fiscal"))
    assert e_banco_de_teste(banco) and not {dono, migrador, runtime, fiscal} & papeis_protegidos()
    senhas = {r: secrets.token_urlsafe(24) for r in (migrador, runtime, fiscal)}
    criados = []
    criado = False
    with psycopg.connect(settings.admin_database_url, autocommit=True) as admin:
        try:
            admin.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS "
                                  "NOCREATEDB NOCREATEROLE").format(sql.Identifier(dono)))
            criados.append(dono)
            for r, senha in senhas.items():
                admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOINHERIT NOSUPERUSER "
                                      "NOBYPASSRLS NOCREATEDB NOCREATEROLE").format(
                    sql.Identifier(r), sql.Literal(senha)))
                criados.append(r)
            admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(dono), sql.Identifier(migrador)))
            admin.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0").format(
                sql.Identifier(banco), sql.Identifier(dono)))
            criado = True
            admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(banco)))
            for r in senhas:
                admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(banco), sql.Identifier(r)))

            def conectar(r):
                return psycopg.connect(make_conninfo(settings.admin_database_url, dbname=banco,
                                                     user=r, password=senhas[r]), autocommit=True)

            with ExitStack() as pilha:
                m, e, f = (pilha.enter_context(conectar(r)) for r in (migrador, runtime, fiscal))
                assert m.execute("SELECT session_user,current_user").fetchone() == (migrador, migrador)
                m.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(dono)))
                assert m.execute("SELECT session_user,current_user").fetchone() == (migrador, dono)
                m.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
                ordem = install_all(m, settings.addons_path)
                assert {"mooduo_fiscal_br", "mooduo_studio", "mooduo_catalogo"} <= set(ordem)
                assert install_all(m, settings.addons_path) == ordem
                assert m.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname=%s", (dono,)).fetchone() == (False,)
                for r in (runtime, fiscal):
                    m.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(r)))
                    m.execute(sql.SQL("GRANT SELECT ON fiscal_brinde_numero,fiscal_emitido TO {}").format(
                        sql.Identifier(r)))
                m.execute(sql.SQL("GRANT INSERT ON fiscal_brinde_numero TO {}").format(sql.Identifier(fiscal)))
                m.execute(sql.SQL("GRANT SELECT,INSERT ON pgto_forma TO {}").format(sql.Identifier(runtime)))
                m.execute(sql.SQL("GRANT SELECT ON studio_migration TO {}").format(sql.Identifier(runtime)))
                assert m.execute("SELECT pg_get_userbyid(relowner) FROM pg_class "
                                 "WHERE oid='fiscal_brinde_numero'::regclass").fetchone() == (dono,)
                verificar_executor_brinde(e, proprietario=dono, executor=runtime)
                # Mesmo NOINHERIT, associação indireta via migrador permite SET ROLE;
                # o preflight não pode aceitá-la. Revoga antes de qualquer DML.
                admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(migrador), sql.Identifier(runtime)))
                try:
                    assert e.execute("SELECT pg_has_role(current_user,%s,'MEMBER')", (dono,)).fetchone() == (True,)
                    with pytest.raises(PapeisErro, match="incompatíveis"):
                        verificar_executor_brinde(e, proprietario=dono, executor=runtime)
                finally:
                    admin.execute(sql.SQL("REVOKE {} FROM {}").format(sql.Identifier(migrador),
                                                                    sql.Identifier(runtime)))
                verificar_executor_brinde(e, proprietario=dono, executor=runtime)
                assert f.execute("SELECT has_table_privilege(current_user,'fiscal_brinde_numero','INSERT'),"
                                 "has_table_privilege(current_user,'fiscal_emitido','INSERT')").fetchone() == (
                    True, False)
                for c in (e, f):
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        c.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(dono)))
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        c.execute("ALTER TABLE fiscal_emitido DISABLE TRIGGER fiscal_emitido_guard_brinde_numero")

                # Caminho real do Studio (DDL com histórico) no migrador sob papel dono.
                obj = {"model": "x_lab_release", "module": "mooduo_x_lab_release", "scope": "empresa"}
                with m.transaction(force_rollback=True):
                    studio._create_table(SimpleNamespace(conn=m), obj)
                    assert m.execute("SELECT to_regclass('x_lab_release')::text").fetchone() == ("x_lab_release",)
                    assert m.execute("SELECT count(*) FROM studio_migration WHERE module=%s",
                                     (obj["module"],)).fetchone() == (1,)
                assert m.execute("SELECT to_regclass('x_lab_release')").fetchone() == (None,)
                assert e.execute("SELECT count(*) FROM studio_migration WHERE module=%s",
                                 (obj["module"],)).fetchone() == (0,)
                with m.transaction():
                    studio._create_table(SimpleNamespace(conn=m), obj)
                    m.execute(sql.SQL("GRANT SELECT ON x_lab_release TO {}").format(sql.Identifier(runtime)))
                assert e.execute("SELECT count(*) FROM x_lab_release").fetchone() == (0,)
                assert m.execute("SELECT pg_get_userbyid(relowner),relforcerowsecurity FROM pg_class "
                                 "WHERE oid='x_lab_release'::regclass").fetchone() == (dono, True)
                with pytest.raises(psycopg.errors.InsufficientPrivilege), e.transaction():
                    studio._create_table(SimpleNamespace(conn=e),
                                         {**obj, "model": "x_lab_release_negado"})
                assert m.execute("SELECT to_regclass('x_lab_release_negado')").fetchone() == (None,)
                m.execute("RESET ROLE")
                assert m.execute("SELECT session_user,current_user").fetchone() == (migrador, migrador)
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    m.execute("ALTER TABLE fiscal_emitido DISABLE TRIGGER fiscal_emitido_guard_brinde_numero")
                verificar_executor_brinde(e, proprietario=dono, executor=runtime)
        finally:
            if criado:
                admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(banco)))
            for r in reversed(criados):
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(r)))
