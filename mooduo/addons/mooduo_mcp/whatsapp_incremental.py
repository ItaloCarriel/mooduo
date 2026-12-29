"""Read-only, bounded local inbox feed. No WhatsApp API calls or read receipts."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken

from ...config import settings
from ...orm.env import AccessError
from . import whatsapp_mcp as WA

MODELO = "mcp.whatsapp_evolution_entradas"
MODULO = WA.MODULO
MAX_LIMITE = 10
MAX_CORPO = 1200
INITIAL = 30 * 60 * 1000
OVERLAP = 10 * 60 * 1000
WINDOW = 60 * 60 * 1000
DELAY = 5 * 1000
STALE = 2 * 60 * 60 * 1000
RETENTION = 24 * 60 * 60 * 1000
TOKEN_MAX = 2048
MAX_CONTATOS = 5
PROPOSITO = b"mooduo/mcp/evolution/entradas/v1"
INVALIDO = "Cursor inválido, expirado ou de outra autorização. Não reinicie automaticamente."


def habilitado():
    return os.environ.get("MOODUO_MCP_WA_INCREMENTAL") == "1"


def disponivel(env, op):
    return habilitado() and op == "read" and WA.disponivel(env, op)


def _crypto():
    key = hmac.new(settings.secret_key.encode(), PROPOSITO, hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _seal(scope, window):
    return _crypto().encrypt(json.dumps({"v": 1, "scope": scope, "window": window},
                                       separators=(",", ":")).encode()).decode()


def _open(token, scope):
    if not isinstance(token, str) or not 1 <= len(token) <= TOKEN_MAX or not token.isascii():
        raise ValueError(INVALIDO)
    try:
        data = json.loads(_crypto().decrypt(token.encode(), ttl=RETENTION // 1000))
        if data["v"] != 1 or data["scope"] != scope:
            raise ValueError()
        w = data["window"]
        if (not isinstance(w, dict) or set(w) != {"lo", "hi", "after"}
                or type(w["lo"]) is not int or type(w["hi"]) is not int
                or not 0 <= w["lo"] < w["hi"] < (1 << 48)
                or w["hi"] - w["lo"] > WINDOW + OVERLAP):
            raise ValueError()
        if w["after"] is not None:
            if not isinstance(w["after"], str) or len(w["after"]) != 36:
                raise ValueError()
            after = UUID(w["after"])
            if after.version != 7 or not w["lo"] <= after.int >> 80 < w["hi"]:
                raise ValueError()
        return w
    except (InvalidToken, UnicodeError, ValueError, TypeError, KeyError, OverflowError):
        raise ValueError(INVALIDO) from None


def _contatos(values):
    # Exact international digits, never normalize a Brazilian ninth digit or use
    # substring search. Refuse duplicates rather than silently broadening scope.
    if (not isinstance(values, list) or not 1 <= len(values) <= MAX_CONTATOS
            or any(not isinstance(v, str) or not re.fullmatch(r"\+[1-9][0-9]{6,14}", v) for v in values)
            or len(set(values)) != len(values)):
        raise ValueError("Informe de 1 a 5 números internacionais exatos, com + e DDI.")
    return sorted(v[1:] for v in values)


def _boundary(ms):
    return UUID(int=ms << 80)


def _window(now, old):
    """Frozen page interval or a fresh bounded interval following prior completion.

    Timer is local DB clock, not messageTimestamp. Cursor after=None means prior
    window was exhausted. No silent resumption after retention expires.
    """
    cutoff = now - DELAY
    if old is None:
        return {"lo": cutoff - INITIAL, "hi": cutoff, "after": None}, False, False
    if old["lo"] < now - RETENTION or old["hi"] > now + OVERLAP:
        raise ValueError(INVALIDO)
    late = now - old["hi"] > STALE
    if old["after"] is not None:
        return dict(old), late, old["hi"] < cutoff - OVERLAP
    # If a caller polls immediately or the clock moves slightly backwards, do
    # not rewind or advance the watermark. Re-run only bounded overlap.
    hi = max(old["hi"], min(cutoff, old["hi"] + WINDOW))
    lo = old["hi"] - OVERLAP
    return {"lo": lo, "hi": hi, "after": None}, late, hi < cutoff


def definicao(f):
    return {"name": f["nome"],
            "description": "Consulta apenas novas mensagens recebidas dos contatos exatos informados, na caixa WhatsApp autorizada. "
                           "Primeira consulta: últimos 30 minutos de ingestão local. Guarde e reutilize o cursor; "
                           "pagine enquanto mais=true; deduplique por id. Não reinicie cursor inválido automaticamente. "
                           "Sobreposição de 10 minutos cobre atrasos limitados, não prova sincronização completa. "
                           "Não marca leitura, não envia e não retorna anexos.",
            "inputSchema": {"type": "object", "properties": {
                "contatos": {"type": "array", "minItems": 1, "maxItems": MAX_CONTATOS, "uniqueItems": True,
                             "items": {"type": "string", "pattern": r"^\+[1-9][0-9]{6,14}$"}},
                "cursor": {"type": "string", "maxLength": TOKEN_MAX},
                "limite": {"type": "integer", "minimum": 1, "maximum": min(MAX_LIMITE, f["limite_max"])}},
                "required": ["contatos"], "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True,
                            "openWorldHint": False}}


def ler(env, f, conexao, args):
    from . import registro as R

    # Fresh native authorization, including current field/module revision and OAuth
    # connection. A cursor is not a bearer credential and cannot expand access.
    if (not disponivel(env, "read") or not conexao or f["modelo"] != MODELO
            or f["operacao"] != "read" or not R.conexao_do_usuario(env, conexao)
            or not R.autorizada_conexao(env, f, conexao)):
        raise AccessError("Ferramenta indisponível.")
    rev = R.versao_protegida(env, f)
    if not rev:
        raise AccessError("Ferramenta indisponível.")
    if not isinstance(args, dict) or set(args) - {"contatos", "cursor", "limite"}:
        raise ValueError("Parâmetros inválidos.")
    contatos = _contatos(args.get("contatos"))
    maximo = min(MAX_LIMITE, f["limite_max"])
    limit = args.get("limite", maximo)
    if type(limit) is not int or not 1 <= limit <= maximo:
        raise ValueError("Limite inválido.")
    account = WA.EVO._conta(env)
    if not account:
        raise AccessError("Ferramenta indisponível.")
    # The existing Evolution gate validates admin and exact pinned company/origin/
    # instance. No provider lookups; only data already persisted for this account.
    scope = [str(env.company_id), str(account[0]), account[1], str(env.user_id), str(conexao), rev, contatos]
    old = _open(args["cursor"], scope) if "cursor" in args else None
    now = env.conn.execute("SELECT floor(extract(epoch FROM clock_timestamp())*1000)::bigint").fetchone()[0]
    w, lag, backlog = _window(now, old)
    after = UUID(w["after"]) if w["after"] else _boundary(w["lo"])
    corpo = f["campos"].get("corpo", (False, False))[0]
    contato = f["campos"].get("contato", (False, False))[0]
    # Fixed SELECT projections; no names/phone/content unless independently granted.
    # UUIDv7 interval hits the existing UUID primary-key index; enforces exact
    # tenant, account, and valid individual-conversation relation in SQL as well.
    rows = env.conn.execute("""SELECT i.id,i.conversa_id,i.criada_em,m.tipo,
                     CASE WHEN %s THEN left(i.corpo,%s) END,
                     CASE WHEN %s THEN char_length(i.corpo)>%s ELSE false END,
                     CASE WHEN %s THEN c.contato END
               FROM wa_evo_item i JOIN wa_evo_conversa c
                 ON (c.company_id,c.conta_id,c.id)=(i.company_id,i.conta_id,i.conversa_id)
               LEFT JOIN wa_evo_media m
                 ON (m.company_id,m.conta_id,m.conversa_id,m.item_id)=(i.company_id,i.conta_id,i.conversa_id,i.id)
               JOIN wa_evo_conta a ON (a.company_id,a.id)=(i.company_id,i.conta_id)
               WHERE i.company_id=%s AND i.conta_id=%s AND a.ativo AND a.conta_ref=%s
                 AND c.contato=ANY(%s) AND i.direcao='entrada' AND i.id>%s AND i.id<%s
                 AND substring(i.id::text,15,1)='7'
               ORDER BY i.id LIMIT %s""",
        (corpo, MAX_CORPO, corpo, MAX_CORPO, contato, env.company_id, account[0], account[1], contatos,
         after, _boundary(w["hi"]), limit + 1)).fetchall()
    # A revocation or account replacement committed during the query must not
    # return the rows we just read. Linearize at this final authorization check.
    current = R.ferramenta(env, f["nome"])
    current_account = WA.EVO._conta(env)
    if (not current or not R.conexao_do_usuario(env, conexao)
            or not R.autorizada_conexao(env, current, conexao)
            or R.versao_protegida(env, current) != rev or current["campos"] != f["campos"]
            or not current_account or current_account[:2] != account[:2]):
        raise AccessError("Ferramenta indisponível.")
    dados = []
    for item, conversation, when, tipo, text, truncated, number in rows[:limit]:
        msg = {"id": str(item), "conversa_id": str(conversation), "quando": when.isoformat(), "tipo": tipo or "texto"}
        if corpo:
            msg.update(corpo=text, truncado=truncated)
        if contato:
            msg["numero"] = "+" + number
        dados.append(msg)
    more = len(rows) > limit
    next_window = dict(w, after=str(rows[limit-1][0]) if more else None)
    # Continue catch-up in additional bounded windows; no missed history claimed.
    # A finished page interval always resumes from its previous hi - overlap.
    return {"entradas": dados, "cursor": _seal(scope, next_window), "mais": more or backlog,
            "atrasado": lag, "sobreposicao_segundos": OVERLAP // 1000}
