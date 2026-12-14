"""Webhook da WhatsApp Cloud API: verificação (GET) e eventos (POST).

* GET: a Meta manda ``hub.mode=subscribe``, ``hub.verify_token`` e ``hub.challenge``. Se o token bate com
  ``MOODUO_WA_VERIFY_TOKEN`` (variável de ambiente da central), devolvemos o challenge.
* POST: confere ``X-Hub-Signature-256`` = ``sha256=`` + HMAC-SHA256 do **corpo bruto** com ``MOODUO_WA_APP_SECRET``,
  com ``hmac.compare_digest``. Assinatura ausente ou errada → 403 e nada gravado.
* Válido: grava o bruto em ``wa_evento_entrada``, processa e responde 200 depois de gravar.
* A empresa sai do ``metadata.phone_number_id`` do evento, procurado em ``servicos.wa_phone_number_id`` de cada empresa
  (cada consulta dentro do contexto RLS daquela empresa). Número desconhecido, ou repetido em mais de uma empresa, vai para a quarentena
  (`wa_evento_quarentena`, sem acesso pelas empresas) e para o log: nunca é descartado em silêncio e nunca entra no fio de outra empresa.

Só a central atende o webhook (``MOODUO_WA_CENTRAL=1``); fora dela responde 404.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import logging
import os

from mooduo import clock
from mooduo.uuid7 import uuid7

from .cloud_api import normalizar_numero
from .credenciais import instalar_ganchos
from .envio_wa import modulo_instalado, telefone_proprio

instalar_ganchos()  # tela de Configurações grava/lê o token em wa_credencial

log = logging.getLogger("mooduo.whatsapp.webhook")

# Ordem dos estados de entrega: um evento atrasado não faz o estado voltar.
ORDEM_ENTREGA = {"sent": 1, "delivered": 2, "read": 3}


def _segredo_app() -> str:
    return (os.getenv("MOODUO_WA_APP_SECRET") or "").strip()


def _token_verificacao() -> str:
    return (os.getenv("MOODUO_WA_VERIFY_TOKEN") or "").strip()


def verificar_assinatura(corpo: bytes, cabecalho: str | None) -> bool:
    segredo = _segredo_app()
    if not segredo or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo.encode("utf-8"), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecalho[len("sha256="):].strip().lower())


def verificar_get(modo: str | None, token: str | None, challenge: str | None) -> str | None:
    esperado = _token_verificacao()
    if modo == "subscribe" and esperado and token and hmac.compare_digest(esperado.encode(), token.encode()):
        return challenge or ""
    return None


# ------------------------------------------------------------------ empresa pelo número
def empresas_do_numero(phone_number_id: str) -> list:
    """Somente configuração explícita de empresa ativa; filial não herda ID de recebimento."""
    from mooduo import db
    from ..mooduo_settings.models import get_value

    if not phone_number_id:
        return []
    with db.init_pool().connection() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM core_company WHERE ativo").fetchall()]
    achadas = []
    for cid in ids:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            if telefone_proprio(env) == str(phone_number_id).strip():
                achadas.append(cid)
    return achadas


def _gravar_evento(env, company_id, phone_number_id, tipo, chave, bruto) -> bool:
    """Grava o evento. Devolve False se já existia (idempotência pela chave)."""
    row = env.conn.execute(
        """INSERT INTO wa_evento_entrada (id, company_id, phone_number_id, tipo, chave, bruto, recebido_em)
           VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
           ON CONFLICT (chave) WHERE chave IS NOT NULL DO NOTHING
           RETURNING id""",
        (uuid7(), company_id, phone_number_id, tipo, chave, json.dumps(bruto, ensure_ascii=False), clock.now())).fetchone()
    return bool(row)


def _fim(env, chave, resultado) -> None:
    if chave:
        env.conn.execute("UPDATE wa_evento_entrada SET processado_em = %s, resultado = %s WHERE chave = %s",
                         (clock.now(), (resultado or "")[:300], chave))


def _marcar_sistema(conn) -> None:
    """Libera a quarentena só nesta transação (política RLS wa_evento_quarentena_sistema)."""
    conn.execute("SELECT set_config('mooduo.wa_sistema', '1', true)")


def _gravar_quarentena(conn, phone_number_id, tipo, chave, bruto, motivo) -> bool:
    """Grava na quarentena (sem acesso pelas empresas). False se já existia (idempotência pela chave)."""
    row = conn.execute(
        """INSERT INTO wa_evento_quarentena (id, phone_number_id, tipo, chave, motivo, bruto, recebido_em,
                                             processado_em, resultado)
           VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
           ON CONFLICT (chave) WHERE chave IS NOT NULL DO NOTHING
           RETURNING id""",
        (uuid7(), phone_number_id or None, tipo, chave, motivo, json.dumps(bruto, ensure_ascii=False), clock.now(),
         clock.now(), motivo)).fetchone()
    return bool(row)


def _quando(ts) -> dt.datetime:
    try:
        return dt.datetime.fromtimestamp(int(ts), tz=dt.timezone.utc)
    except (TypeError, ValueError, OSError):
        return clock.now()


# ------------------------------------------------------------------ status de entrega
def aplicar_status(env, st: dict) -> str:
    wamid = st.get("id")
    estado = st.get("status")
    if not wamid or estado not in ("sent", "delivered", "read", "failed"):
        return "status ignorado"
    row = env.conn.execute("SELECT id, entrega_estado FROM svc_notificacao WHERE company_id = %s AND wa_mensagem_id = %s",
                           (env.company_id, wamid)).fetchone()
    if not row:
        return "mensagem não encontrada nesta empresa"
    nid, atual = row
    quando = _quando(st.get("timestamp"))
    if estado == "failed":
        erros = st.get("errors") or []
        e = erros[0] if erros else {}
        detalhe = " ".join(str(x) for x in (e.get("code"), e.get("title"),
                                             (e.get("error_data") or {}).get("details")) if x)[:300]
        if atual in ("delivered", "read"):
            return "falha ignorada: já entregue"
        env.conn.execute("UPDATE svc_notificacao SET entrega_estado = 'failed', entrega_em = %s, entrega_erro = %s"
                         " WHERE id = %s", (quando, detalhe or "falha na entrega", nid))
        return "failed"
    if atual == "failed" or ORDEM_ENTREGA.get(estado, 0) > ORDEM_ENTREGA.get(atual or "", 0):
        env.conn.execute("UPDATE svc_notificacao SET entrega_estado = %s, entrega_em = %s WHERE id = %s",
                         (estado, quando, nid))
        return estado
    return "repetido ou atrasado"


# ------------------------------------------------------------------ mensagem do cliente
def registrar_entrada(env, msg: dict) -> str:
    numero_bruto = msg.get("from") or ""
    try:
        numero = normalizar_numero(numero_bruto)
    except Exception:  # noqa: BLE001
        numero = "".join(ch for ch in numero_bruto if ch.isdigit())
    if not numero:
        return "entrada sem número"
    quando = _quando(msg.get("timestamp"))
    env.conn.execute(
        """INSERT INTO wa_janela (id, company_id, numero, ultima_entrada_em) VALUES (%s, %s, %s, %s)
           ON CONFLICT (company_id, numero) DO UPDATE
             SET ultima_entrada_em = GREATEST(wa_janela.ultima_entrada_em, EXCLUDED.ultima_entrada_em)""",
        (uuid7(), env.company_id, numero, quando))
    return "entrada registrada"


def aplicar_modelo(env, valor: dict) -> str:
    nome = valor.get("message_template_name")
    evento = (valor.get("event") or "").upper()
    idioma = valor.get("message_template_language")
    if not nome or evento not in ("APPROVED", "REJECTED", "PAUSED", "DISABLED", "PENDING", "IN_APPEAL", "FLAGGED"):
        return "modelo ignorado"
    status = evento if evento in ("APPROVED", "REJECTED", "PAUSED", "DISABLED") else "PENDENTE"
    n = env.conn.execute(
        "UPDATE wa_modelo SET status_meta = %s, atualizado_em = %s WHERE company_id = %s AND nome_meta = %s"
        " AND (%s::text IS NULL OR idioma = %s)",
        (status, clock.now(), env.company_id, nome, idioma, idioma)).rowcount
    return f"modelo {status} ({n})"


# ------------------------------------------------------------------ processamento
def _itens(payload: dict):
    """Percorre entry[].changes[] e devolve (campo, valor)."""
    for entrada in payload.get("entry") or []:
        for mud in entrada.get("changes") or []:
            yield mud.get("field") or "", mud.get("value") or {}


def _vincular_chat(env, phone_number_id, item):
    from . import chat_ponte

    try:
        with env.conn.transaction():
            chat_ponte.vincular_entrada(env, phone_number_id, item)
    except Exception:  # noqa: BLE001 - o savepoint preserva o evento autenticado e seus dados
        log.exception("webhook whatsapp: falha na ponte do Chat (evento preservado)")


def processar(payload: dict, resolver=empresas_do_numero) -> dict:
    """Grava e processa os eventos do payload já autenticado. Devolve contagem por resultado."""
    from mooduo import db

    resumo = {"gravados": 0, "repetidos": 0, "sem_empresa": 0}
    for campo, valor in _itens(payload):
        phone_number_id = str(((valor.get("metadata") or {}).get("phone_number_id")) or "")
        empresas = resolver(phone_number_id) if phone_number_id else []
        partes: list[tuple[str, str | None, dict]] = []
        for st in valor.get("statuses") or []:
            partes.append(("status", f"status:{st.get('id')}:{st.get('status')}", st))
        for msg in valor.get("messages") or []:
            partes.append(("mensagem", f"mensagem:{msg.get('id')}", msg))
        if campo == "message_template_status_update":
            partes.append(("modelo", f"modelo:{valor.get('message_template_id')}:{valor.get('event')}", valor))
        if not partes:
            partes.append(("outro", None, valor))

        if len(empresas) != 1:
            motivo = "número desconhecido" if not empresas else "número em mais de uma empresa"
            with db.init_pool().connection() as conn:
                with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]) as env:
                    _marcar_sistema(env.conn)
                    for tipo, chave, item in partes:
                        chave_sem = f"{chave}:sem_empresa:{phone_number_id}" if chave else None
                        novo = _gravar_quarentena(env.conn, phone_number_id, tipo, chave_sem,
                                                  {"campo": campo, "item": item}, motivo)
                        resumo["gravados" if novo else "repetidos"] += 1
            resumo["sem_empresa"] += len(partes)
            log.warning("webhook whatsapp: %s (phone_number_id=%s); evento guardado na quarentena", motivo,
                        phone_number_id or "-",
                        extra={"evento": "wa_webhook_quarentena", "motivo": motivo,
                               "phone_number_id": phone_number_id or None, "itens": len(partes)})
            continue

        cid = empresas[0]
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            for tipo, chave, item in partes:
                novo = _gravar_evento(env, cid, phone_number_id, tipo, chave, {"campo": campo, "item": item})
                if not novo:
                    if tipo == "mensagem":
                        _vincular_chat(env, phone_number_id, item)
                    resumo["repetidos"] += 1
                    continue
                resumo["gravados"] += 1
                try:
                    if tipo == "status":
                        r = aplicar_status(env, item)
                    elif tipo == "mensagem":
                        r = registrar_entrada(env, item)
                        _vincular_chat(env, phone_number_id, item)
                    elif tipo == "modelo":
                        r = aplicar_modelo(env, item)
                    else:
                        r = "guardado"
                except Exception as exc:  # noqa: BLE001 — o bruto já está gravado; a Meta não precisa reenviar
                    log.exception("webhook whatsapp: falha ao processar evento %s", tipo)
                    r = f"erro: {exc}"[:300]
                _fim(env, chave, r)
    return resumo


def instalado(conn) -> bool:
    return modulo_instalado(conn)
