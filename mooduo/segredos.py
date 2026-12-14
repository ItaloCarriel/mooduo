"""Segredos: nunca no envelope do relay (payload do outbox/central).

* **No sync:** segredos nunca entram no payload do outbox/relay (``limpar_payload``). O receptor também recusa
  payload com segredo (``payload_tem_segredo``). Campos de cadastro que são segredos ficam em ``CAMPOS_SEGREDO``.
"""

from __future__ import annotations

import logging
import re


log = logging.getLogger("mooduo.segredos")

# Campos de cadastro que são segredos (credencial ou senha) e por isso não viajam no evento de sync.
# Modelo -> campos. Cada classe repete a lista em ``_sync_segredos`` (um teste confere que são iguais).
CAMPOS_SEGREDO: dict[str, tuple[str, ...]] = {
    "core.parceiro": ("senha_venda_prazo",),            # senha de autorização da venda a prazo do cliente
    "svc.agendamento": ("token_confirmacao",),          # link de confirmação: quem tem o código confirma
    "svc.aprovacao": ("token",),                        # link de aprovação do orçamento
}
# Último recurso para uma chave de configuração sem definição (módulo que saiu): o nome denuncia o segredo.
_NOME_SECRETO = re.compile(r"senha|password|passwd|secret|segredo|token|csc|api[_-]?key|chave_gerador|webhook", re.I)


# ---------------------------------------------------------------------------
# Quais configurações são segredo
# ---------------------------------------------------------------------------
_chaves_cache: set[str] | None = None


def chaves_secretas() -> set[str]:
    """Chaves de configuração com ``type: secret`` nos settings.yaml de todos os módulos (instalados ou não)."""
    global _chaves_cache
    if _chaves_cache is None:
        from mooduo.addons.mooduo_settings import models as S
        from mooduo.config import settings as cfg

        defs = S.definitions(S.load_registry(cfg.addons_path))
        _chaves_cache = {k for k, d in defs.items() if d.type == "secret"}
    return _chaves_cache


def chave_e_segredo(chave: str) -> bool:
    if chave in chaves_secretas():
        return True
    try:
        from mooduo.addons.mooduo_settings import models as S

        S.definition(chave)
        return False                       # definida e não é secret (ex.: fiscal.nfce_id_csc)
    except Exception:  # noqa: BLE001 — sem definição: vale o nome
        return bool(_NOME_SECRETO.search(chave or ""))


# ---------------------------------------------------------------------------
# Sync: segredo nunca no payload
# ---------------------------------------------------------------------------
_EMBUTIDOS = {"svc.aprovacao": "aprovacao_ids"}   # linha embutida -> campo one2many no evento do pai (svc.ordem)
TIPOS_COM_EMBUTIDO = ("svc.ordem",)   # linha embutida -> campo one2many no evento do pai (svc.ordem)


def _tipos_no_payload(aggregate_type: str) -> list[str]:
    """Tipos cujos campos secretos podem estar no payload deste agregado (ele mesmo e as linhas embutidas dele)."""
    tipos = [aggregate_type]
    for linha, campo in _EMBUTIDOS.items():
        if aggregate_type == "svc.ordem":
            tipos.append(linha)
    return tipos


def _limpar_no(obj, campos: set[str]) -> tuple[object, int]:
    """Tira ``campos`` de dicts, inclusive dentro de listas (linhas embutidas). Devolve (cópia, quantos tinham valor)."""
    n = 0
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in campos:
                n += 1 if v not in (None, "") else 0
                continue
            v2, m = _limpar_no(v, campos)
            n += m
            out[k] = v2
        return out, n
    if isinstance(obj, list):
        lst = []
        for v in obj:
            v2, m = _limpar_no(v, campos)
            n += m
            lst.append(v2)
        return lst, n
    return obj, 0


def limpar_payload(aggregate_type: str, payload: dict) -> tuple[dict, int]:
    """Cópia do payload sem segredos e quantos campos com valor saíram. Em configuração secreta, ``value`` sai e entra
    ``valor_protegido: true`` (o outro lado sabe que existe valor e que ele não viaja)."""
    if aggregate_type == "settings.value":
        out = dict(payload)
        n = 0
        if chave_e_segredo(str(out.get("key") or "")):
            n = 1 if out.get("value") not in (None, "") else 0
            out.pop("value", None)
            out["valor_protegido"] = True
        return out, n
    campos = {c for tp in _tipos_no_payload(aggregate_type) for c in CAMPOS_SEGREDO.get(tp, ())}
    if not campos or not isinstance(payload, dict):
        return payload, 0
    return _limpar_no(payload, campos)


def payload_tem_segredo(aggregate_type: str, payload: dict) -> bool:
    """Para o receptor: o payload traz um segredo (em claro ou cifrado) que não devia ter saído do nó?"""
    if not isinstance(payload, dict):
        return False
    if aggregate_type == "settings.value":
        return "value" in payload and payload.get("value") not in (None, "") and chave_e_segredo(str(payload.get("key") or ""))
    return limpar_payload(aggregate_type, payload)[1] > 0


# ---------------------------------------------------------------------------
# Migração (idempotente; roda em ``python -m mooduo migrate``, a cada subida)
# ---------------------------------------------------------------------------
def _liberar_empresas(conn) -> None:
    conn.execute("SELECT set_config('mooduo.allowed_company_ids', coalesce((SELECT '{' || string_agg(id::text, ',') "
                 "|| '}' FROM core_company), '{}'), true)")


def garantir(conn) -> dict:
    """Limpa segredos do outbox/inbox do nó (eventos gravados antes desta versão).

    Devolve só contagens (nunca valores). **Nunca levanta erro**: roda na subida do servidor e nada pode impedir o
    sistema de subir nem a venda (rev 2.8). Falha vira log.
    """
    try:
        with conn.transaction():
            return _garantir(conn)
    except Exception as exc:  # noqa: BLE001 — nunca derrubar a subida
        log.error("segredos: a limpeza do outbox/inbox não terminou (%s); o sistema segue", type(exc).__name__)
        return {"erro": type(exc).__name__}


def _garantir(conn) -> dict:
    import hashlib

    from psycopg.types.json import Jsonb

    from mooduo.addons.mooduo_sync.models import canonical_json

    res = {"outbox_limpos": 0, "outbox_por_status": {}, "inbox_limpos": 0}
    antes = conn.execute("SELECT current_setting('mooduo.allowed_company_ids', true)").fetchone()[0]
    with conn.transaction():
        _liberar_empresas(conn)
        try:
            with conn.transaction():
                tipos = ["settings.value", *CAMPOS_SEGREDO, *TIPOS_COM_EMBUTIDO]
                for seq, tipo, payload, status in conn.execute(
                        "SELECT seq, aggregate_type, payload, status FROM sync_outbox WHERE aggregate_type = ANY(%s)",
                        (tipos,)).fetchall():
                    novo, n = limpar_payload(tipo, payload)
                    if n:
                        conn.execute("UPDATE sync_outbox SET payload = %s, payload_sha256 = %s WHERE seq = %s",
                                     (Jsonb(novo), hashlib.sha256(canonical_json(novo).encode()).digest(), seq))
                        res["outbox_limpos"] += 1
                        res["outbox_por_status"][status] = res["outbox_por_status"].get(status, 0) + 1
                for eid, tipo, payload in conn.execute(
                        "SELECT event_id, split_part(event_type, '.', 1) || '.' || split_part(event_type, '.', 2), payload "
                        "FROM sync_inbox").fetchall():
                    novo, n = limpar_payload(tipo, payload)
                    if n:
                        conn.execute("UPDATE sync_inbox SET payload = %s WHERE event_id = %s", (Jsonb(novo), eid))
                        res["inbox_limpos"] += 1
        except Exception:  # noqa: BLE001 — mooduo_sync não instalado neste banco
            log.debug("outbox/inbox indisponíveis para limpar", exc_info=True)
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", (antes or "",))   # devolve o que a sessão tinha
    if res["outbox_limpos"] or res["inbox_limpos"]:
        log.warning("segredos: %s evento(s) do outbox e %s do inbox sem segredo (contagens)",
                    res["outbox_limpos"], res["inbox_limpos"])
    return res
