"""Pré-verificação de propriedade do executor (experimental, sem ativação).

Não altera papéis, conexão, privilégios, contexto nem objetos. Um resultado
favorável não autentica GUCs, não autoriza adoção fiscal e não comprova que o
runtime inteiro ou o Estúdio funcionam com essa política.
"""
from __future__ import annotations


class PapeisErro(RuntimeError):
    pass


def verificar_executor_brinde(conn, *, proprietario: str, executor: str) -> None:
    """Recusa a sessão legada proprietária e guardas fiscais desprotegidos.

    Usa apenas metadados do PostgreSQL. A futura implantação precisará provar
    o vínculo externo do executor, auditar ACLs e fixar o contexto de cada
    transação; este ensaio não modifica o bootstrap nem o emissor.
    """
    if not proprietario or not executor or proprietario == executor:
        raise PapeisErro("Proprietário e executor precisam ser distintos.")
    linha = conn.execute("""SELECT session_user::text,current_user::text,rolsuper,rolbypassrls,
        rolcreaterole,rolcreatedb,rolreplication,
        EXISTS (SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid),
        pg_has_role(current_user,%s,'MEMBER'),
        has_database_privilege(current_user,current_database(),'CREATE'),
        has_database_privilege(current_user,current_database(),'TEMP'),
        has_schema_privilege(current_user,'public','CREATE'),
        current_setting('session_replication_role'), current_schemas(true)::text[]
        FROM pg_roles WHERE rolname=current_user""", (proprietario,)).fetchone()
    if (not linha or tuple(linha[:2]) != (executor, executor) or any(linha[2:12])
            or linha[12] != "origin" or list(linha[13]) != ["pg_catalog", "public"]):
        raise PapeisErro("Sessão executora possui identidade, contexto ou privilégios incompatíveis.")
    tabelas = conn.execute("""SELECT c.relname,pg_get_userbyid(c.relowner),c.relrowsecurity,c.relforcerowsecurity,
        has_table_privilege(current_user,c.oid,'TRUNCATE')
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname IN ('fiscal_emitido','fiscal_brinde_numero')
        ORDER BY c.relname""").fetchall()
    if tabelas != [("fiscal_brinde_numero", proprietario, True, True, False),
                   ("fiscal_emitido", proprietario, True, True, False)]:
        raise PapeisErro("Tabelas fiscais sem propriedade e RLS esperadas.")
    if conn.execute("""SELECT has_table_privilege(current_user,'public.fiscal_brinde_numero','INSERT')
        OR has_table_privilege(current_user,'public.fiscal_brinde_numero','UPDATE')
        OR has_table_privilege(current_user,'public.fiscal_brinde_numero','DELETE')
        OR has_any_column_privilege(current_user,'public.fiscal_brinde_numero','INSERT,UPDATE,REFERENCES')
        OR has_table_privilege(current_user,'public.fiscal_brinde_numero','REFERENCES,TRIGGER')
        """).fetchone() != (False,):
        raise PapeisErro("Executor comum não pode gravar reservas fiscais.")
    guardas = conn.execute("""SELECT c.relname,t.tgname,t.tgenabled::text,p.proname,
        pg_get_userbyid(p.proowner),p.prosecdef
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_proc p ON p.oid=t.tgfoid
        JOIN pg_namespace np ON np.oid=p.pronamespace
        WHERE n.nspname='public' AND np.nspname='public' AND NOT t.tgisinternal
        AND (c.relname,t.tgname) IN (('fiscal_brinde_numero','fiscal_brinde_numero_proteger'),
                                    ('fiscal_emitido','fiscal_emitido_guard_brinde_numero'))
        ORDER BY c.relname""").fetchall()
    esperado = [("fiscal_brinde_numero", "fiscal_brinde_numero_proteger", "O", "fiscal_brinde_numero_guard",
                 proprietario, False),
                ("fiscal_emitido", "fiscal_emitido_guard_brinde_numero", "O", "fiscal_emitido_guard_brinde_numero",
                 proprietario, False)]
    if guardas != esperado:
        raise PapeisErro("Guardas fiscais ausentes, alteradas ou desabilitadas.")
