"""Login externo por loja. Nenhum token Google ou código SMS é persistido."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from collections import deque
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from psycopg.types.json import Jsonb

from ...config import settings
from . import conta as A

IMMUTAVEL = re.compile(r"[A-Za-z0-9_-]{1,255}")
E164 = re.compile(r"\+[1-9][0-9]{7,14}")
DADOS_INVALIDOS = "Não foi possível confirmar o acesso. Confira os dados ou tente outro método."
_LOCK = threading.Lock()
_LIM = {}
_HTTP = threading.BoundedSemaphore(3)


def _sid(valor, prefixo):
    return isinstance(valor, str) and re.fullmatch(prefixo + r"[a-fA-F0-9]{32}", valor)


def _hash(valor):
    return hmac.new(settings.secret_key.encode(), valor.encode(), hashlib.sha256).hexdigest()


def _fingerprint(config):
    return _hash(json.dumps(config, separators=(",", ":"), sort_keys=True))


def _limitar(empresa, site, ip, canal, sujeito=None):
    agora = time.monotonic()
    chaves = {(canal, "empresa", str(empresa)): 70, (canal, "site", str(site)): 45,
              (canal, "ip", _hash(str(ip)[:64])): 10}
    if sujeito:
        chaves[(canal, "numero", _hash(sujeito))] = 3 if canal == "sms_envio" else 7
    with _LOCK:
        for k in tuple(_LIM):
            fila = _LIM[k]
            while fila and fila[0] <= agora - 900:
                fila.popleft()
            if not fila:
                _LIM.pop(k)
        if len(_LIM) > 20000 or any(len(_LIM.get(k, ())) >= maximo for k, maximo in chaves.items()):
            raise A.ContaErro("Muitas tentativas. Aguarde alguns minutos antes de tentar novamente.")
        for k in chaves:
            _LIM.setdefault(k, deque()).append(agora)


def configuracao(empresa, site):
    try:
        dados = json.loads(os.environ.get("MOODUO_LOJA_LOGIN_JSON", "{}"))
        cfg = dados[str(empresa)][str(site)]
        if not isinstance(cfg, dict):
            return {}
        resultado = {}
        g = cfg.get("google")
        s = cfg.get("sms")
        if isinstance(g, dict) and g.get("ativo") is True:
            keys = ("client_id", "client_secret", "redirect_uri")
            if all(isinstance(g.get(k), str) and 0 < len(g[k]) < 1024 for k in keys):
                uri = urlsplit(g["redirect_uri"])
                if (uri.scheme == "https" and uri.hostname and not uri.username and not uri.password
                        and not uri.query and not uri.fragment and uri.path.endswith("/loja-online/conta/google/retorno")):
                    resultado["google"] = {k: g[k] for k in keys}
        if isinstance(s, dict) and s.get("ativo") is True:
            if (_sid(s.get("service_sid"), "VA") and _sid(s.get("account_sid"), "AC")
                    and isinstance(s.get("auth_token"), str) and 1 <= len(s["auth_token"]) <= 128):
                resultado["sms"] = {k: s[k] for k in ("service_sid", "account_sid", "auth_token")}
        return resultado
    except (TypeError, KeyError, ValueError):
        return {}


def _registro(env, site, navegador, provedor, dados):
    chave = secrets.token_urlsafe(32)
    env.conn.execute("""DELETE FROM ecommerce_cliente_desafio WHERE company_id=%s AND site_id=%s
        AND expira_em<=now()""", (env.company_id, site.id))
    env.conn.execute("""INSERT INTO ecommerce_cliente_desafio
        (company_id,site_id,chave_hash,navegador_hash,provedor,dados,expira_em)
        VALUES (%s,%s,%s,%s,%s,%s,now()+interval '5 minutes')""",
        (env.company_id, site.id, _hash(chave), _hash(navegador), provedor, Jsonb(dados)))
    return chave


def _abrir(env, site, navegador, provedor, chave, *, consumir):
    if not isinstance(chave, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", chave) or not navegador:
        raise A.ContaErro(DADOS_INVALIDOS)
    where = """ WHERE company_id=%s AND site_id=%s AND chave_hash=%s AND navegador_hash=%s
        AND provedor=%s AND expira_em>now()"""
    sql = ("DELETE FROM ecommerce_cliente_desafio" if consumir else "SELECT dados FROM ecommerce_cliente_desafio")
    row = env.conn.execute(sql + where + (" RETURNING dados" if consumir else ""),
        (env.company_id, site.id, _hash(chave), _hash(navegador), provedor)).fetchone()
    if not row:
        raise A.ContaErro(DADOS_INVALIDOS)
    return row[0]


def _cliente(env, site, provedor, sujeito, nome, email=None):
    # O provedor/sujeito é a identidade; e-mail nunca vincula contas existentes.
    chave = _hash(f"{env.company_id}|{site.id}|{provedor}|{sujeito}")
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (chave,))
    cliente = env.conn.execute("""SELECT c.id,c.ativo FROM ecommerce_cliente_identidade i
        JOIN ecommerce_cliente c ON (c.company_id,c.site_id,c.id)=(i.company_id,i.site_id,i.cliente_id)
        WHERE i.company_id=%s AND i.site_id=%s AND i.provedor=%s AND i.sujeito=%s""",
        (env.company_id, site.id, provedor, sujeito)).fetchone()
    if cliente:
        if not cliente[1]:
            raise A.ContaErro(DADOS_INVALIDOS)
        return A._sessao(env, site, cliente[0])
    uid = uuid.uuid4()
    novo = env.conn.execute("""INSERT INTO ecommerce_cliente (id,company_id,site_id,nome,email)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT (company_id,site_id,email) DO NOTHING RETURNING id""",
        (uid, env.company_id, site.id, nome, email)).fetchone()
    if not novo:
        raise A.ContaErro("Não foi possível usar este método. Se você já tem conta na loja, use o login original.")
    env.conn.execute("""INSERT INTO ecommerce_cliente_identidade (company_id,site_id,provedor,sujeito,cliente_id)
        VALUES (%s,%s,%s,%s,%s)""", (env.company_id, site.id, provedor, sujeito, uid))
    return A._sessao(env, site, uid)


def _request(method, url, *, cliente=None, **kwargs):
    def dados(http):
        resp = http.request(method, url, **kwargs)
        resp.raise_for_status()
        body = resp.json()
        if not isinstance(body, dict):
            raise ValueError
        return body
    try:
        if cliente is not None:
            return dados(cliente)
        if not _HTTP.acquire(blocking=False):
            raise ValueError
        try:
            with httpx.Client(timeout=5, follow_redirects=False, trust_env=False) as http:
                return dados(http)
        finally:
            _HTTP.release()
    except (httpx.HTTPError, ValueError):
        raise A.ContaErro(DADOS_INVALIDOS) from None


def _b64(valor):
    if not isinstance(valor, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,8192}", valor):
        raise ValueError
    return base64.b64decode(valor + "=" * (-len(valor) % 4), altchars=b"-_", validate=True)


def _id_google(token, client_id, nonce, cliente):
    """Valida assinatura e claims antes de aceitar o UserInfo do Google."""
    try:
        if not isinstance(token, str) or len(token) > 12000:
            raise ValueError
        head, body, sign = token.split(".")
        header, dados = json.loads(_b64(head)), json.loads(_b64(body))
        if (not isinstance(header, dict) or not isinstance(dados, dict) or header.get("alg") != "RS256"
                or not isinstance(header.get("kid"), str) or not IMMUTAVEL.fullmatch(header["kid"])):
            raise ValueError
        chaves = _request("GET","https://www.googleapis.com/oauth2/v3/certs",cliente=cliente).get("keys")
        if not isinstance(chaves,list):
            raise ValueError
        chave = next((k for k in chaves if isinstance(k,dict) and k.get("kid") == header["kid"]
                      and k.get("kty") == "RSA" and k.get("alg","RS256") == "RS256"), None)
        if not chave:
            raise ValueError
        n, e = (int.from_bytes(_b64(chave[c]),"big") for c in ("n","e"))
        if not 2048 <= n.bit_length() <= 4096 or e not in (3,65537):
            raise ValueError
        rsa.RSAPublicNumbers(e,n).public_key().verify(_b64(sign),f"{head}.{body}".encode(),
                                                     padding.PKCS1v15(),hashes.SHA256())
        aud = dados.get("aud")
        audiencias = [aud] if isinstance(aud,str) else aud
        agora = int(time.time())
        exp, iat = dados.get("exp"), dados.get("iat")
        if (dados.get("iss") not in ("https://accounts.google.com","accounts.google.com")
                or not isinstance(audiencias,list) or client_id not in audiencias
                or (len(audiencias)>1 and dados.get("azp") != client_id)
                or ("azp" in dados and dados["azp"] != client_id)
                or type(exp) is not int or type(iat) is not int or not iat <= agora + 60 < exp + 60
                or iat < agora - 600 or dados.get("nonce") != nonce):
            raise ValueError
        return dados
    except (InvalidSignature, ValueError, KeyError, TypeError):
        raise A.ContaErro(DADOS_INVALIDOS) from None


def iniciar_google(env, site, navegador, cfg, callback, ip):
    if cfg["redirect_uri"] != callback:
        raise A.ContaErro(DADOS_INVALIDOS)
    _limitar(env.company_id, site.id, ip, "google_inicio")
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    nonce = secrets.token_urlsafe(32)
    state = _registro(env, site, navegador, "google", {
        "verifier": verifier, "nonce": nonce, "redirect": callback, "config": _fingerprint(cfg)})
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": cfg["client_id"], "redirect_uri": callback, "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce, "code_challenge": challenge,
        "code_challenge_method": "S256"})


def validar_google(env, site, navegador, cfg, callback, state, code, ip, *, cliente=None):
    _limitar(env.company_id, site.id, ip, "google_validar")
    desafio = _abrir(env, site, navegador, "google", state, consumir=True)
    if (cfg["redirect_uri"] != callback or desafio["redirect"] != callback
            or not hmac.compare_digest(desafio["config"], _fingerprint(cfg))
            or not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_./~+-]{1,2048}", code)):
        raise A.ContaErro(DADOS_INVALIDOS)
    token = _request("POST", "https://oauth2.googleapis.com/token", cliente=cliente, data={
        "grant_type": "authorization_code", "client_id": cfg["client_id"], "client_secret": cfg["client_secret"],
        "code": code, "code_verifier": desafio["verifier"], "redirect_uri": callback})
    access = token.get("access_token")
    if (str(token.get("token_type")).lower() != "bearer" or not isinstance(access, str)
            or not re.fullmatch(r"[A-Za-z0-9_.~+/=-]{1,4096}", access)):
        raise A.ContaErro(DADOS_INVALIDOS)
    comprovante = _id_google(token.get("id_token"),cfg["client_id"],desafio["nonce"],cliente)
    conta = _request("GET", "https://openidconnect.googleapis.com/v1/userinfo", cliente=cliente,
                     headers={"Authorization": "Bearer " + access})
    sujeito, email = conta.get("sub"), conta.get("email")
    if (conta.get("email_verified") is not True or not isinstance(email, str)
            or not isinstance(sujeito, str) or not IMMUTAVEL.fullmatch(sujeito) or sujeito != comprovante.get("sub")):
        raise A.ContaErro(DADOS_INVALIDOS)
    nome = conta.get("name")
    nome = " ".join(nome.split())[:120] if isinstance(nome, str) else ""
    return _cliente(env, site, "google", sujeito, nome if len(nome) >= 2 else "Cliente Google", A._email(email))


def _sms(cfg, acao, dados, cliente):
    url = "https://verify.twilio.com/v2/Services/" + cfg["service_sid"] + "/" + acao
    r = _request("POST", url, auth=(cfg["account_sid"], cfg["auth_token"]), data=dados, cliente=cliente)
    if (r.get("service_sid") != cfg["service_sid"] or r.get("account_sid") != cfg["account_sid"]
            or r.get("channel") != "sms" or not _sid(r.get("sid"), "VE")):
        raise A.ContaErro(DADOS_INVALIDOS)
    return r


def iniciar_sms(env, site, navegador, cfg, telefone, ip, *, cliente=None):
    telefone = re.sub(r"[ ().-]", "", telefone[:32])
    if not E164.fullmatch(telefone) or not telefone.startswith("+55"):
        raise A.ContaErro("Informe um celular brasileiro com +55, DDD e número.")
    _limitar(env.company_id, site.id, ip, "sms_envio", telefone)
    r = _sms(cfg, "Verifications", {"To": telefone, "Channel": "sms"}, cliente)
    if r.get("to") != telefone or r.get("status") != "pending":
        raise A.ContaErro(DADOS_INVALIDOS)
    return _registro(env, site, navegador, "sms", {
        "numero": telefone, "sid": r["sid"], "config": _fingerprint(cfg)})


def validar_sms(env, site, navegador, cfg, chave, codigo, ip, *, cliente=None):
    if not re.fullmatch(r"[0-9]{4,10}", codigo):
        raise A.ContaErro("Informe o código recebido por SMS.")
    desafio = _abrir(env, site, navegador, "sms", chave, consumir=False)
    numero = desafio["numero"]
    if not hmac.compare_digest(desafio["config"], _fingerprint(cfg)):
        raise A.ContaErro(DADOS_INVALIDOS)
    _limitar(env.company_id, site.id, ip, "sms_codigo", numero)
    # Serializa a conclusão do desafio, mas um código incorreto permite nova tentativa.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (_hash(chave),))
    _abrir(env, site, navegador, "sms", chave, consumir=False)
    r = _sms(cfg, "VerificationCheck", {"VerificationSid": desafio["sid"], "Code": codigo}, cliente)
    if r.get("status") != "approved" or r.get("valid") is not True or r["sid"] != desafio["sid"] or r.get("to") != numero:
        raise A.ContaErro(DADOS_INVALIDOS)
    _abrir(env, site, navegador, "sms", chave, consumir=True)
    return _cliente(env, site, "sms", numero, "Cliente da loja")
