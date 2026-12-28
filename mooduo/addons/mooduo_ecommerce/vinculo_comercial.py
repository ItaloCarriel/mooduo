"""Vínculo explícito, restrito ao administrador, para condições de promoção da loja.

O vínculo nunca autentica no ERP nem concede acesso a documentos de um parceiro.
O consumidor público prova a identidade somente com sua sessão de e-commerce.
"""
from __future__ import annotations

from .conta import _hash_token
from .servico import LojaErro, _rows


def _admin(env):
    if not env.user_id or not env.conn.execute(
            "SELECT 1 FROM core_user WHERE id=%s AND ativo AND is_admin AND NOT portal",
            (env.user_id,)).fetchone():
        raise LojaErro("Apenas um administrador pode configurar o vínculo comercial.")


def vincular(env, site, cliente_id, parceiro_id):
    _admin(env)
    conta = env.conn.execute(
        "SELECT ativo FROM ecommerce_cliente WHERE company_id=%s AND site_id=%s AND id=%s FOR UPDATE",
        (env.company_id, site.id, cliente_id)).fetchone()
    if conta is None:
        raise LojaErro("Conta não pertence a esta loja.")
    if parceiro_id is None:
        env.conn.execute("DELETE FROM ecommerce_cliente_parceiro WHERE company_id=%s AND site_id=%s AND cliente_id=%s",
                         (env.company_id, site.id, cliente_id))
        return
    if not conta[0]:
        raise LojaErro("A conta da loja está inativa.")
    if not env.conn.execute(
            "SELECT 1 FROM core_parceiro WHERE company_id=%s AND id=%s AND ativo AND eh_cliente AND deleted_at IS NULL FOR SHARE",
            (env.company_id, parceiro_id)).fetchone():
        raise LojaErro("Selecione um cliente ativo desta empresa.")
    env.conn.execute(
        """INSERT INTO ecommerce_cliente_parceiro (company_id,site_id,cliente_id,parceiro_id,vinculado_por)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT (company_id,site_id,cliente_id)
           DO UPDATE SET parceiro_id=excluded.parceiro_id,vinculado_por=excluded.vinculado_por,atualizado_em=now()""",
        (env.company_id, site.id, cliente_id, parceiro_id, env.user_id))


def identidade(env, site, token, *, bloquear=False):
    """Somente IDs internos para o motor e o snapshot; nunca dados de cadastro público."""
    h = _hash_token(token)
    if not site or not h:
        return {}
    conta = env.conn.execute(
        """SELECT c.id FROM ecommerce_cliente c JOIN ecommerce_cliente_sessao s
           ON s.company_id=c.company_id AND s.site_id=c.site_id AND s.cliente_id=c.id
           WHERE c.company_id=%s AND c.site_id=%s AND s.token_hash=%s AND c.ativo AND s.expira_em>now()"""
        + (" FOR SHARE OF c,s" if bloquear else ""), (env.company_id, site.id, h)).fetchone()
    if not conta:
        return {}
    dados = {"cliente_loja_id": str(conta[0])}
    # A conta fica travada até o checkout terminar, inclusive quando o vínculo não existe.
    # A troca do vínculo pelo administrador adquire FOR UPDATE na mesma conta.
    parceiro = env.conn.execute(
        """SELECT p.id,p.grupo_cliente_id FROM ecommerce_cliente_parceiro v JOIN core_parceiro p
           ON p.id=v.parceiro_id AND p.company_id=v.company_id
           WHERE v.company_id=%s AND v.site_id=%s AND v.cliente_id=%s AND p.ativo AND p.eh_cliente
             AND p.deleted_at IS NULL""" + (" FOR SHARE OF v,p" if bloquear else ""),
        (env.company_id, site.id, conta[0])).fetchone()
    if parceiro:
        dados["parceiro_id"] = str(parceiro[0])
        grupo = env.conn.execute(
            "SELECT id FROM clientes_grupo WHERE company_id=%s AND id=%s AND deleted_at IS NULL"
            + (" FOR SHARE" if bloquear else ""), (env.company_id, parceiro[1])).fetchone()
        if grupo:
            dados["grupo_cliente_id"] = str(grupo[0])
    return dados


_SQL_CONTAS = """
    SELECT c.id,c.nome,c.email,c.ativo,v.parceiro_id,p.nome AS parceiro,
           g.descricao AS grupo
    FROM ecommerce_cliente c LEFT JOIN ecommerce_cliente_parceiro v
      ON (v.company_id,v.site_id,v.cliente_id)=(c.company_id,c.site_id,c.id)
    LEFT JOIN core_parceiro p ON p.id=v.parceiro_id AND p.company_id=c.company_id
      AND p.ativo AND p.eh_cliente AND p.deleted_at IS NULL
    LEFT JOIN clientes_grupo g ON g.id=p.grupo_cliente_id AND g.company_id=c.company_id AND g.deleted_at IS NULL
    WHERE c.company_id=%s AND c.site_id=%s
"""


def contas(env, site, *, q="", estado="", offset=0, limite=30, rid=None):
    _admin(env)
    sql = _SQL_CONTAS
    params = [env.company_id, site.id]
    if rid:
        sql += " AND c.id=%s"
        params.append(rid)
    if q:
        sql += " AND strpos(lower(c.nome || ' ' || coalesce(c.email,'') || ' ' || coalesce(p.nome,'')),lower(%s))>0"
        params.append(q[:120])
    if estado == "vinculado":
        sql += " AND p.id IS NOT NULL"
    elif estado == "sem_vinculo":
        sql += " AND p.id IS NULL"
    total = env.conn.execute("SELECT count(*) FROM (" + sql + ") busca", params).fetchone()[0]
    rows = _rows(env, sql + " ORDER BY c.nome,c.id LIMIT %s OFFSET %s", (*params, limite, offset))
    return rows, total


def candidatos(env, *, q="", atual=None):
    _admin(env)
    return _rows(env, """SELECT p.id,p.nome,p.codigo,g.descricao AS grupo FROM core_parceiro p
        LEFT JOIN clientes_grupo g ON g.id=p.grupo_cliente_id AND g.company_id=p.company_id AND g.deleted_at IS NULL
        WHERE p.company_id=%s AND p.ativo AND p.eh_cliente AND p.deleted_at IS NULL
          AND (p.id=%s OR strpos(lower(p.nome || ' ' || p.codigo::text),lower(%s))>0)
        ORDER BY (p.id IS NOT DISTINCT FROM %s) DESC,p.nome,p.id LIMIT 50""",
        (env.company_id, atual, q[:120], atual))
