"""Recibo inerte de revisão, restrito ao banco descartável do laboratório.

Não é fila, executor, migração de produção, autorização de DDL ou de brinde.
A chave e o contexto administrativo ainda são fornecidos pelo laboratório.
"""
from dataclasses import dataclass
import re
from uuid import UUID

from psycopg import sql
from psycopg.pq import TransactionStatus

from mooduo.ddl_estado import _TABELAS, _capturar_na_transacao, _verificar_sessao
from mooduo.ddl_intencao import IntencaoErro, conferir_revisao

_TABELA = "ddl_revisao_recibo_lab"


@dataclass(frozen=True)
class ReciboLab:
    nonce: UUID
    digest: str
    estado: str
    @property
    def executavel(self) -> bool:
        return False


def _guard(banco, dono, erp):
    if (not isinstance(banco, str) or not re.fullmatch(r"mooduo_test_papeis_[0-9a-f]{16}", banco)
            or dono != banco + "_dono" or erp != banco + "_erp"):
        raise IntencaoErro("Recibo disponível somente no laboratório descartável.")


def _ociosa(conn):
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise IntencaoErro("Recibo exige conexão independente e ociosa.")


def criar_recibos_lab(conn, *, banco, dono, erp):
    """Cria a estrutura só uma vez, fora de migrações e sem concessão ao ERP."""
    _guard(banco, dono, erp)
    _ociosa(conn)
    with conn.transaction():
        _verificar_sessao(conn, banco=banco, dono=dono, erp=erp)
        conn.execute("""CREATE TABLE public.ddl_revisao_recibo_lab (
            nonce uuid PRIMARY KEY, instancia uuid NOT NULL, ator uuid NOT NULL,
            digest text NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
            release text NOT NULL CHECK (release ~ '^[0-9a-f]{64}$'),
            hash_estado text NOT NULL CHECK (hash_estado ~ '^[0-9a-f]{64}$'),
            registrado timestamptz NOT NULL DEFAULT clock_timestamp())""")
        conn.execute("REVOKE ALL ON public.ddl_revisao_recibo_lab FROM PUBLIC")
        _proteger_recibos(conn, dono, erp)


def _proteger_recibos(conn, dono, erp):
    r = conn.execute("""SELECT pg_get_userbyid(c.relowner),c.relkind::text,c.relrowsecurity,
        has_table_privilege(%s,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),
        has_any_column_privilege(%s,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'),
        EXISTS(SELECT 1 FROM pg_constraint k WHERE k.conrelid=c.oid AND k.contype='p'
            AND k.conkey=ARRAY[(SELECT a.attnum FROM pg_attribute a
                               WHERE a.attrelid=c.oid AND a.attname='nonce')]::smallint[])
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname=%s""", (erp, erp, _TABELA)).fetchone()
    if r != (dono, "r", False, False, False, True):
        raise IntencaoErro("Recibos do laboratório não estão protegidos.")
    cols = conn.execute("""SELECT a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull
        FROM pg_attribute a WHERE a.attrelid='public.ddl_revisao_recibo_lab'::regclass
        AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum""").fetchall()
    if cols != [(n, t, True) for n, t in (
            ("nonce", "uuid"), ("instancia", "uuid"), ("ator", "uuid"), ("digest", "text"),
            ("release", "text"), ("hash_estado", "text"), ("registrado", "timestamp with time zone"))]:
        raise IntencaoErro("Estrutura dos recibos diverge do laboratório.")


def registrar_recibo_lab(conn, pedido, *, plano_aprovado, assinatura, chave_operador,
                        banco, dono, erp, instancia, ator, release, addons_path, operacoes,
                        nativos_permitidos, alvos=()):
    """Revalida sob locks, consome nonce e registra digest. Não executa DDL.

    A serialização da tabela de recibos evita dupla admissão e o SHARE no
    inventário protegido impede alterações concorrentes nos metadados durante
    a leitura. Não atesta código/objetos físicos, poderes de todos os papéis,
    identidade do operador externo ou alterações fora desse inventário.
    """
    _guard(banco, dono, erp)
    _ociosa(conn)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        conn.execute("SET LOCAL lock_timeout='2s'")
        _verificar_sessao(conn, banco=banco, dono=dono, erp=erp)
        # Ordem única, e duas requisições de laboratório não executam em paralelo.
        conn.execute("LOCK TABLE public.ddl_revisao_recibo_lab IN SHARE ROW EXCLUSIVE MODE")
        _proteger_recibos(conn, dono, erp)
        tabelas = sql.SQL(",").join(sql.Identifier("public", n) for n in sorted(_TABELAS))
        conn.execute(sql.SQL("LOCK TABLE {} IN SHARE MODE").format(tabelas))
        ctx = _capturar_na_transacao(conn, banco=banco, dono=dono, erp=erp, instancia=instancia,
                                     ator=ator, release=release, addons_path=addons_path,
                                     operacoes=operacoes, nativos_permitidos=nativos_permitidos, alvos=alvos)
        agora = conn.execute("SELECT floor(extract(epoch from clock_timestamp()))::bigint").fetchone()[0]
        plano = conferir_revisao(pedido, ctx, agora=agora, plano_aprovado=plano_aprovado,
                                 assinatura=assinatura, chave_operador=chave_operador)
        nonce = UUID(pedido["id"])
        esperado = (instancia, ator, plano.digest, release, ctx.hash_estado)
        anterior = conn.execute("""SELECT instancia,ator,digest,release,hash_estado
            FROM public.ddl_revisao_recibo_lab WHERE nonce=%s""", (nonce,)).fetchone()
        if anterior is not None:
            if anterior != esperado:
                raise IntencaoErro("Identificador de revisão já utilizado para outro plano.")
            return ReciboLab(nonce, plano.digest, "ja_registrado")
        conn.execute("""INSERT INTO public.ddl_revisao_recibo_lab
            (nonce,instancia,ator,digest,release,hash_estado) VALUES (%s,%s,%s,%s,%s,%s)""",
                     (nonce, *esperado))
        return ReciboLab(nonce, plano.digest, "registrado")
