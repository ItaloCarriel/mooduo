"""Ponte local entre o site institucional e o operador; nunca acessa a base do ERP."""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

RETENCAO = 30 * 86400
REABRIR = 7 * 86400
TOKEN = re.compile(r"[a-zA-Z0-9_-]{43}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS conversa (
  id TEXT PRIMARY KEY, empresa TEXT NOT NULL, sessao TEXT NOT NULL,
  aberta INTEGER NOT NULL, atualizada INTEGER NOT NULL, lida_ate INTEGER NOT NULL DEFAULT 0,
  UNIQUE (empresa, sessao)
);
CREATE INDEX IF NOT EXISTS chat_recentes ON conversa(empresa, atualizada DESC);
CREATE TABLE IF NOT EXISTS item (
  id INTEGER PRIMARY KEY AUTOINCREMENT, conversa TEXT NOT NULL REFERENCES conversa(id) ON DELETE CASCADE,
  lado TEXT NOT NULL CHECK (lado IN ('visitante','equipe')),
  corpo TEXT NOT NULL, instante INTEGER NOT NULL, chave TEXT NOT NULL, UNIQUE (conversa,lado,chave)
);
CREATE INDEX IF NOT EXISTS chat_itens ON item(conversa, id);
"""


class Limite(Exception):
    pass


def _id_env(nome):
    try:
        return str(uuid.UUID(os.environ[nome]))
    except (KeyError, ValueError):
        return None


def config():
    """Ativação explícita; volumes ERP e site devem apontar ao mesmo diretório local privado."""
    pasta = os.environ.get("MOODUO_CHAT_SITE_DIR")
    empresa = _id_env("MOODUO_CHAT_SITE_EMPRESA")
    if not pasta or not empresa or not Path(pasta).is_absolute():
        return None
    return Path(pasta) / "chat-institucional.sqlite3", empresa


def operador(empresa, usuario):
    cfg = config()
    destino = _id_env("MOODUO_CHAT_SITE_OPERADOR")
    return cfg if cfg and cfg[1] == str(empresa) and destino and destino == str(usuario) else None


@contextmanager
def _db(cfg):
    conn = sqlite3.connect(cfg[0], timeout=4)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        with conn:
            yield conn
    finally:
        conn.close()


def _hash(sessao):
    return hashlib.sha256(sessao.encode("ascii")).hexdigest()


def _itens(conn, cid):
    rows = conn.execute(
        "SELECT id,lado,corpo,instante FROM item WHERE conversa=? ORDER BY id DESC LIMIT 100", (cid,)
    ).fetchall()
    return [dict(row) for row in reversed(rows)]


def conversa_visitante(cfg, sessao):
    if not cfg[0].is_file():
        return []
    with _db(cfg) as conn:
        c = conn.execute("SELECT id FROM conversa WHERE empresa=? AND sessao=? AND atualizada>=?",
                         (cfg[1], _hash(sessao), int(time.time()) - REABRIR)).fetchone()
        return _itens(conn, c["id"]) if c else []


def conversar(cfg, sessao, texto, chave):
    agora = int(time.time())
    cfg[0].parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _db(cfg) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM conversa WHERE empresa=? AND atualizada<?", (cfg[1], agora - RETENCAO))
        h = _hash(sessao)
        c = conn.execute("SELECT id, atualizada FROM conversa WHERE empresa=? AND sessao=?", (cfg[1], h)).fetchone()
        if c and c["atualizada"] < agora - REABRIR:
            conn.execute("UPDATE conversa SET sessao=? WHERE id=?", (uuid.uuid4().hex, c["id"]))
            c = None
        if not c:
            # Limite persistente de novas conversas, mesmo após reiniciar o servidor.
            n = conn.execute("SELECT count(*) FROM conversa WHERE empresa=? AND aberta>=?",
                             (cfg[1], agora - 60)).fetchone()[0]
            if n >= 30:
                raise Limite
            cid = str(uuid.uuid4())
            conn.execute("INSERT INTO conversa(id,empresa,sessao,aberta,atualizada) VALUES (?,?,?,?,?)",
                         (cid, cfg[1], h, agora, agora))
        else:
            cid = c["id"]
        if not conn.execute("SELECT 1 FROM item WHERE conversa=? AND lado='visitante' AND chave=?",
                            (cid, chave)).fetchone():
            n = conn.execute("SELECT count(*) FROM item WHERE conversa=? AND lado='visitante' AND instante>=?",
                             (cid, agora - 60)).fetchone()[0]
            if n >= 10:
                raise Limite
            conn.execute("INSERT INTO item(conversa,lado,corpo,instante,chave) VALUES (?,'visitante',?,?,?)",
                         (cid, texto, agora, chave))
            conn.execute("UPDATE conversa SET atualizada=? WHERE id=?", (agora, cid))
        return _itens(conn, cid)


def recentes(cfg, busca=""):
    if not cfg or not cfg[0].is_file():
        return []
    q = busca.casefold().strip()[:120]
    with _db(cfg) as conn:
        rows = conn.execute("""
            SELECT c.id,c.atualizada,
              (SELECT corpo FROM item WHERE conversa=c.id ORDER BY id DESC LIMIT 1) AS previa,
              (SELECT count(*) FROM item WHERE conversa=c.id AND lado='visitante' AND id>c.lida_ate) AS nao_lidas
            FROM conversa c
            WHERE c.empresa=? AND c.atualizada>=?
            ORDER BY c.atualizada DESC,c.id LIMIT 100
        """, (cfg[1], int(time.time()) - RETENCAO)).fetchall()
        return [{**dict(row), "nome": rotulo(row["id"]), "previa": " ".join(row["previa"].split())[:120]}
                for row in rows if not q or q in rotulo(row["id"]).casefold() or q in row["previa"].casefold()][:40]


def rotulo(cid):
    return f"Visitante {str(cid)[:8].upper()}"


def operador_conversa(cfg, cid):
    if not cfg[0].is_file():
        return None
    with _db(cfg) as conn:
        c = conn.execute("SELECT atualizada FROM conversa WHERE empresa=? AND id=? AND atualizada>=?",
                         (cfg[1], cid, int(time.time()) - RETENCAO)).fetchone()
        if not c:
            return None
        itens = _itens(conn, cid)
        if itens:
            conn.execute("UPDATE conversa SET lida_ate=max(lida_ate,?) WHERE empresa=? AND id=?",
                         (itens[-1]["id"], cfg[1], cid))
        return {"id": cid, "nome": rotulo(cid), "itens": itens,
                "aberta": c["atualizada"] >= int(time.time()) - REABRIR}


def responder(cfg, cid, texto, chave):
    if not cfg[0].is_file():
        return False
    agora = int(time.time())
    with _db(cfg) as conn:
        conn.execute("BEGIN IMMEDIATE")
        c = conn.execute("SELECT 1 FROM conversa WHERE id=? AND empresa=? AND atualizada>=?",
                         (cid, cfg[1], agora - REABRIR)).fetchone()
        if not c:
            return False
        mudou = conn.execute(
            "INSERT INTO item(conversa,lado,corpo,instante,chave) VALUES (?,'equipe',?,?,?) "
            "ON CONFLICT(conversa,lado,chave) DO NOTHING", (cid, texto, agora, chave)
        ).rowcount
        if mudou:
            conn.execute("UPDATE conversa SET atualizada=? WHERE id=?", (agora, cid))
    return True
