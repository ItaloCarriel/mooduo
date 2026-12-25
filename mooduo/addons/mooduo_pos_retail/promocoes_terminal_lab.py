"""Laboratório de terminal isolado: prova de intenção, nunca autoriza cobrança.

O processo confiável e seu armazenamento não pertencem ao navegador. A
âncora usa desafio fresco e relógio monotônico do processo, não Date.now().
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from uuid import UUID

from cryptography.hazmat.primitives import serialization

VOUCHER = b"mooduo:pdv:offline:cota:v1\x00"
LEASE = b"mooduo:pdv:offline:terminal:lease:lab:v1\x00"
RECEIPT = b"mooduo:pdv:offline:terminal:receipt:lab:v1\x00"
MAX_BYTES = 524288
MAX_RTT_MS = 5000


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def public_hash(key):
    return digest(key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def verified(raw, sig, key, domain, *, limit=MAX_BYTES):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= limit or not isinstance(sig, bytes) or len(sig) != 64:
        raise ValueError("Mensagem inválida.")
    key.verify(sig, domain + raw)
    obj = json.loads(raw)
    if not isinstance(obj, dict) or canonical(obj) != raw:
        raise ValueError("Mensagem não canônica.")
    return obj


def milliseconds(text):
    d = datetime.fromisoformat(text)
    if d.tzinfo is None:
        raise ValueError("Vigência sem fuso.")
    return int(d.astimezone(timezone.utc).timestamp() * 1000)


def candidate(raw, signature, issuer):
    d = verified(raw, signature, issuer, VOUCHER)
    for field in ("empresa", "uso", "caixa", "sessao", "venda", "uuid_local", "forma"):
        if str(UUID(d[field])) != d[field]:
            raise ValueError("Identidade inválida.")
    if (d["v"] != 1 or d["permite_cobrar_offline"] is not False
            or d["chave_sha256"] != public_hash(issuer)
            or not isinstance(d["liquido_centavos"], str)
            or not d["liquido_centavos"].isascii() or not d["liquido_centavos"].isdigit()
            or not 0 < int(d["liquido_centavos"]) < 10**16
            or milliseconds(d["inicio"]) >= milliseconds(d["fim"])):
        raise ValueError("Reserva inválida.")
    return d


def boot_ns():
    """Linux: inclui suspensão; outros sistemas exigem backend de relógio próprio."""
    if not hasattr(time, "CLOCK_BOOTTIME"):
        raise RuntimeError("Relógio independente indisponível neste terminal.")
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def open_ledger(path):
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("CREATE TABLE IF NOT EXISTS receipts (uso TEXT PRIMARY KEY, voucher TEXT UNIQUE NOT NULL,"
                 " local TEXT UNIQUE NOT NULL, receipt BLOB NOT NULL, signature BLOB NOT NULL)")
    return conn


class Terminal:
    """Chave privada provisionada no serviço; nunca retorna ao navegador."""

    def __init__(self, ledger, key, issuer, authority, *, monotonic_ns=boot_ns):
        self.ledger = ledger
        self.key = key
        self.issuer = issuer
        self.authority = authority
        self.monotonic_ns = monotonic_ns
        self.challenge = None
        self.anchor = None

    def challenge_online(self):
        self.anchor = None
        self.challenge = (secrets.token_hex(32), self.monotonic_ns())
        return self.challenge[0]

    def activate_online(self, lease, signature, raw, voucher_sig):
        if self.challenge is None:
            raise ValueError("Sessão online necessária.")
        nonce, sent = self.challenge
        self.challenge = None
        d = candidate(raw, voucher_sig, self.issuer)
        l = verified(lease, signature, self.authority, LEASE, limit=4096)
        now = self.monotonic_ns()
        rtt = (now - sent + 999999) // 1000000
        if (not 0 <= now - sent or rtt > MAX_RTT_MS
                or set(l) != {"v", "nonce", "terminal_sha256", "voucher_sha256", "server_ms"}
                or l["v"] != 1 or l["nonce"] != nonce
                or l["terminal_sha256"] != public_hash(self.key.public_key())
                or l["voucher_sha256"] != digest(raw) or type(l["server_ms"]) is not int
                or not milliseconds(d["inicio"]) <= l["server_ms"]
                or l["server_ms"] + rtt >= milliseconds(d["fim"])):
            raise ValueError("Âncora online inválida.")
        self.anchor = (l, lease, signature, now, rtt)

    def consume(self, raw, voucher_sig):
        """Commit antes de devolver prova; repetição recupera recibo idêntico."""
        d = candidate(raw, voucher_sig, self.issuer)
        h = digest(raw)
        self.ledger.execute("BEGIN IMMEDIATE")
        try:
            prev = self.ledger.execute(
                "SELECT voucher,local,receipt,signature FROM receipts WHERE uso=?", (d["uso"],)).fetchone()
            if prev:
                if prev[:2] != (h, d["uuid_local"]):
                    raise ValueError("Reserva anteriormente consumida com outros dados.")
                result = prev[2:]
                # Não permite recuperar recibo de outro terminal.
                proof = verified(*result, self.key.public_key(), RECEIPT)
                if proof["terminal_sha256"] != public_hash(self.key.public_key()):
                    raise ValueError("Recibo pertence a outro terminal.")
            else:
                if self.anchor is None:
                    raise ValueError("Reconecte o terminal; não há âncora confiável.")
                l, lease, sig, at, rtt = self.anchor
                elapsed_ns = self.monotonic_ns() - at
                lo = l["server_ms"] + elapsed_ns // 1000000
                hi = l["server_ms"] + (elapsed_ns + 999999) // 1000000 + rtt
                if (elapsed_ns < 0 or l["voucher_sha256"] != h
                        or not milliseconds(d["inicio"]) <= lo <= hi < milliseconds(d["fim"])):
                    raise ValueError("Cota fora da janela confiável.")
                receipt = canonical({"v": 1, "uso": d["uso"], "empresa": d["empresa"],
                                     "uuid_local": d["uuid_local"], "voucher_sha256": h,
                                     "terminal_sha256": l["terminal_sha256"],
                                     "lease": lease.hex(), "lease_signature": sig.hex(),
                                     "inicio_ms": lo, "fim_ms": hi, "total_centavos": d["liquido_centavos"],
                                     "permite_cobrar_offline": False})
                result = receipt, self.key.sign(RECEIPT + receipt)
                self.ledger.execute("INSERT INTO receipts VALUES (?,?,?,?,?)",
                                    (d["uso"], h, d["uuid_local"], *result))
            self.ledger.commit()
            return result
        except BaseException:
            self.ledger.rollback()
            raise


def reconcile(ledger, proof, signature, raw, voucher_sig, *, terminal, issuer, authority):
    """Triagem laboratorial de recibo. Registro de terminal é argumento confiável do servidor."""
    d = candidate(raw, voucher_sig, issuer)
    r = verified(proof, signature, terminal, RECEIPT, limit=16384)
    lease = verified(bytes.fromhex(r["lease"]), bytes.fromhex(r["lease_signature"]), authority, LEASE, limit=4096)
    if (r["v"] != 1 or r["permite_cobrar_offline"] is not False
            or r["terminal_sha256"] != public_hash(terminal) or lease["terminal_sha256"] != r["terminal_sha256"]
            or lease["voucher_sha256"] != digest(raw) or r["voucher_sha256"] != digest(raw)
            or (r["uso"], r["empresa"], r["uuid_local"], r["total_centavos"])
            != (d["uso"], d["empresa"], d["uuid_local"], d["liquido_centavos"])
            or any(type(r[k]) is not int for k in ("inicio_ms", "fim_ms"))
            or type(lease["server_ms"]) is not int
            or not milliseconds(d["inicio"]) <= lease["server_ms"] <= r["inicio_ms"]
            <= r["fim_ms"] < milliseconds(d["fim"])
            or r["fim_ms"] - r["inicio_ms"] > MAX_RTT_MS + 1):
        raise ValueError("Prova de triagem divergente.")
    ledger.execute("BEGIN IMMEDIATE")
    try:
        prev = ledger.execute("SELECT voucher,local,receipt,signature FROM receipts WHERE uso=?",
                              (d["uso"],)).fetchone()
        values = (digest(raw), d["uuid_local"], proof, signature)
        if prev and prev != values:
            raise ValueError("Recibo anterior divergente; análise manual.")
        if not prev:
            ledger.execute("INSERT INTO receipts VALUES (?,?,?,?,?)", (d["uso"], *values))
        ledger.commit()
    except BaseException:
        ledger.rollback()
        raise
    return {"estado": "pendente", "pagamento_comprovado": False, "permite_cobrar_offline": False}


def issue_lease(ledger, raw, voucher_sig, *, issuer, authority, terminal, nonce, wall_ms):
    """Laboratório do emissor central: uma cota, um terminal, um desafio.

    wall_ms vem do relógio do servidor confiável; terminal vem do cadastro,
    não da requisição do browser. A função não substitui a reserva PostgreSQL.
    """
    d = candidate(raw, voucher_sig, issuer)
    if (not isinstance(nonce, str) or len(nonce) != 64
            or any(c not in "0123456789abcdef" for c in nonce)
            or type(wall_ms) is not int
            or not milliseconds(d["inicio"]) <= wall_ms < milliseconds(d["fim"])):
        raise ValueError("Desafio ou horário inválido.")
    ledger.execute("CREATE TABLE IF NOT EXISTS leases (uso TEXT PRIMARY KEY, terminal TEXT NOT NULL,"
                   " voucher TEXT NOT NULL, nonce TEXT UNIQUE NOT NULL, lease BLOB NOT NULL, sig BLOB NOT NULL)")
    ledger.execute("BEGIN IMMEDIATE")
    try:
        data = (public_hash(terminal), digest(raw), nonce)
        prev = ledger.execute("SELECT terminal,voucher,nonce,lease,sig FROM leases WHERE uso=?",
                              (d["uso"],)).fetchone()
        if prev:
            if prev[:3] != data:
                raise ValueError("Cota já vinculada a outro desafio ou terminal.")
            result = prev[3:]
        else:
            lease = canonical({"v": 1, "nonce": nonce, "terminal_sha256": data[0],
                               "voucher_sha256": data[1], "server_ms": wall_ms})
            result = lease, authority.sign(LEASE + lease)
            ledger.execute("INSERT INTO leases VALUES (?,?,?,?,?,?)", (d["uso"], *data, *result))
        ledger.commit()
        return result
    except BaseException:
        ledger.rollback()
        raise
