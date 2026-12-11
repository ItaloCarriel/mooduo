"""Convites e identidades externas do Site, restritos a uma empresa e a um site."""
from __future__ import annotations

from hashlib import sha256
import re
import secrets
import uuid

from ...security import hash_password, verify_password

EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
TOKEN = re.compile(r"[a-f0-9]{64}")
FALHA = "Credenciais inválidas ou acesso ao portal não concedido."
LINK_INVALIDO = "Link inválido ou expirado. Solicite um novo à equipe."
_SIMULADO = hash_password(secrets.token_urlsafe(32))


class PortalErro(ValueError):
    pass


def email_norm(email):
    e = (email or "").strip().lower()
    return e if len(e) <= 254 and EMAIL.fullmatch(e) else None


def _chave(env, site):
    if not env.company_id or not site or site.company_id != env.company_id:
        raise PortalErro(FALHA)
    return env.company_id, site.id


def _digest(token):
    return sha256(token.encode()).hexdigest() if isinstance(token, str) and TOKEN.fullmatch(token) else None


def _novo(env, site, conta, operacao):
    chave = _chave(env, site)
    token = secrets.token_hex(32)
    minutos = 2880 if operacao == "convite" else 30
    env.conn.execute("DELETE FROM site_portal_link WHERE company_id=%s AND site_id=%s AND conta_id=%s",
                     (*chave, conta))
    env.conn.execute("""INSERT INTO site_portal_link VALUES (%s,%s,%s,%s,%s,now()+%s*interval '1 minute')""",
                     (_digest(token), *chave, conta, operacao, minutos))
    return token


def convidar(env, site, parceiro_id):
    """Exige autorização administrativa no controller. Não envia e-mail."""
    chave = _chave(env, site)
    parceiro = env.conn.execute("""SELECT email FROM core_parceiro
        WHERE id=%s AND company_id=%s AND deleted_at IS NULL FOR SHARE""",
        (parceiro_id, env.company_id)).fetchone()
    email = email_norm(parceiro[0]) if parceiro else None
    if not email:
        raise PortalErro("Escolha um contato desta empresa com e-mail válido.")
    conta = env.conn.execute("""SELECT id,email,ativa,aceita_em FROM site_portal_conta
        WHERE company_id=%s AND site_id=%s AND parceiro_id=%s FOR UPDATE""", (*chave, parceiro_id)).fetchone()
    if conta and conta[1] == email and conta[2] and conta[3]:
        raise PortalErro("Este contato já tem acesso. Use redefinir senha ou revogue o acesso.")
    if conta:
        env.conn.execute("""UPDATE site_portal_conta SET email=%s,ativa=true,aceita_em=NULL,
            senha_hash=NULL,cliente_loja_id=NULL WHERE company_id=%s AND site_id=%s AND id=%s""",
            (email, *chave, conta[0]))
        ident = conta[0]
    else:
        ident = uuid.uuid4()
        row = env.conn.execute("""INSERT INTO site_portal_conta(id,company_id,site_id,parceiro_id,email)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
            (ident, *chave, parceiro_id, email)).fetchone()
        if not row:
            raise PortalErro("Já existe um convite ou uma conta nesse site para esse e-mail.")
    return {"token": _novo(env, site, ident, "convite"), "email": email}


def redefinir(env, site, email):
    e = email_norm(email)
    if not e:
        return None
    row = env.conn.execute("""SELECT c.id FROM site_portal_conta c JOIN core_parceiro p
        ON p.id=c.parceiro_id AND p.company_id=c.company_id
        WHERE c.company_id=%s AND site_id=%s AND c.email=%s AND c.ativa AND c.aceita_em IS NOT NULL
          AND c.senha_hash IS NOT NULL AND p.deleted_at IS NULL AND lower(trim(p.email))=c.email FOR UPDATE OF c""",
        (*_chave(env, site), e)).fetchone()
    return {"token": _novo(env, site, row[0], "redefinir"), "email": e} if row else None


def _limpar_sessoes(env, chave, conta_id):
    env.conn.execute("DELETE FROM site_portal_sessao WHERE company_id=%s AND site_id=%s AND conta_id=%s",
                     (*chave, conta_id))


def revogar(env, site, parceiro_id):
    chave = _chave(env, site)
    row = env.conn.execute("""UPDATE site_portal_conta SET ativa=false WHERE company_id=%s AND site_id=%s
        AND parceiro_id=%s RETURNING id""", (*chave, parceiro_id)).fetchone()
    if row:
        _limpar_sessoes(env, chave, row[0])
        env.conn.execute("DELETE FROM site_portal_link WHERE company_id=%s AND site_id=%s AND conta_id=%s",
                         (*chave, row[0]))
    return bool(row)


def _sessao(env, site, ident):
    chave = _chave(env, site)
    env.conn.execute("DELETE FROM site_portal_sessao WHERE company_id=%s AND site_id=%s AND expira_em<=now()", chave)
    token = secrets.token_hex(32)
    env.conn.execute("""INSERT INTO site_portal_sessao VALUES (%s,%s,%s,%s,now()+interval '12 hours')""",
                     (_digest(token), *chave, ident))
    return token


def aceitar(env, site, *, token, finalidade, senha="", conta_loja=None):
    chave = _chave(env, site)
    d = _digest(token)
    if not d or finalidade not in ("convite", "redefinir"):
        raise PortalErro(LINK_INVALIDO)
    if conta_loja is None and not 12 <= len(senha) <= 128:
        raise PortalErro("Use uma senha de 12 a 128 caracteres.")
    if conta_loja is not None and finalidade != "convite":
        raise PortalErro(LINK_INVALIDO)
    # Ordem de lock igual a emissão/revogação: conta antes de consumir o link.
    row = env.conn.execute("""SELECT c.id,c.email FROM site_portal_link l
        JOIN site_portal_conta c ON (c.company_id,c.site_id,c.id)=(l.company_id,l.site_id,l.conta_id)
        JOIN core_parceiro p ON p.id=c.parceiro_id AND p.company_id=c.company_id
        WHERE l.digest=%s AND l.company_id=%s AND l.site_id=%s AND l.finalidade=%s AND l.expira_em>now()
          AND c.ativa AND p.deleted_at IS NULL AND lower(trim(p.email))=c.email FOR UPDATE OF c""",
        (d,*chave,finalidade)).fetchone()
    if not row or (conta_loja and email_norm(conta_loja.get("email")) != row[1]):
        raise PortalErro(LINK_INVALIDO)
    consumiu = env.conn.execute("""DELETE FROM site_portal_link WHERE digest=%s AND company_id=%s AND site_id=%s
        AND conta_id=%s AND finalidade=%s AND expira_em>now() RETURNING digest""",
        (d,*chave,row[0],finalidade)).fetchone()
    if not consumiu:
        raise PortalErro(LINK_INVALIDO)
    env.conn.execute("""UPDATE site_portal_conta SET aceita_em=now(),senha_hash=%s,cliente_loja_id=%s
        WHERE company_id=%s AND site_id=%s AND id=%s""",
        (None if conta_loja else hash_password(senha), conta_loja["id"] if conta_loja else None, *chave, row[0]))
    _limpar_sessoes(env, chave, row[0])
    return None if conta_loja else _sessao(env, site, row[0])


def entrar(env, site, email, senha):
    e = email_norm(email)
    row = env.conn.execute("""SELECT c.id,c.senha_hash FROM site_portal_conta c JOIN core_parceiro p
        ON p.id=c.parceiro_id AND p.company_id=c.company_id
        WHERE c.company_id=%s AND site_id=%s AND c.email=%s AND c.ativa AND c.aceita_em IS NOT NULL
          AND p.deleted_at IS NULL AND lower(trim(p.email))=c.email FOR UPDATE OF c""", (*_chave(env, site), e)).fetchone()
    senha_hash = row[1] if row else None
    if not 1 <= len(senha) <= 128 or not verify_password(senha, senha_hash or _SIMULADO) or not senha_hash:
        raise PortalErro(FALHA)
    return _sessao(env, site, row[0])


def identidade(env, site, *, token=None, conta_loja=None):
    chave = _chave(env, site)
    d = _digest(token)
    consulta = """SELECT c.parceiro_id,p.nome FROM site_portal_conta c JOIN core_parceiro p
        ON p.id=c.parceiro_id AND p.company_id=c.company_id"""
    regra = """c.company_id=%s AND c.site_id=%s AND c.ativa AND c.aceita_em IS NOT NULL
        AND p.deleted_at IS NULL AND lower(trim(p.email))=c.email"""
    if d:
        row = env.conn.execute(consulta + """ JOIN site_portal_sessao s
            ON (s.company_id,s.site_id,s.conta_id)=(c.company_id,c.site_id,c.id) WHERE """ + regra
            + " AND s.digest=%s AND s.expira_em>now() AND c.senha_hash IS NOT NULL", (*chave,d)).fetchone()
        if row:
            return {"parceiro_id": row[0], "nome": row[1], "tipo": "portal"}
    if conta_loja:
        row = env.conn.execute(consulta + " WHERE " + regra + " AND c.cliente_loja_id=%s AND c.email=%s",
                               (*chave, conta_loja["id"], email_norm(conta_loja.get("email")))).fetchone()
        if row:
            return {"parceiro_id": row[0], "nome": row[1], "tipo": "portal", "id_loja": conta_loja["id"]}
    return None


def sair(env, site, token):
    d = _digest(token)
    if d:
        env.conn.execute("DELETE FROM site_portal_sessao WHERE company_id=%s AND site_id=%s AND digest=%s",
                         (*_chave(env, site), d))
