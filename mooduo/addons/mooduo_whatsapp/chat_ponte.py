"""Chat bridge for authenticated events, not a sending or credential transport."""
from __future__ import annotations

import datetime as dt
import os
import re
from uuid import UUID

from mooduo import clock
from mooduo.uuid7 import uuid7
from psycopg.rows import dict_row

from ..mooduo_core import segmentos
from .envio_wa import JANELA, modulo_instalado, telefone_proprio

TIPOS_MIDIA = {"image": "Imagem", "video": "Vídeo", "audio": "Áudio", "document": "Documento", "sticker": "Figurinha"}


def disponivel(env):
    return bool(
        env.company_id and modulo_instalado(env.conn)
        and "mooduo_whatsapp" not in segmentos.desligados(env.conn, env.company_id)
        and env.conn.execute("SELECT to_regclass('wa_chat_conversa') IS NOT NULL").fetchone()[0]
    )


def pode_ver(env, ctx):
    # Same explicit admin scope as the official Meta administrative message history.
    return bool(ctx["user"].get("is_admin") and env.user_id and disponivel(env))


def vincular_entrada(env, phone: str, item: dict) -> bool:
    """Called only after signature and unique phone-to-tenant resolution by webhook."""
    if env.user_id is not None or not disponivel(env):
        return False
    numero = item.get("from")
    wamid = item.get("id")
    if not isinstance(wamid, str) or not 1 <= len(wamid) <= 512 or not isinstance(numero, str):
        return False
    if not re.fullmatch(r"[0-9]{7,15}", numero) or not re.fullmatch(r"[0-9]{1,40}", phone):
        return False
    # Only explicit inbound types. Echoes/status callbacks do not open a conversation.
    tipo = item.get("type")
    if tipo not in ("text", *TIPOS_MIDIA):
        return False
    conteudo = item.get(tipo)
    if not isinstance(conteudo, dict):
        return False
    texto = conteudo.get("body" if tipo == "text" else "caption")
    texto = texto[:4096] if isinstance(texto, str) else ""
    media_id = conteudo.get("id") if tipo in TIPOS_MIDIA else None
    media_id = media_id if isinstance(media_id, str) and re.fullmatch(r"[0-9]{1,50}", media_id) else None
    media_nome = conteudo.get("filename")
    media_nome = media_nome[:160] if media_id and isinstance(media_nome, str) else None
    if not texto.strip() and not media_id:
        return False
    agora = clock.now()
    try:
        quando = dt.datetime.fromtimestamp(int(item.get("timestamp")), dt.UTC)
    except (ValueError, TypeError, OSError, OverflowError):
        # No trusted timestamp: show the inbound item but do not open a free-text window.
        quando = None
    if quando and quando > agora + dt.timedelta(minutes=2):
        quando = None
    cid = env.company_id
    conv = env.conn.execute(
        """INSERT INTO wa_chat_conversa (id,company_id,phone_number_id,contato)
           VALUES (%s,%s,%s,%s)
           ON CONFLICT (company_id,phone_number_id,contato) DO UPDATE SET contato=EXCLUDED.contato
           RETURNING id""", (uuid7(), cid, phone, numero),
    ).fetchone()[0]
    item_id = env.conn.execute(
        """INSERT INTO wa_chat_item (id,company_id,conversa_id,direcao,chave,corpo,media_tipo,media_id,media_nome,criada_em)
           VALUES (%s,%s,%s,'entrada',%s,%s,%s,%s,%s,%s)
           ON CONFLICT (company_id,conversa_id,direcao,chave) DO NOTHING RETURNING id""",
        (uuid7(), cid, conv, wamid, texto, TIPOS_MIDIA.get(tipo), media_id, media_nome, quando or agora),
    ).fetchone()
    if item_id and quando:
        env.conn.execute(
            """UPDATE wa_chat_conversa SET ultima_entrada_em=GREATEST(ultima_entrada_em,%s)
               WHERE company_id=%s AND id=%s""", (min(quando, agora), cid, conv),
        )
    return bool(item_id)


def recentes(env, ctx, q=""):
    if not pode_ver(env, ctx):
        return []
    q = "".join(c for c in q if c.isdecimal()) if re.fullmatch(r"[+() 0-9-]+", q or "") else (q or "")[:80]
    rows = env.conn.execute(
        """SELECT c.id,c.contato,m.corpo,m.media_tipo,m.criada_em
           FROM wa_chat_conversa c JOIN LATERAL (
               SELECT corpo,media_tipo,criada_em FROM wa_chat_item m
                WHERE m.company_id=c.company_id AND m.conversa_id=c.id AND direcao='entrada'
                ORDER BY criada_em DESC,id DESC LIMIT 1
           ) m ON true
           WHERE c.company_id=%s AND strpos(c.contato,%s)>0
           ORDER BY m.criada_em DESC,c.id LIMIT 40""", (env.company_id, q),
    ).fetchall()
    return [{"id": str(rid), "nome": "+" + numero, "tipo": "direto", "externo": "whatsapp",
             "previa": " ".join(corpo.split())[:120] or midia or "", "quando": quando.isoformat(),
             "nao_lidas": 0} for rid, numero, corpo, midia, quando in rows]


def ficha(env, ctx, conversa: UUID):
    if not pode_ver(env, ctx):
        return None
    with env.conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            """SELECT id,phone_number_id,contato,ultima_entrada_em FROM wa_chat_conversa
                WHERE company_id=%s AND id=%s""", (env.company_id, conversa),
        ).fetchone()


def mensagens(env, conversa: UUID):
    with env.conn.cursor(row_factory=dict_row) as cur:
        return list(reversed(cur.execute(
            """SELECT direcao,corpo,media_tipo,media_nome,criada_em,envio_estado FROM wa_chat_item
               WHERE company_id=%s AND conversa_id=%s
               ORDER BY criada_em DESC,id DESC LIMIT 100""", (env.company_id, conversa),
        ).fetchall()))


def erro_resposta(env, ficha):
    if telefone_proprio(env) != ficha["phone_number_id"]:
        return "A conta que recebeu esta conversa não é mais a conta ativa. Não é seguro responder por outro número."
    quando = ficha["ultima_entrada_em"]
    if not quando or not dt.timedelta(0) <= clock.now() - quando < JANELA:
        return "A janela de 24 horas está fechada. A Meta exige um modelo aprovado para a mesma conta."
    return None


def salvar_rascunho(env, ctx, conversa: UUID, chave: UUID, corpo: str):
    registro = ficha(env, ctx, conversa)
    if not registro:
        return False, "Conversa indisponível."
    if not corpo.strip() or len(corpo) > 4096:
        return False, "Informe uma resposta de até 4096 caracteres."
    erro = erro_resposta(env, registro)
    if erro:
        return False, erro
    env.conn.execute(
        """INSERT INTO wa_chat_item (id,company_id,conversa_id,direcao,chave,corpo,autor,criada_em)
           VALUES (%s,%s,%s,'rascunho',%s,%s,%s,%s)
           ON CONFLICT (company_id,conversa_id,direcao,chave) DO NOTHING""",
        (uuid7(), env.company_id, conversa, str(chave), corpo.strip(), env.user_id, clock.now()),
    )
    return True, None


def simular_resposta(env, ctx, conversa: UUID, chave: UUID, corpo: str):
    """Teste explícito da resposta pelo mesmo número, sem sequer ler o token."""
    from . import cloud_api as CA

    if not simulacao_ligada():
        return False, "Simulação indisponível."
    registro = ficha(env, ctx, conversa)
    if not registro:
        return False, "Conversa indisponível."
    if not corpo.strip() or len(corpo) > 4096:
        return False, "Informe uma resposta de até 4096 caracteres."
    erro = erro_resposta(env, registro)
    if erro:
        return False, erro
    novo = env.conn.execute(
        """INSERT INTO wa_chat_item (id,company_id,conversa_id,direcao,chave,corpo,autor,criada_em)
           VALUES (%s,%s,%s,'simulada',%s,%s,%s,%s)
           ON CONFLICT (company_id,conversa_id,direcao,chave) DO NOTHING RETURNING id""",
        (uuid7(), env.company_id, conversa, str(chave), corpo.strip(), env.user_id, clock.now()),
    ).fetchone()
    if novo:
        payload = CA.montar_texto(registro["contato"], corpo.strip())
        res = CA.simular_envio(registro["phone_number_id"], payload)
        env.conn.execute("UPDATE wa_chat_item SET mensagem_externa_id=%s WHERE company_id=%s AND id=%s",
                         (res["id"], env.company_id, novo[0]))
    return True, None


def simulacao_ligada() -> bool:
    from . import cloud_api as CA

    return CA.eh_central() and not CA.envio_real() and os.getenv("MOODUO_WA_CHAT_SIMULACAO") == "1"
