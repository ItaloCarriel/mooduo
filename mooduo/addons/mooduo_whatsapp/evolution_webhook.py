"""Webhook da Evolution API: eventos da instância de cada empresa.

A empresa sai do nome da instância (``servicos.wa_instancia``), que precisa ser único entre as
empresas ativas; instância desconhecida ou repetida vai para a quarentena, nunca para outra
empresa. A autenticidade vem do cabeçalho ``x-mooduo-segredo``, configurado no webhook da
instância com a própria chave da Evolution da empresa (guardada cifrada) e conferido com
``hmac.compare_digest``. Sem segredo válido, nada é gravado.

Mensagem recebida (``messages.upsert``) abre/atualiza a janela de 24 h (``wa_janela``) e fica
registrada em ``wa_evento_entrada``; eco do próprio aparelho (``fromMe``) e grupo são ignorados.
Só a central atende (``MOODUO_WA_CENTRAL=1``), como o webhook da Meta.
"""

from __future__ import annotations

import hmac
import json
import logging
import re

from mooduo import clock
from mooduo.uuid7 import uuid7

from . import credenciais as CR
from .envio_wa import _cfg
from .webhook import _fim, _gravar_evento, _gravar_quarentena, _marcar_sistema

log = logging.getLogger("mooduo.whatsapp.evolution_webhook")


def empresas_da_instancia(instancia: str) -> list:
    from mooduo import db

    if not instancia:
        return []
    with db.init_pool().connection() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM core_company WHERE ativo").fetchall()]
    achadas = []
    for cid in ids:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            if str(_cfg(env, "wa_instancia") or "").strip() == instancia:
                achadas.append(cid)
    return achadas


def _numero_do_jid(jid: str) -> str | None:
    """``5569988887777@s.whatsapp.net`` → ``5569988887777``. Grupo (``@g.us``) e outros → None."""
    m = re.fullmatch(r"([0-9]{7,15})@s\.whatsapp\.net", jid or "")
    return m.group(1) if m else None


def _texto_da_mensagem(dados: dict) -> str:
    msg = dados.get("message") if isinstance(dados.get("message"), dict) else {}
    for campo in ("conversation",):
        if isinstance(msg.get(campo), str):
            return msg[campo]
    ext = msg.get("extendedTextMessage") if isinstance(msg.get("extendedTextMessage"), dict) else {}
    return ext.get("text") if isinstance(ext.get("text"), str) else ""


def processar(payload: dict, segredo: str | None, resolver=empresas_da_instancia) -> dict:
    """Processa um evento da Evolution. Devolve resumo; ``autorizado=False`` = segredo inválido."""
    from mooduo import db

    instancia = str(payload.get("instance") or "").strip()
    evento = str(payload.get("event") or "").strip().lower().replace("_", ".")
    dados = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    empresas = resolver(instancia)
    if len(empresas) != 1:
        motivo = "instância Evolution desconhecida" if not empresas else "instância Evolution em mais de uma empresa"
        with db.init_pool().connection() as conn:
            with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]):
                _marcar_sistema(conn)
                _gravar_quarentena(conn, None, "outro", f"evolution:{instancia}:{uuid7()}", payload, motivo)
        log.warning("webhook evolution: %s (%s)", motivo, instancia or "?")
        return {"autorizado": True, "quarentena": 1}
    cid = empresas[0]
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        chave = CR.evolution_chave(env) or ""
        if not chave or not segredo or not hmac.compare_digest(chave.encode(), segredo.encode()):
            log.warning("webhook evolution: segredo ausente ou inválido; nada gravado")
            return {"autorizado": False}
        if evento != "messages.upsert":
            chave_ev = f"evolution:{instancia}:{evento}:{uuid7()}"
            _gravar_evento(env, cid, None, "outro", chave_ev, payload)
            _fim(env, chave_ev, f"evento {evento or '?'} registrado")
            return {"autorizado": True, "registrados": 1}
        chave_msg = dados.get("key") if isinstance(dados.get("key"), dict) else {}
        if chave_msg.get("fromMe"):
            return {"autorizado": True, "ignorados": 1}
        numero = _numero_do_jid(str(chave_msg.get("remoteJid") or ""))
        msg_id = str(chave_msg.get("id") or "")
        if not numero or not msg_id:
            return {"autorizado": True, "ignorados": 1}
        chave_ev = f"evolution:{instancia}:{msg_id}"
        if not _gravar_evento(env, cid, None, "mensagem", chave_ev, payload):
            return {"autorizado": True, "repetidos": 1}
        env.conn.execute(
            """INSERT INTO wa_janela (id, company_id, numero, ultima_entrada_em) VALUES (%s, %s, %s, %s)
               ON CONFLICT (company_id, numero) DO UPDATE SET ultima_entrada_em = EXCLUDED.ultima_entrada_em""",
            (uuid7(), cid, numero, clock.now()))
        _fim(env, chave_ev, f"mensagem de {numero}: {_texto_da_mensagem(dados)[:120]}")
        return {"autorizado": True, "mensagens": 1}
