"""Cliente server-side do CMS/CRM do Mooduo Cloud.

Não contém rota pública, não grava dados pessoais nem permite URL configurável.
Os chamadores só podem apresentar sucesso após confirmação válida do Cloud.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import stat
from datetime import datetime
from uuid import UUID

import httpx

_ORIGEM = "https://cloud.mooduo.com.br"
_BASE = "/internal/site/v1/"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,256}")
_ETAG = re.compile(r'"[0-9a-f]{64}"')
_HASH = re.compile(r"[0-9a-f]{64}")
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_MAX_RESPONSE = 256 * 1024 + 1024


class CloudSiteErro(Exception):
    """Erro redigido sem detalhes ou corpo remoto."""

    def __init__(self, status: int, retry_after: int | None = None):
        self.status, self.retry_after = status, retry_after
        super().__init__("Serviço Cloud indisponível." if status >= 500 else "Solicitação Cloud recusada.")


def _token(papel: str) -> str:
    if os.environ.get("MOODUO_SITE_CLOUD_ENABLED") != "1":
        raise CloudSiteErro(503)
    try:
        p = pathlib.Path(os.environ[f"MOODUO_SITE_CLOUD_{papel}_TOKEN_FILE"])
        if not p.is_absolute() or p.is_symlink():
            raise ValueError
        with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as arquivo:
            info = os.fstat(arquivo.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 512:
                raise ValueError
            valor = arquivo.read(513).decode("ascii").strip()
        if not _TOKEN.fullmatch(valor):
            raise ValueError
    except (KeyError, OSError, ValueError, UnicodeError):
        raise CloudSiteErro(503) from None
    return valor


def _campos(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError
    return value


def _txt(value, limit=12000):
    if not isinstance(value, str) or len(value) > limit or any(
        ord(c) < 32 and c not in "\n\r\t" or ord(c) == 127 for c in value
    ):
        raise ValueError
    return value


def _obj(value, names):
    _campos(value, names)
    for name in names:
        _txt(value[name])
    return value


def _lista(value, validator):
    if not isinstance(value, list) or len(value) > 100:
        raise ValueError
    for item in value:
        validator(item)


def _plano(value):
    _campos(value, ("slug", "nome", "descricao", "preco_centavos", "periodicidade", "modulos"))
    for f in ("slug", "nome", "descricao", "periodicidade"):
        _txt(value[f])
    if type(value["preco_centavos"]) is not int or not 0 <= value["preco_centavos"] <= 100000000:
        raise ValueError
    if value["periodicidade"] not in {"mensal", "anual", "unico"}:
        raise ValueError
    _lista(value["modulos"], lambda item: _txt(item, 128))
    if len(value["slug"]) > 64 or not _SLUG.fullmatch(value["slug"]):
        raise ValueError


def _slugged(value, fields):
    _obj(value, fields)
    if not _SLUG.fullmatch(value["slug"]):
        raise ValueError


def _https_url(texto):
    if "\\" in texto or any(c.isspace() for c in texto):
        raise ValueError
    url = httpx.URL(texto)
    if url.scheme != "https" or not url.host or url.userinfo or url.port not in {None, 443}:
        raise ValueError


def _treinamento(value):
    _slugged(value, ("slug", "titulo", "resumo", "url"))
    _https_url(value["url"])


def _contato(value):
    _obj(value, ("tipo", "label", "valor"))
    tipo, texto = value["tipo"], value["valor"]
    if tipo == "url":
        _https_url(texto)
    elif tipo == "email":
        if not _EMAIL.fullmatch(texto):
            raise ValueError
    elif tipo in {"telefone", "whatsapp"}:
        if not re.fullmatch(r"[0-9()+. -]+", texto) or not 10 <= len(re.sub(r"\D", "", texto)) <= 13:
            raise ValueError
    else:
        raise ValueError


def validar_publicacao(value):
    _campos(value, ("schema_version", "revision", "published_at", "document"))
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ValueError
    if type(value["revision"]) is not int or value["revision"] < 1:
        raise ValueError
    timestamp = datetime.fromisoformat(_txt(value["published_at"], 64).replace("Z", "+00:00"))
    if timestamp.utcoffset() is None or timestamp.utcoffset().total_seconds() != 0:
        raise ValueError
    doc = _campos(value["document"], ("empresa", "contatos", "planos", "condicoes",
                                      "representantes", "secoes", "blog", "treinamentos", "suporte"))
    _obj(doc["empresa"], ("razao_social", "nome_fantasia", "cnpj", "descricao", "endereco"))
    _lista(doc["contatos"], _contato)
    _lista(doc["planos"], _plano)
    _lista(doc["condicoes"], lambda item: _obj(item, ("titulo", "texto")))
    _lista(doc["representantes"], lambda item: _obj(item, ("nome", "regiao", "email", "telefone")))
    _lista(doc["secoes"], lambda item: _slugged(item, ("slug", "titulo", "texto")))
    _lista(doc["blog"], lambda item: _slugged(item, ("slug", "titulo", "resumo", "texto")))
    _lista(doc["treinamentos"], _treinamento)
    _obj(doc["suporte"], ("titulo", "texto", "email", "telefone"))
    return value


def _payload(tipo, envio):
    comum = ("idempotency_key", "consent_revision", "nome", "email", "empresa", "mensagem")
    extra = "telefone" if tipo == "leads" else "assunto"
    _campos(envio, (*comum, extra))
    for campo, limite in dict(idempotency_key=36, consent_revision=64, nome=180, email=254,
                              empresa=180, mensagem=3000, telefone=30, assunto=180).items():
        if campo in envio:
            _txt(envio[campo], limite)
    if not _HASH.fullmatch(envio["consent_revision"]):
        raise ValueError
    chave = UUID(envio["idempotency_key"])
    if chave.version != 4 or str(chave) != envio["idempotency_key"]:
        raise ValueError
    if not envio["nome"].strip() or not _EMAIL.fullmatch(envio["email"]) or not envio["mensagem"].strip():
        raise ValueError
    if len(json.dumps(envio, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 8192:
        raise ValueError
    if tipo == "tickets" and not envio["assunto"].strip():
        raise ValueError
    return envio


def _sem_duplicatas(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _request(method, caminho, papel, *, etag=None, payload=None, transport=None):
    headers = {"Authorization": "Bearer " + _token(papel), "Accept": "application/json"}
    if etag is not None:
        if not isinstance(etag, str) or not _ETAG.fullmatch(etag):
            raise CloudSiteErro(422)
        headers["If-None-Match"] = etag
    try:
        with httpx.Client(timeout=httpx.Timeout(8, connect=4), follow_redirects=False,
                          trust_env=False, transport=transport) as client:
            with client.stream(method, _ORIGEM + _BASE + caminho, headers=headers, json=payload) as r:
                if r.status_code == 304 and method == "GET" and etag:
                    return None, etag
                esperado = 200 if method == "GET" else 202
                if r.status_code != esperado:
                    retry = r.headers.get("Retry-After", "")
                    raise CloudSiteErro(r.status_code if r.status_code in {403, 408, 409, 411, 413, 415, 422, 429, 503} else 502,
                                        min(int(retry), 3600) if retry.isdigit() and len(retry) <= 6 else None)
                if r.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                    raise ValueError
                data = bytearray()
                for chunk in r.iter_bytes():
                    data.extend(chunk)
                    if len(data) > _MAX_RESPONSE:
                        raise ValueError
                value = json.loads(data, object_pairs_hook=_sem_duplicatas)
                if value is None:
                    raise ValueError
                return value, r.headers.get("ETag")
    except CloudSiteErro:
        raise
    except (httpx.HTTPError, ValueError, UnicodeError):
        raise CloudSiteErro(502) from None


def buscar_publicacao(*, etag=None, transport=None):
    """Retorna (publicação, ETag); publicação None somente em 304 válido."""
    value, tag = _request("GET", "publicacao", "READ", etag=etag, transport=transport)
    if value is None:
        return None, tag
    try:
        if not isinstance(tag, str) or not _ETAG.fullmatch(tag):
            raise ValueError
        return validar_publicacao(value), tag
    except (ValueError, TypeError, OverflowError, httpx.InvalidURL):
        raise CloudSiteErro(502) from None


def encaminhar(tipo, envio, *, transport=None):
    """Somente lead/ticket. Retorna identificador opaco após 202 válido."""
    if tipo not in {"leads", "tickets"}:
        raise CloudSiteErro(422)
    try:
        _payload(tipo, envio)
    except (ValueError, TypeError, AttributeError):
        raise CloudSiteErro(422) from None
    data, _ = _request("POST", tipo, "INGEST", payload=envio, transport=transport)
    try:
        _campos(data, ("request_id",))
        rid = data["request_id"]
        if not isinstance(rid, str) or UUID(rid).version != 4 or str(UUID(rid)) != rid:
            raise ValueError
        return rid
    except (ValueError, TypeError):
        raise CloudSiteErro(502) from None
