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


@pytest.fixture()
def lab_instalacao():
    """Instalação real dos módulos, com configuração exclusiva do migrador.

    Nenhuma configuração global é substituída; não se chama o bootstrap
    com o papel de execução. Só nomes aleatórios, em banco descartável.
    """
    from dataclasses import replace

    nome = "mooduo_test_papeis_" + uuid4().hex[:16]
    dono, erp = nome + "_dono", nome + "_erp"
    assert e_banco_de_teste(nome) and not {dono, erp} & papeis_protegidos()
    senhas = {r: secrets.token_urlsafe(24) for r in (dono, erp)}
    cfg_dono = replace(settings, db_name=nome, db_user=dono, db_password=senhas[dono], seed_demo=False)
    cfg_erp = replace(cfg_dono, db_user=erp, db_password=senhas[erp])
    criados = []
    banco_criado = False
    with psycopg.connect(settings.admin_database_url, autocommit=True) as admin:
        try:
            for r in senhas:
                admin.execute(sql.SQL(
                    "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS "
                    "NOCREATEDB NOCREATEROLE NOINHERIT"
                ).format(sql.Identifier(r), sql.Literal(senhas[r])))
                criados.append(r)
            admin.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0").format(
                sql.Identifier(nome), sql.Identifier(dono)))
            banco_criado = True
            admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(nome)))
            admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(nome), sql.Identifier(erp)))
            yield cfg_dono, cfg_erp
        finally:
            if banco_criado:
                admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(nome)))
            for r in reversed(criados):
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(r)))


def test_bootstrap_migracao_e_reparo_real_com_executor_nao_proprietario(lab_instalacao):
    """Ensaio de configuração explícita, não opção liberada em produção."""
    from types import SimpleNamespace
    from mooduo.addons.mooduo_studio import models as studio
    from mooduo.modules.installer import install_all
    from mooduo.db_papeis import PapeisErro, verificar_executor_brinde

    cfg_dono, cfg_erp = lab_instalacao
    dono, erp = cfg_dono.db_user, cfg_erp.db_user
    # A função real de bootstrap recebe apenas a configuração do migrador.
    db.bootstrap(cfg_dono)
    empresa, grupo = uuid4(), uuid4()
    with db.connect(cfg_dono) as c:
        assert c.execute("SELECT session_user,current_user").fetchone() == (dono, dono)
        c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        ordem = install_all(c, cfg_dono.addons_path)
        assert {"mooduo_fiscal_br", "mooduo_catalogo", "mooduo_studio"} <= set(ordem)
        migracoes = c.execute("SELECT module,filename FROM mooduo_migration ORDER BY 1,2").fetchall()
        assert ("mooduo_fiscal_br", "0012_reserva_numeracao_brinde.sql") in migracoes
        c.execute("INSERT INTO core_company_group(id,nome) VALUES (%s,'Grupo laboratório')", (grupo,))
        c.execute("""INSERT INTO core_company(id,group_id,cnpj,razao_social,segmento,uf,municipio_ibge,regime_tributario)
                     VALUES (%s,%s,'00000000000000','Empresa laboratório','varejo','RO','1100205','simples')""",
                  (empresa, grupo))
        # Concessões específicas para o pequeno fluxo sob prova, sem ALL ou DDL.
        c.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(erp)))
        c.execute(sql.SQL("GRANT SELECT,INSERT ON fiscal_emitido,pgto_forma TO {}").format(sql.Identifier(erp)))
        c.execute(sql.SQL("GRANT SELECT ON fiscal_brinde_numero,mooduo_migration TO {}").format(sql.Identifier(erp)))
        c.execute(sql.SQL("GRANT SELECT ON studio_migration TO {}").format(sql.Identifier(erp)))
        # O mecanismo de DDL do Studio funciona sob o migrador exclusivamente.
        with c.transaction():
            studio._ddl(SimpleNamespace(conn=c), "mooduo_x_lab", "DDL sintético",
                        "CREATE TABLE studio_laboratorio_papeis(id int)",
                        "DROP TABLE studio_laboratorio_papeis")
        assert c.execute("SELECT count(*) FROM studio_migration WHERE module='mooduo_x_lab'").fetchone() == (1,)
        # Nenhuma função SECURITY DEFINER do esquema de aplicação pode ser
        # presumida segura. A migração atual não introduz nenhuma.
        assert c.execute("""SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname='public' AND p.prosecdef
            AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid='pg_proc'::regclass
                            AND d.objid=p.oid AND d.deptype='e')""").fetchall() == []

    # Simula um objeto administrativo legado. A reparação REAL deve
    # transferi-lo somente para o proprietário separado, não ao runtime.
    with psycopg.connect(db.admin_dsn_for(cfg_dono, cfg_dono.db_name), autocommit=True) as c:
        c.execute("CREATE TABLE lab_objeto_administrativo(id int)")
        assert c.execute("SELECT pg_get_userbyid(relowner) FROM pg_class "
                         "WHERE oid='lab_objeto_administrativo'::regclass").fetchone() != (erp,)
    db.bootstrap(cfg_dono)
    with db.connect(cfg_dono) as c:
        assert install_all(c, cfg_dono.addons_path) == ordem
        assert c.execute("SELECT module,filename FROM mooduo_migration ORDER BY 1,2").fetchall() == migracoes
        for objeto in ("fiscal_emitido", "fiscal_brinde_numero", "catalogo_promocao_uso",
                       "studio_laboratorio_papeis", "lab_objeto_administrativo"):
            assert c.execute("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid=%s::regclass",
                             (objeto,)).fetchone() == (dono,)
        assert c.execute("SELECT pg_get_userbyid(proowner) FROM pg_proc "
                         "WHERE oid='fiscal_emitido_guard_brinde_numero()'::regprocedure").fetchone() == (dono,)
    with db.connect(cfg_erp) as c:
        assert c.execute("SELECT session_user,current_user").fetchone() == (erp, erp)
        verificar_executor_brinde(c, proprietario=dono, executor=erp)
        assert c.execute("SELECT pg_has_role(current_user,%s,'MEMBER')", (dono,)).fetchone() == (False,)
        assert c.execute("SELECT count(*) FROM mooduo_migration").fetchone() == (len(migracoes),)
        c.execute("SELECT set_config('mooduo.allowed_company_ids',%s,false)", ("{" + str(empresa) + "}",))
        # DML ordinário real permitido, sem emissão/transmissão/pagamento.
        c.execute("INSERT INTO pgto_forma(id,company_id,nome,tipo) VALUES (%s,%s,'PIX','pix')",
                  (uuid4(), empresa))
        emitir = ("INSERT INTO fiscal_emitido(id,company_id,documento,chave,ambiente,serie,numero,origem_modelo) "
                  "VALUES (%s,%s,'nfe',%s,2,1,%s,%s)")
        c.execute(emitir, (uuid4(), empresa, "lab-rascunho", 1, "venda"))
        assert c.execute("SELECT situacao FROM fiscal_emitido").fetchall() == [("rascunho",)]
        with pytest.raises(psycopg.errors.CheckViolation, match="indisponível"):
            c.execute(emitir, (uuid4(), empresa, "lab-brinde", 2, "catalogo.promocao.brinde"))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("ALTER TABLE fiscal_emitido DISABLE TRIGGER fiscal_emitido_guard_brinde_numero")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(dono)))
        # A operação real do Estúdio hoje pede DDL na mesma conexão.
        # Confirmar que ela NÃO funciona no runtime é um requisito de
        # segurança e identifica a necessidade de um migrador mediado.
        with pytest.raises(psycopg.errors.InsufficientPrivilege), c.transaction():
            studio._ddl(SimpleNamespace(conn=c), "mooduo_x_lab", "DDL negado",
                        "CREATE TABLE studio_laboratorio_negado(id int)")
        assert c.execute("SELECT to_regclass('studio_laboratorio_negado')").fetchone() == (None,)
        assert c.execute("SELECT count(*) FROM studio_migration WHERE module='mooduo_x_lab'").fetchone() == (1,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("INSERT INTO mooduo_migration(module,filename) VALUES ('lab','forjada.sql')")
        c.execute("SELECT set_config('mooduo.allowed_company_ids','{}',false)")
        assert c.execute("SELECT count(*) FROM fiscal_emitido").fetchone() == (0,)
        # Uma sessão não proprietária só é candidata se não puder gravar a
        # reserva. Simula uma concessão errada e prova que o preflight recusa.
        with db.connect(cfg_dono) as owner:
            with pytest.raises(PapeisErro):
                verificar_executor_brinde(owner, proprietario=dono, executor=erp)
            owner.execute(sql.SQL("GRANT INSERT ON fiscal_brinde_numero TO {}").format(sql.Identifier(erp)))
        with pytest.raises(PapeisErro, match="não pode gravar"):
            verificar_executor_brinde(c, proprietario=dono, executor=erp)
        with db.connect(cfg_dono) as owner:
            owner.execute(sql.SQL("REVOKE INSERT ON fiscal_brinde_numero FROM {}").format(sql.Identifier(erp)))
        verificar_executor_brinde(c, proprietario=dono, executor=erp)
        # A concessão por coluna não aparece em has_table_privilege.
        with db.connect(cfg_dono) as owner:
            owner.execute(sql.SQL("GRANT INSERT(numero) ON fiscal_brinde_numero TO {}").format(sql.Identifier(erp)))
        with pytest.raises(PapeisErro, match="não pode gravar"):
            verificar_executor_brinde(c, proprietario=dono, executor=erp)
        with db.connect(cfg_dono) as owner:
            owner.execute(sql.SQL("REVOKE INSERT(numero) ON fiscal_brinde_numero FROM {}").format(sql.Identifier(erp)))
        verificar_executor_brinde(c, proprietario=dono, executor=erp)


def test_snapshot_ddl_so_por_dono_e_metadados_protegidos(lab_instalacao):
    """Ensaio real de leitura independente; nenhum executor DDL novo."""
    from mooduo.addons.mooduo_studio import models as studio
    from mooduo.ddl_estado import _SEQUENCIAS, _TABELAS, capturar_contexto
    from mooduo.ddl_intencao import IntencaoErro, revisar
    from mooduo.modules.installer import install_all
    from types import SimpleNamespace

    cfg_dono, cfg_erp = lab_instalacao
    dono, erp = cfg_dono.db_user, cfg_erp.db_user
    db.bootstrap(cfg_dono)
    empresa, grupo, ator, instancia = (uuid4() for _ in range(4))
    op = "studio.adicionar_campo"
    args = dict(banco=cfg_dono.db_name, dono=dono, erp=erp, instancia=instancia,
                ator=ator, release="a" * 64, addons_path=cfg_dono.addons_path,
                operacoes=frozenset({op}), nativos_permitidos=frozenset())
    p = {"id": str(uuid4()), "operacao": op, "expira_em": 1200,
         "parametros": {"modulo": "mooduo_x_revisao", "modelo": "x_lab_revisao",
                        "campo": "x_cor", "tipo": "char", "rotulo": "Cor"}}
    with db.connect(cfg_dono) as owner:
        owner.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        install_all(owner, cfg_dono.addons_path)
        owner.execute("INSERT INTO core_company_group(id,nome) VALUES (%s,'Grupo sintético')", (grupo,))
        owner.execute("""INSERT INTO core_company(id,group_id,cnpj,razao_social,segmento,uf,municipio_ibge,regime_tributario)
            VALUES (%s,%s,'00000000000000','Empresa sintética','varejo','RO','1100205','simples')""", (empresa, grupo))
        owner.execute("""INSERT INTO core_user(id,login,nome,password_hash,company_id,is_admin,is_developer)
            VALUES (%s,'lab-revisao','Operador sintético','não é credencial',%s,true,true)""", (ator, empresa))
        owner.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (ator, empresa))
        owner.execute("INSERT INTO studio_module(name,display_name) VALUES ('mooduo_x_revisao','Revisão')")
        owner.execute("""INSERT INTO mooduo_module_state(name,version,state,runtime)
            VALUES ('mooduo_x_revisao','1','installed','both')""")
        owner.execute("""INSERT INTO studio_model(model,module,label,scope)
            VALUES ('x_lab_revisao','mooduo_x_revisao','Laboratório','empresa')""")
        # Código nativo do Studio cria tabela real de fixture, nunca SQL do pedido.
        with owner.transaction():
            studio._create_table(SimpleNamespace(conn=owner), {
                "model": "x_lab_revisao", "module": "mooduo_x_revisao", "scope": "empresa",
            })
        owner.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(erp)))
        owner.execute(sql.SQL("GRANT SELECT ON studio_module,studio_model,studio_field TO {}").format(
            sql.Identifier(erp)))
        # Entrada 0013 usa CREATE TEMP TABLE ... ON COMMIT DROP. A tabela
        # some, mas o namespace temporário da sessão instaladora permanece.
        # Não reutilizar esta conexão para revisão, nem relaxar search_path.
        assert owner.execute("SELECT pg_my_temp_schema() <> 0").fetchone() == (True,)
        with pytest.raises(IntencaoErro, match="Conexão de revisão"):
            capturar_contexto(owner, **args)

    # A revisão usa logins novos, independentes do processo instalador.
    with db.connect(cfg_dono) as owner, db.connect(cfg_erp) as runtime:
        identidade = owner.execute("""SELECT current_database()::text,session_user::text,
            current_user::text,pg_get_userbyid(datdba)::text,current_schemas(true)::text[],
            current_setting('session_replication_role'),pg_my_temp_schema()=0
            FROM pg_database WHERE datname=current_database()""").fetchone()
        assert identidade[0] == cfg_dono.db_name
        assert tuple(identidade[1:4]) == (dono, dono, dono)
        assert identidade[4] == ["pg_catalog", "public"]
        assert identidade[5:] == ("origin", True)
        assert owner.execute("""SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication
            FROM pg_roles WHERE rolname=current_user""").fetchone() == (False,) * 5
        inicial = capturar_contexto(owner, **args)
        assert inicial == capturar_contexto(owner, **args)
        # Instalação completa registra também o módulo Studio de CFOP,
        # via mooduo_entrada/0004_cfop_tabela.sql, não apenas a fixture.
        assert inicial.studio_instalados == frozenset({"mooduo_x_cfop", "mooduo_x_revisao"})
        assert owner.execute("""SELECT m.state FROM public.mooduo_module_state m
            JOIN public.studio_module s ON s.name=m.name
            WHERE s.name='mooduo_x_cfop'""").fetchone() == ("installed",)
        assert owner.execute("""SELECT count(*) FROM public.studio_action
            WHERE module='mooduo_x_cfop' AND model='entrada.item' AND active""").fetchone() == (1,)
        assert ("mooduo_x_revisao", "x_lab_revisao") in inicial.studio_modelos
        assert ("x_lab_revisao", "x_name") in inicial.campos_existentes
        plano = revisar(p, inicial, agora=1000)
        assert b'"executavel":false' in plano.canonico
        assert runtime.execute("SELECT count(*) FROM studio_model").fetchone() == (1,)
        # Mesmo conhecendo ou declarando um UUID técnico, o login comum não vira fonte.
        runtime.execute("SELECT set_config('mooduo.user_id',%s,false)", (str(ator),))
        with pytest.raises(IntencaoErro, match="Conexão de revisão"):
            capturar_contexto(runtime, **args)
        for t in sorted(_TABELAS):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                runtime.execute(sql.SQL("DELETE FROM public.{} WHERE false").format(sql.Identifier(t)))
        for s in sorted(_SEQUENCIAS):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                runtime.execute("SELECT nextval(%s::regclass)", (s,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime.execute("UPDATE core_user SET is_developer=true WHERE id=%s", (ator,))
        # Grant restrito a coluna é igualmente incompatível, embora DML de tabela inteira não tenha sido dado.
        owner.execute(sql.SQL("GRANT UPDATE(label) ON studio_field TO {}").format(sql.Identifier(erp)))
        with pytest.raises(IntencaoErro, match="não estão protegidos"):
            capturar_contexto(owner, **args)
        owner.execute(sql.SQL("REVOKE UPDATE(label) ON studio_field FROM {}").format(sql.Identifier(erp)))
        assert capturar_contexto(owner, **args) == inicial
        # Metadados legítimos do dono mudam a revisão; nenhuma execução assinada é introduzida.
        owner.execute("UPDATE studio_model SET label='Nome alterado' WHERE model='x_lab_revisao'")
        assert capturar_contexto(owner, **args).hash_estado != inicial.hash_estado
        owner.execute("UPDATE studio_model SET label='Laboratório' WHERE model='x_lab_revisao'")
        assert capturar_contexto(owner, **args) == inicial
        owner.execute("UPDATE core_user SET is_developer=false WHERE id=%s", (ator,))
        with pytest.raises(IntencaoErro, match="administrador desenvolvedor ativo"):
            capturar_contexto(owner, **args)
        owner.execute("UPDATE core_user SET is_developer=true WHERE id=%s", (ator,))
        # Inventário fechado não aceita nova tabela de metadados não prevista.
        owner.execute("CREATE TABLE studio_lab_metadado_novo(id int)")
        with pytest.raises(IntencaoErro, match="Inventário"):
            capturar_contexto(owner, **args)
        owner.execute("DROP TABLE studio_lab_metadado_novo")
        assert capturar_contexto(owner, **args) == inicial
        # Recebimento inerte com nonce exclusivo, sem nenhuma ação no modelo.
        _comprovar_recibo_ddl_lab(owner, runtime, cfg_dono, args, p)


def _comprovar_recibo_ddl_lab(owner, runtime, cfg_dono, args, pedido):
    from concurrent.futures import ThreadPoolExecutor
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from mooduo.ddl_estado import capturar_contexto
    from mooduo.ddl_intencao import IntencaoErro, revisar
    from mooduo.ddl_recibo_lab import criar_recibos_lab, registrar_recibo_lab

    trio = {k: args[k] for k in ("banco", "dono", "erp")}
    criar_recibos_lab(owner, **trio)
    agora = owner.execute("SELECT floor(extract(epoch from clock_timestamp()))::bigint").fetchone()[0]
    pronto = {**pedido, "id": str(uuid4()), "expira_em": agora + 180}
    contexto = capturar_contexto(owner, **args)
    chave = Ed25519PrivateKey.generate()

    def parametros(p):
        plano = revisar(p, contexto, agora=agora)
        return dict(plano_aprovado=plano.canonico, assinatura=chave.sign(plano.mensagem_assinatura),
                    chave_operador=chave.public_key())

    assinatura = parametros(pronto)

    def admitir(_):
        with db.connect(cfg_dono) as c:
            return registrar_recibo_lab(c, pronto, **args, **assinatura)

    with ThreadPoolExecutor(max_workers=2) as executor:
        recibos = list(executor.map(admitir, range(2)))
    assert {r.estado for r in recibos} == {"registrado", "ja_registrado"}
    assert len({r.digest for r in recibos}) == 1
    assert not any(r.executavel for r in recibos)
    assert owner.execute("SELECT count(*) FROM public.ddl_revisao_recibo_lab").fetchone() == (1,)
    assert owner.execute("SELECT count(*) FROM pg_attribute WHERE attrelid='x_lab_revisao'::regclass "
                         "AND attname='x_cor' AND NOT attisdropped").fetchone() == (0,)
    divergente = {**pronto, "parametros": {**pronto["parametros"], "rotulo": "Outra cor"}}
    with pytest.raises(IntencaoErro, match="já utilizado"):
        registrar_recibo_lab(owner, divergente, **args, **parametros(divergente))
    novo = {**pronto, "id": str(uuid4())}
    prova = parametros(novo)
    with pytest.raises(IntencaoErro, match="assinatura|Assinatura"):
        registrar_recibo_lab(owner, novo, **args, **{**prova, "assinatura": b"x"*64})
    owner.execute("UPDATE studio_model SET label='Mudança após revisão' WHERE model='x_lab_revisao'")
    with pytest.raises(IntencaoErro, match="plano atual"):
        registrar_recibo_lab(owner, novo, **args, **prova)
    owner.execute("UPDATE studio_model SET label='Laboratório' WHERE model='x_lab_revisao'")
    assert capturar_contexto(owner, **args) == contexto
    with pytest.raises(IntencaoErro, match="Conexão de revisão"):
        registrar_recibo_lab(runtime, novo, **args, **prova)
    for cmd in (
            "SELECT * FROM public.ddl_revisao_recibo_lab",
            "DELETE FROM public.ddl_revisao_recibo_lab",
            "TRUNCATE public.ddl_revisao_recibo_lab",
            "INSERT INTO public.ddl_revisao_recibo_lab(nonce) VALUES (gen_random_uuid())"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime.execute(cmd)
    owner.execute(sql.SQL("GRANT UPDATE(digest) ON public.ddl_revisao_recibo_lab TO {}"
                          ).format(sql.Identifier(args["erp"])))
    with pytest.raises(IntencaoErro, match="não estão protegidos"):
        registrar_recibo_lab(owner, novo, **args, **prova)
    owner.execute(sql.SQL("REVOKE UPDATE(digest) ON public.ddl_revisao_recibo_lab FROM {}"
                          ).format(sql.Identifier(args["erp"])))
    # Uma mutação concorrente não pode ser ignorada por snapshot antigo:
    # transação reserva locks antes da leitura e falha dentro do prazo.
    with db.connect(cfg_dono) as mutante:
        with mutante.transaction(force_rollback=True):
            mutante.execute("UPDATE studio_model SET label='Mudança concorrente' WHERE model='x_lab_revisao'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                registrar_recibo_lab(owner, novo, **args, **prova)
    assert owner.execute("SELECT count(*) FROM public.ddl_revisao_recibo_lab").fetchone() == (1,)
    assert registrar_recibo_lab(owner, novo, **args, **prova).estado == "registrado"
    assert owner.execute("SELECT count(*) FROM public.ddl_revisao_recibo_lab").fetchone() == (2,)
