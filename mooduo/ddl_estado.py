"""Leitura experimental de metadados DDL por conexão independente.

Não é política de implantação nem executor. Não cria papel, não altera ACL,
não usa pool do ERP, não autentica operador/artefato e não executa DDL.
A constância da leitura vale apenas na transação de revisão; um executor
futuro terá de travar, revalidar e conferir objetos físicos antes de agir.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID

from psycopg import sql
from psycopg.pq import TransactionStatus

from mooduo.ddl_intencao import ContextoRevisao, IntencaoErro
from mooduo.modules.installer import a_instalar


# Inventário fechado do código atual, inclusive ações/cron e overrides.
# Novos metadados Studio exigem revisão explícita da política.
_TABELAS_STUDIO = frozenset({
    "studio_module", "studio_model", "studio_field", "studio_view",
    "studio_action", "studio_migration", "studio_audit", "studio_generation",
    "studio_field_override", "studio_action_child", "studio_automation",
    "studio_automation_action", "studio_cron", "studio_view_override",
    "studio_model_order",
})
_TABELAS = _TABELAS_STUDIO | frozenset({
    "mooduo_module_state", "mooduo_install_profile", "mooduo_migration",
    "core_user", "core_user_company",
})
_SEQUENCIAS = frozenset({"studio_migration_id_seq", "studio_audit_id_seq"})


def _verificar_sessao(conn, *, banco: str, dono: str, erp: str) -> None:
    if not banco or not dono or not erp or dono == erp:
        raise IntencaoErro("Identidades independentes obrigatórias.")
    sessao = conn.execute("""SELECT current_database()::text,session_user::text,current_user::text,
        pg_get_userbyid(datdba), current_schemas(true)::text[],
        current_setting('session_replication_role'),rolsuper,rolbypassrls,
        rolcreaterole,rolcreatedb,rolreplication
        FROM pg_database JOIN pg_roles ON rolname=current_user
        WHERE datname=current_database()""").fetchone()
    if not sessao or tuple(sessao[:4]) != (banco, dono, dono, dono):
        raise IntencaoErro("Conexão de revisão incompatível: identidade do banco ou do login.")
    if list(sessao[4]) != ["pg_catalog", "public"]:
        raise IntencaoErro("Conexão de revisão incompatível: resolução de esquemas.")
    if sessao[5] != "origin" or any(sessao[6:]):
        raise IntencaoErro("Conexão de revisão incompatível: modo ou privilégios.")
    runtime = conn.execute("""SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreaterole,
        rolcreatedb,rolreplication,
        EXISTS(SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid),
        pg_has_role(rolname,%s,'MEMBER'),
        has_database_privilege(rolname,current_database(),'CREATE,TEMP'),
        has_schema_privilege(rolname,'public','CREATE')
        FROM pg_roles WHERE rolname=%s""", (dono, erp)).fetchone()
    if not runtime or not runtime[0] or any(runtime[1:]):
        raise IntencaoErro("Papel comum não está segregado.")


def _inventario(conn, *, dono: str, erp: str) -> None:
    linhas = conn.execute("""SELECT c.relname,c.relkind::text,pg_get_userbyid(c.relowner),
        c.relrowsecurity,
        CASE WHEN c.relkind='S'
             THEN has_sequence_privilege(%s,c.oid,'USAGE,UPDATE')
             ELSE has_table_privilege(%s,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                  OR has_any_column_privilege(%s,c.oid,'INSERT,UPDATE,REFERENCES') END
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','S')
          AND (left(c.relname,7)='studio_' OR c.relname=ANY(%s))
        ORDER BY c.relname""", (erp, erp, erp, sorted(_TABELAS))).fetchall()
    esperado = {(t, "r") for t in _TABELAS} | {(s, "S") for s in _SEQUENCIAS}
    if {(n, k) for n, k, *_ in linhas} != esperado:
        raise IntencaoErro("Inventário de metadados diverge da política de revisão.")
    # Não aceitar snapshot parcial por RLS, nem confiar em grant de coluna.
    if any(owner != dono or rls or gravavel for _, _, owner, rls, gravavel in linhas):
        raise IntencaoErro("Metadados de revisão não estão protegidos.")


def _hash_metadados(conn, ator: UUID, papeis: tuple) -> str:
    # Não ler senhas, tokens, dados comerciais nem histórico pessoal de auditoria.
    # O histórico de migrações entra somente como digest, jamais como comando.
    hashes = []
    for tabela in sorted(_TABELAS - {"core_user", "core_user_company", "studio_audit"}):
        q = sql.SQL("""SELECT encode(sha256(convert_to(
            COALESCE(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text)::text,'[]'),
            'UTF8')),'hex') FROM public.{} t""").format(sql.Identifier(tabela))
        hashes.append((tabela, conn.execute(q).fetchone()[0]))
    # ACL global: vínculo/identidade do ator selecionado, não credencial.
    vinculos = conn.execute("""SELECT company_id::text FROM public.core_user_company
        WHERE user_id=%s ORDER BY company_id""", (ator,)).fetchall()
    doc = [1, str(ator), list(papeis), vinculos, hashes]
    return sha256(json.dumps(doc, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def capturar_contexto(conn, *, banco: str, dono: str, erp: str,
                      instancia: UUID, ator: UUID, release: str, addons_path: Path,
                      operacoes: frozenset[str], nativos_permitidos: frozenset[str],
                      alvos: tuple[str, ...] = ()) -> ContextoRevisao:
    """Snapshot para revisão; conexão de login do dono própria e ociosa.

    Ator, instância, release, caminho e política vêm do operador externo,
    nunca da requisição do ERP. A checagem de flags do ator acrescenta
    defesa, mas não prova que ele autenticou nem aprovou. O caminho ainda
    não é atestado/imutável pelo código; o digest de release é declarado.
    """
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise IntencaoErro("Revisão exige conexão independente e ociosa.")
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        return _capturar_na_transacao(conn, banco=banco, dono=dono, erp=erp,
                                       instancia=instancia, ator=ator, release=release, addons_path=addons_path,
                                       operacoes=operacoes, nativos_permitidos=nativos_permitidos, alvos=alvos)


def _capturar_na_transacao(conn, *, banco: str, dono: str, erp: str,
                            instancia: UUID, ator: UUID, release: str, addons_path: Path,
                            operacoes: frozenset[str], nativos_permitidos: frozenset[str],
                            alvos: tuple[str, ...] = ()) -> ContextoRevisao:
    """Leitura da mesma fonte dentro da transação controlada pelo chamador."""
    if not isinstance(ator, UUID) or not ator.int or not isinstance(instancia, UUID) or not instancia.int:
        raise IntencaoErro("Identidade externa inválida.")
    if len(set(alvos)) != len(alvos) or not set(alvos) <= nativos_permitidos:
        raise IntencaoErro("Alvos fora da política administrativa.")
    _verificar_sessao(conn, banco=banco, dono=dono, erp=erp)
    _inventario(conn, dono=dono, erp=erp)
    papeis = conn.execute("""SELECT ativo,is_admin,is_developer,company_id::text
        FROM public.core_user WHERE id=%s""", (ator,)).fetchone()
    if not papeis or tuple(papeis[:3]) != (True, True, True):
        raise IntencaoErro("Ator não é administrador desenvolvedor ativo.")
    modulos = frozenset(r[0] for r in conn.execute("""SELECT s.name FROM public.studio_module s
        JOIN public.mooduo_module_state m ON m.name=s.name WHERE m.state='installed'"""))
    modelos = frozenset(conn.execute("SELECT module,model FROM public.studio_model").fetchall())
    campos = frozenset(conn.execute("SELECT model,name FROM public.studio_field").fetchall())
    # Campos físicos não registrados também impedem o plano de adição.
    campos |= frozenset(conn.execute("""SELECT c.relname,a.attname FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid
        WHERE n.nspname='public' AND c.relname IN (SELECT model FROM public.studio_model)
          AND a.attnum>0 AND NOT a.attisdropped""").fetchall())
    planos = tuple((mod, tuple(a_instalar(conn, addons_path, mod))) for mod in alvos)
    estado = _hash_metadados(conn, ator, papeis)
    # Vincula resolução física dos nomes técnicos, não atesta schema integral.
    estado = sha256(json.dumps([estado, sorted(modelos), sorted(campos), planos],
                                separators=(",", ":")).encode("ascii")).hexdigest()
    return ContextoRevisao(instancia, ator, release, estado, operacoes, modulos,
                           modelos, campos, nativos_permitidos, planos)
