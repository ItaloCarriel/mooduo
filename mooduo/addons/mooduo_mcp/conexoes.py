"""Credenciais MCP locais; nunca armazenam ou devolvem a chave novamente."""
from __future__ import annotations

import hashlib
import re
import secrets
from uuid import UUID, uuid4

MODULO = "mooduo_mcp"
TOKEN = re.compile(r"(?:mooduo_mcp|mooduo_oauth)\.([0-9a-f]{32})\.([0-9a-f]{64})")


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


PERFIS = ("legado", "leitura", "operacional", "amplo")


def emitir(env, nome, user_id, dias, operacoes=None, modulos_leitura=(), modulos_escrita=(), *,
           perfil="legado", nivel_max="A", substitui=None):
    """Emite a chave (mostrada uma vez; só o digest fica). O responsável é um humano ativo da empresa; quem emite
    fica registrado em emitida_por. Perfil diferente de 'legado' liga a camada genérica controlada."""
    nome = " ".join(nome.split())
    if not 2 <= len(nome) <= 80 or dias not in {7, 30, 90}:
        raise ConexaoErro("Informe um nome de 2 a 80 caracteres e uma validade permitida.")
    if perfil not in PERFIS or nivel_max not in ("A", "B"):
        raise ConexaoErro("Perfil ou nível inválido.")
    if perfil in ("legado", "leitura") and set(modulos_escrita) - {"mooduo_core"}:
        raise ConexaoErro("Perfil de leitura não escreve.")
    if perfil == "leitura":
        modulos_escrita = ()
    if not habilitado(env) or not any(uid == user_id for uid, _ in membros(env)):
        raise ConexaoErro("Selecione um usuário ativo desta empresa.")
    segredo = f"mooduo_mcp.{UUID(str(env.company_id)).hex}.{secrets.token_hex(32)}"
    env.conn.execute("""INSERT INTO mcp_conexao
      (id, company_id, user_id, nome, segredo_digest, escopo, expira_em, operacoes, modulos_leitura, modulos_escrita,
       perfil, nivel_max, emitida_por, substitui_id)
      VALUES (%s,%s,%s,%s,%s,'produtos.ler',now()+%s*interval '1 day',%s,%s,%s,%s,%s,%s,%s)""",
      (uuid4(),env.company_id,user_id,nome,_digest(segredo),dias,operacoes or ["search"],list(modulos_leitura),
       list(modulos_escrita),perfil,nivel_max,env.user_id,substitui))
    return segredo


def listar(env, busca="", estado="", offset=0, limite=40, *, referencia=None):
    linhas = env.conn.execute("""WITH filtradas AS (
      SELECT k.id,k.nome,u.nome AS responsavel,k.expira_em,k.criado_em,k.ultimo_uso,k.usos,
        CASE WHEN k.revogado_em IS NOT NULL THEN 'Revogada'
             WHEN k.expira_em<=now() THEN 'Expirada'
             WHEN NOT u.ativo OR uc.user_id IS NULL THEN 'Sem acesso'
             ELSE 'Válida' END situacao
        FROM mcp_conexao k JOIN core_user u ON u.id=k.user_id
        LEFT JOIN core_user_company uc ON uc.user_id=k.user_id AND uc.company_id=k.company_id
        WHERE k.company_id=%s AND (%s::uuid IS NULL OR k.id=%s)
      ) SELECT id,nome,responsavel,expira_em,situacao,ultimo_uso,usos,count(*) OVER ()
        FROM filtradas WHERE (%s='' OR strpos(lower(nome || ' ' || responsavel), lower(%s))>0)
          AND (%s='' OR situacao=%s)
        ORDER BY criado_em DESC,id LIMIT %s OFFSET %s""",
        (env.company_id,referencia,referencia,busca,busca,estado,estado,limite,offset)).fetchall()
    return [r[:7] for r in linhas], (linhas[0][7] if linhas else 0)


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


def autenticar(env, token, recurso=None):
    """Digest + conexão viva + responsável ativo na empresa. Token OAuth também confere o recurso (audiência,
    RFC 8707) gravado na concessão contra o recurso deste servidor (Integrações I6)."""
    if empresa_do_token(token) != env.company_id or not habilitado(env):
        return None
    oauth = token.startswith("mooduo_oauth.")
    if oauth and not recurso:
        return None
    return env.conn.execute("""SELECT k.id,k.user_id,k.escopo FROM mcp_conexao k
        JOIN core_user u ON u.id=k.user_id AND u.ativo
        JOIN core_company c ON c.id=k.company_id AND c.ativo
        JOIN core_user_company uc ON uc.user_id=u.id AND uc.company_id=c.id
        WHERE k.company_id=%s AND k.segredo_digest=%s AND k.revogado_em IS NULL AND k.expira_em>now()
          AND (NOT %s OR EXISTS (SELECT 1 FROM mcp_oauth_renovacao r
                                  WHERE r.conexao_id=k.id AND r.company_id=k.company_id AND r.recurso=%s))
        FOR NO KEY UPDATE OF k""", (env.company_id,_digest(token),oauth,recurso)).fetchone()


_DETALHES = ("ferramenta", "modelo", "operacao", "nivel", "escrita", "simulado", "registro_ids", "campos",
             "codigo_erro", "duracao_ms", "bytes_resposta", "hash_args", "cliente", "ip_prefixo", "proposta_id")


def ip_prefixo(ip):
    """Só o prefixo (/24 no IPv4, /48 no IPv6): basta para investigar abuso sem guardar o IP inteiro."""
    import ipaddress

    try:
        end = ipaddress.ip_address(str(ip))
    except ValueError:
        return None
    return str(ipaddress.ip_network(f"{end}/{24 if end.version == 4 else 48}", strict=False))


def registrar_uso(env, conexao, metodo, resultado, detalhe=None):
    """Nunca guarda corpo, valor de campo, chave ou IP inteiro: só nomes, ids, códigos e o HMAC dos argumentos."""
    metodo = metodo if metodo in ("initialize","ping","tools/list","tools/call") else "outro"
    d = {k: v for k, v in (detalhe or {}).items() if k in _DETALHES and v is not None}
    if "registro_ids" in d:
        d["registro_ids"] = [str(x) for x in list(d["registro_ids"])[:100]]
    if "campos" in d:
        d["campos"] = [str(x)[:64] for x in list(d["campos"])[:200]]
    if "ferramenta" in d:
        d["ferramenta"] = str(d["ferramenta"])[:120]
    total = env.conn.execute("""UPDATE mcp_conexao SET ultimo_uso=now(),usos=usos+1
       WHERE company_id=%s AND id=%s RETURNING usos""", (env.company_id,conexao)).fetchone()[0]
    cols = ["company_id","conexao_id","metodo","resultado",*d]
    env.conn.execute(f"INSERT INTO mcp_requisicao({','.join(cols)}) VALUES ({','.join(['%s']*len(cols))})",
                     (env.company_id,conexao,metodo,resultado,*d.values()))
    if (total % 100) == 1:
        env.conn.execute("""DELETE FROM mcp_requisicao
          WHERE company_id=%s AND criado_em<now()-interval '30 days'""",(env.company_id,))


def requisicoes(env, offset, limite=40):
    linhas = env.conn.execute("""SELECT c.nome,r.metodo,r.resultado,r.criado_em,count(*) OVER ()
       FROM mcp_requisicao r JOIN mcp_conexao c ON c.id=r.conexao_id AND c.company_id=r.company_id
       WHERE r.company_id=%s AND r.criado_em >= now()-interval '30 days'
       ORDER BY r.id DESC LIMIT %s OFFSET %s""", (env.company_id,limite,offset)).fetchall()
    return [linha[:4] for linha in linhas], linhas[0][4] if linhas else 0
