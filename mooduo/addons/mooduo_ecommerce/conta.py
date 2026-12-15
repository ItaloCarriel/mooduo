"""Contas de clientes do site; não são usuários internos do Mooduo."""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
import uuid
from collections import deque

from ...security import hash_password, verify_password

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_TOKEN = re.compile(r"[a-f0-9]{64}")
_DUMMY = hash_password(secrets.token_urlsafe(32))
_LOCK = threading.Lock()
_TENTATIVAS: dict[tuple, deque] = {}


class ContaErro(ValueError):
    pass


def _validar_tentativa(site_id, ip, email, operacao):
    janela = 900
    agora = time.monotonic()
    chaves = ((site_id, "ip", ip[:64]), (site_id, "email", hashlib.sha256(email.encode()).digest()))
    if operacao == "cadastro":
        chaves += ((site_id, "cadastro", ip[:64]),)
    limites = {"ip": 50, "email": 10, "cadastro": 10}
    with _LOCK:
        for k in list(_TENTATIVAS) if len(_TENTATIVAS) >= 256 else chaves:
            q = _TENTATIVAS.get(k)
            if q is not None:
                while q and q[0] <= agora - janela:
                    q.popleft()
                if not q:
                    _TENTATIVAS.pop(k)
        if len(_TENTATIVAS) >= 8192 or any(len(_TENTATIVAS.get(k, ())) >= limites[k[1]] for k in chaves):
            raise ContaErro("Muitas tentativas. Aguarde alguns minutos antes de tentar novamente.")
        for k in chaves:
            _TENTATIVAS.setdefault(k, deque()).append(agora)


def _email(valor):
    email = valor.strip().lower()
    if not 3 <= len(email) <= 254 or not _EMAIL.fullmatch(email):
        raise ContaErro("Informe um e-mail válido.")
    return email


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest() if isinstance(token, str) and _TOKEN.fullmatch(token) else None


def _sessao(env, site, cliente_id):
    token = secrets.token_hex(32)
    env.conn.execute("""DELETE FROM ecommerce_cliente_sessao
        WHERE company_id=%s AND site_id=%s AND expira_em<=now()""", (env.company_id, site.id))
    env.conn.execute("""INSERT INTO ecommerce_cliente_sessao
        (token_hash,company_id,site_id,cliente_id,expira_em)
        VALUES (%s,%s,%s,%s,now()+interval '12 hours')""", (_hash_token(token), env.company_id, site.id, cliente_id))
    return token


def cadastrar(env, site, *, nome, email, senha, ip):
    nome = " ".join(nome.split())
    email = _email(email)
    if not 2 <= len(nome) <= 120 or not 12 <= len(senha) <= 128:
        raise ContaErro("Informe um nome válido e uma senha de 12 a 128 caracteres.")
    _validar_tentativa(site.id, ip, email, "cadastro")
    cliente = env.conn.execute("""INSERT INTO ecommerce_cliente (id,company_id,site_id,nome,email,senha_hash)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (company_id,site_id,email) DO NOTHING RETURNING id""",
        (uuid.uuid4(), env.company_id, site.id, nome, email, hash_password(senha))).fetchone()
    if not cliente:
        raise ContaErro("Não foi possível criar a conta. Se você já tem cadastro, entre com sua senha.")
    return _sessao(env, site, cliente[0])


def entrar(env, site, *, email, senha, ip):
    email = _email(email)
    if not 1 <= len(senha) <= 128:
        raise ContaErro("E-mail ou senha incorretos.")
    _validar_tentativa(site.id, ip, email, "entrar")
    cliente = env.conn.execute("""SELECT id,senha_hash FROM ecommerce_cliente
        WHERE company_id=%s AND site_id=%s AND email=%s AND ativo""", (env.company_id, site.id, email)).fetchone()
    hash_senha = cliente[1] if cliente else None
    if not verify_password(senha, hash_senha or _DUMMY) or not hash_senha:
        raise ContaErro("E-mail ou senha incorretos.")
    return _sessao(env, site, cliente[0])


def cliente_atual(env, site, token):
    h = _hash_token(token)
    if not h:
        return None
    row = env.conn.execute("""SELECT c.id,c.nome,c.email FROM ecommerce_cliente_sessao s
        JOIN ecommerce_cliente c USING(company_id,site_id)
        WHERE c.id=s.cliente_id AND s.company_id=%s AND s.site_id=%s AND s.token_hash=%s
          AND s.expira_em>now() AND c.ativo""", (env.company_id, site.id, h)).fetchone()
    return dict(zip(("id", "nome", "email"), row)) if row else None


def sair(env, site, token):
    h = _hash_token(token)
    if h:
        env.conn.execute("""DELETE FROM ecommerce_cliente_sessao WHERE company_id=%s AND site_id=%s
            AND token_hash=%s""", (env.company_id, site.id, h))
