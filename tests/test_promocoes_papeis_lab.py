"""Laboratório PostgreSQL descartável de propriedade e privilégios do brinde.

Não modifica bootstrap, instalação ou permissões do ERP. Usa a migração Fiscal
0012 real com dependências mínimas sintéticas; não implementa a adoção.
"""
from pathlib import Path
import secrets
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest

from mooduo import db
from mooduo.config import settings
from tests._banco_teste import e_banco_de_teste, papeis_protegidos


@pytest.fixture()
def lab_papeis():
    sufixo = uuid4().hex[:16]
    nome = "mooduo_test_brinde_" + sufixo
    dono, erp, escritor = (nome + "_" + r for r in ("dono", "erp", "escritor"))
    assert e_banco_de_teste(nome) and not {dono, erp, escritor} & papeis_protegidos()
    senhas = {r: secrets.token_urlsafe(24) for r in (dono, erp, escritor)}
    criados = []
    banco_criado = False
    with psycopg.connect(settings.admin_database_url, autocommit=True) as admin:
        try:
            for r in senhas:
                # CREATE (nunca ALTER) e nomes aleatórios; a limpeza só remove os que criou.
                admin.execute(sql.SQL(
                    "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS "
                    "NOCREATEDB NOCREATEROLE NOINHERIT"
                ).format(sql.Identifier(r), sql.Literal(senhas[r])))
                criados.append(r)
            admin.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0").format(
                sql.Identifier(nome), sql.Identifier(dono)))
            banco_criado = True
            admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(nome)))
            for r in (erp, escritor):
                admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(nome), sql.Identifier(r)))

            def conectar(r):
                c = psycopg.connect(make_conninfo(settings.admin_database_url, dbname=nome,
                                                 user=r, password=senhas[r]), autocommit=True)
                assert c.execute("SELECT session_user,current_user").fetchone() == (r, r)
                return c

            with conectar(dono) as c:
                c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
                c.execute("""
                    CREATE TABLE core_company(id uuid PRIMARY KEY);
                    CREATE TABLE core_user(id uuid PRIMARY KEY, ativo bool, is_admin bool);
                    CREATE TABLE core_user_company(user_id uuid, company_id uuid);
                    CREATE TABLE fiscal_emitido(company_id uuid, documento text, serie int,
                        numero bigint, origem_modelo text);
                    CREATE TABLE catalogo_promocao_uso(id uuid, company_id uuid, estado text);
                    CREATE TABLE estoque_promocao_brinde(company_id uuid, uso_id uuid);
                    CREATE FUNCTION mooduo_allowed_companies() RETURNS uuid[] LANGUAGE sql STABLE
                    AS $$ SELECT COALESCE(
                        NULLIF(current_setting('mooduo.allowed_company_ids',true),'')::uuid[],
                        ARRAY[]::uuid[]) $$;
                """)
                migracao = (Path(__file__).resolve().parents[1] / "mooduo/addons/mooduo_fiscal_br"
                            / "migrations/0012_reserva_numeracao_brinde.sql")
                c.execute(migracao.read_text("utf-8"))
                for r in (erp, escritor):
                    c.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(r)))
                    c.execute(sql.SQL("GRANT SELECT ON fiscal_brinde_numero, fiscal_emitido TO {}").format(
                        sql.Identifier(r)))
                c.execute(sql.SQL("GRANT INSERT ON fiscal_emitido TO {}").format(sql.Identifier(erp)))
                c.execute(sql.SQL("GRANT INSERT ON fiscal_brinde_numero TO {}").format(sql.Identifier(escritor)))
                c.execute(sql.SQL(
                    "GRANT SELECT ON core_user,core_user_company,catalogo_promocao_uso,"
                    "estoque_promocao_brinde TO {}"
                ).format(sql.Identifier(escritor)))
                empresa, outra, autor, uso = (uuid4() for _ in range(4))
                c.execute("INSERT INTO core_company VALUES (%s),(%s)", (empresa, outra))
                c.execute("INSERT INTO core_user VALUES (%s,true,true)", (autor,))
                c.execute("INSERT INTO core_user_company VALUES (%s,%s)", (autor, empresa))
                c.execute("INSERT INTO catalogo_promocao_uso VALUES (%s,%s,'reservado')", (uso, empresa))
                c.execute("INSERT INTO estoque_promocao_brinde VALUES (%s,%s)", (empresa, uso))
            yield conectar, nome, dono, erp, escritor, empresa, outra, autor, uso
        finally:
            if banco_criado:
                admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(nome)))
            for r in reversed(criados):
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(r)))


def test_limite_de_papeis_e_guard_real_fiscal_0012(lab_papeis):
    conectar, nome, dono, erp, escritor, empresa, outra, autor, uso = lab_papeis
    with conectar(dono) as c:
        assert c.execute("SELECT pg_get_userbyid(relowner),relforcerowsecurity "
                         "FROM pg_class WHERE oid='fiscal_brinde_numero'::regclass").fetchone() == (dono, True)

    # Duas conexões independentes por login real, não SET ROLE de superusuário.
    with conectar(erp) as a, conectar(escritor) as b:
        for c in (a, b):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(dono)))
            for ddl in (
                "ALTER TABLE fiscal_emitido DISABLE TRIGGER fiscal_emitido_guard_brinde_numero",
                "ALTER TABLE fiscal_brinde_numero DISABLE TRIGGER fiscal_brinde_numero_proteger",
                "DROP TABLE fiscal_brinde_numero",
                "TRUNCATE fiscal_brinde_numero",
                "DROP FUNCTION fiscal_brinde_numero_guard()",
                "CREATE OR REPLACE FUNCTION fiscal_brinde_numero_guard() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$",
                "CREATE TABLE public.atalho(id int)",
                "CREATE SCHEMA atalho",
                "CREATE TEMP TABLE fiscal_brinde_numero(id int)",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    c.execute(ddl)
            c.execute("SELECT set_config('mooduo.allowed_company_ids',%s,false), "
                      "set_config('mooduo.user_id',%s,false)", ("{" + str(empresa) + "}", str(autor)))
        # Escritor de laboratório só reserva: não recebe privilégio fiscal geral.
        reserva = (empresa, uso, 1, 1, 2, "a" * 64, "1" * 14, autor)
        comando = ("INSERT INTO fiscal_brinde_numero(company_id,uso_id,serie,numero,ambiente,"
                   "snapshot_sha256,emitente_cnpj,autor_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            a.execute(comando, reserva)
        b.execute(comando, reserva)
        for c in (a, b):
            assert c.execute("SELECT numero FROM fiscal_brinde_numero").fetchall() == [(1,)]
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute("UPDATE fiscal_brinde_numero SET numero=2")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute("DELETE FROM fiscal_brinde_numero")
        emitir = "INSERT INTO fiscal_emitido VALUES (%s,'nfe',1,%s,%s)"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            b.execute(emitir, (empresa, 2, "venda"))
        with pytest.raises(psycopg.errors.CheckViolation, match="reservado"):
            a.execute(emitir, (empresa, 1, "venda"))
        with pytest.raises(psycopg.errors.CheckViolation, match="indisponível"):
            a.execute(emitir, (empresa, 2, "catalogo.promocao.brinde"))
        a.execute(emitir, (empresa, 2, "venda"))
        assert a.execute("SELECT numero FROM fiscal_emitido").fetchall() == [(2,)]

        # RLS respeita o contexto declarado, mas não autentica GUCs: não é prova de
        # isolamento contra um runtime comprometido que consiga alterar seu próprio contexto.
        b.execute("SELECT set_config('mooduo.allowed_company_ids',%s,false)", ("{" + str(outra) + "}",))
        assert b.execute("SELECT count(*) FROM fiscal_brinde_numero").fetchone() == (0,)

    # A reparação LEGADA reenquadraria a tabela; identificamos a incompatibilidade
    # sem executá-la nem implementar qualquer mudança de propriedade em produção.
    with psycopg.connect(db.admin_dsn_for(settings, nome), autocommit=True) as c:
        outros = c.execute(db._OBJETOS_DE_OUTRO_DONO, (erp,)).fetchall()
        assert any(schema == "public" and tabela == "fiscal_brinde_numero"
                   for _, _, schema, tabela in outros)
