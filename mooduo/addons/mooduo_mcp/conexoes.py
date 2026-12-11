"""Credenciais MCP locais; nunca armazenam ou devolvem a chave novamente."""
from __future__ import annotations

import hashlib
import re
import secrets
from uuid import UUID, uuid4

MODULO = "mooduo_mcp"
TOKEN = re.compile(r"mooduo_mcp\.([0-9a-f]{32})\.([0-9a-f]{64})")


class ConexaoErro(ValueError):
    pass


def _digest(valor):
    return hashlib.sha256(valor.encode("ascii")).hexdigest()


def habilitado(env):
    if not env.company_id:
        return False
    return bool(env.conn.execute(
        """SELECT 1 FROM mooduo_module_state s JOIN core_company_module m ON m.module=s.name
           WHERE s.name=%s AND s.state='installed' AND m.company_id=%s AND m.ativo""", (MODULO,env.company_id)
    ).fetchone())


def membros(env):
    return env.conn.execute("""SELECT u.id,u.nome FROM core_user_company uc
        JOIN core_user u ON u.id=uc.user_id JOIN core_company c ON c.id=uc.company_id
        WHERE uc.company_id=%s AND c.ativo AND u.ativo ORDER BY u.nome,u.id LIMIT 300""",
        (env.company_id,)).fetchall()


def emitir(env, nome, user_id, dias):
    nome = " ".join(nome.split())
    if not 2 <= len(nome) <= 80 or dias not in {7, 30, 90}:
        raise ConexaoErro("Informe um nome de 2 a 80 caracteres e uma validade permitida.")
    if not habilitado(env) or not any(uid == user_id for uid, _ in membros(env)):
        raise ConexaoErro("Selecione um usuário ativo desta empresa.")
    segredo = f"mooduo_mcp.{UUID(str(env.company_id)).hex}.{secrets.token_hex(32)}"
    env.conn.execute("""INSERT INTO mcp_conexao
      (id, company_id, user_id, nome, segredo_digest, escopo, expira_em)
      VALUES (%s,%s,%s,%s,%s,'produtos.ler',now()+%s*interval '1 day')""",
      (uuid4(),env.company_id,user_id,nome,_digest(segredo),dias))
    return segredo


def listar(env, busca="", estado="", offset=0, limite=40, *, referencia=None):
    linhas = env.conn.execute("""WITH filtradas AS (
      SELECT k.id,k.nome,u.nome AS responsavel,k.expira_em,k.criado_em,
        CASE WHEN k.revogado_em IS NOT NULL THEN 'Revogada'
             WHEN k.expira_em<=now() THEN 'Expirada'
             WHEN NOT u.ativo OR uc.user_id IS NULL THEN 'Sem acesso'
             ELSE 'Válida' END situacao
        FROM mcp_conexao k JOIN core_user u ON u.id=k.user_id
        LEFT JOIN core_user_company uc ON uc.user_id=k.user_id AND uc.company_id=k.company_id
        WHERE k.company_id=%s AND (%s::uuid IS NULL OR k.id=%s)
      ) SELECT id,nome,responsavel,expira_em,situacao,count(*) OVER ()
        FROM filtradas WHERE (%s='' OR strpos(lower(nome || ' ' || responsavel), lower(%s))>0)
          AND (%s='' OR situacao=%s)
        ORDER BY criado_em DESC,id LIMIT %s OFFSET %s""",
        (env.company_id,referencia,referencia,busca,busca,estado,estado,limite,offset)).fetchall()
    return [r[:5] for r in linhas], (linhas[0][5] if linhas else 0)


def principal_exportacao(env, referencia):
    """Resolve only an active connection from the current company."""
    return env.conn.execute("""SELECT k.user_id,k.escopo FROM mcp_conexao k
        JOIN core_user u ON u.id=k.user_id AND u.ativo
        JOIN core_company c ON c.id=k.company_id AND c.ativo
        JOIN core_user_company uc ON uc.user_id=u.id AND uc.company_id=c.id
        WHERE k.id=%s AND k.company_id=%s AND k.revogado_em IS NULL AND k.expira_em>now()
        FOR SHARE OF k""", (referencia,env.company_id)).fetchone()


def revogar(env, referencia):
    return bool(env.conn.execute("""UPDATE mcp_conexao SET revogado_em=now()
        WHERE id=%s AND company_id=%s AND revogado_em IS NULL RETURNING id""",
        (referencia,env.company_id)).fetchone())


def empresa_do_token(token):
    m = TOKEN.fullmatch(token) if isinstance(token,str) else None
    return UUID(hex=m[1]) if m else None


def autenticar(env, token):
    if empresa_do_token(token) != env.company_id or not habilitado(env):
        return None
    return env.conn.execute("""SELECT k.id,k.user_id,k.escopo FROM mcp_conexao k
        JOIN core_user u ON u.id=k.user_id AND u.ativo
        JOIN core_company c ON c.id=k.company_id AND c.ativo
        JOIN core_user_company uc ON uc.user_id=u.id AND uc.company_id=c.id
        WHERE k.company_id=%s AND k.segredo_digest=%s AND k.revogado_em IS NULL AND k.expira_em>now()
        FOR SHARE OF k""", (env.company_id,_digest(token))).fetchone()
