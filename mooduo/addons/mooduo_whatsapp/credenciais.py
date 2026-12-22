"""Credenciais do WhatsApp fora de settings_value (revisão do PR #222, B1).

* Token de acesso da Cloud API: ``wa_credencial`` (uma linha por empresa), cifrado.
* Chave da Evolution API (``servicos.wa_chave``): ``wa_credencial_arquivo``, cifrada. Nasceu como arquivo da
  chave antiga e voltou a ser a chave ativa quando a Evolution virou opção do módulo (22/12/2026).
* Cifra: a mesma do mooduo_email (``mooduo_email/cripto.py``, Fernet com chave derivada de MOODUO_SECRET_KEY).
  Nenhuma criptografia nova. O ``kid`` diz qual derivação foi usada.
* As duas tabelas não têm modelo que publique: a sincronização só publica pelo ORM (``_sync_publish``), então elas
  não entram na ``sync_outbox``.
* ``servicos.wa_token`` e ``servicos.wa_chave`` continuam aparecendo em Configurações, mas o valor gravado nelas em
  settings_value é esvaziado. A tela mostra "definido"/"não definido" pelo que está nas tabelas novas (o valor nunca
  volta ao navegador). A sincronização também pula essas duas chaves (mooduo_sync/models.py).
"""

from __future__ import annotations

import logging

from mooduo.uuid7 import uuid7

log = logging.getLogger("mooduo.whatsapp.credenciais")

CHAVE_TOKEN = "servicos.wa_token"
CHAVE_EVOLUTION = "servicos.wa_chave"
CHAVES_FORA_DA_SYNC = frozenset({CHAVE_TOKEN, CHAVE_EVOLUTION})
KID = "mooduo-email-smtp:sha256(MOODUO_SECRET_KEY)"


def cifrar(texto: str) -> str:
    from ..mooduo_email import cripto

    return cripto.cifrar(texto)


def decifrar(valor: str) -> str:
    from ..mooduo_email import cripto

    return cripto.decifrar(valor)


def _tabela_existe(conn, nome: str) -> bool:
    return bool(conn.execute("SELECT to_regclass(%s)", (nome,)).fetchone()[0])


def disponivel(conn) -> bool:
    """As tabelas novas existem (migração 0002 aplicada)?"""
    return _tabela_existe(conn, "wa_credencial")


# ------------------------------------------------------------------ token da Cloud API
def token(env) -> str | None:
    """Token em claro da empresa ativa, ou None. Uso interno do envio; nunca vai para tela ou log."""
    if not env.company_id or not disponivel(env.conn):
        return None
    row = env.conn.execute("SELECT token_enc FROM wa_credencial WHERE company_id = %s", (env.company_id,)).fetchone()
    if not row or not row[0]:
        return None
    try:
        return decifrar(row[0])
    except Exception:  # noqa: BLE001 — chave do servidor mudou: trata como não configurado, sem expor nada
        log.warning("whatsapp: token guardado não pôde ser aberto (a chave de segurança do servidor mudou?)")
        return None


def token_definido(env, company_id=None) -> bool:
    cid = company_id or env.company_id
    if not cid or not disponivel(env.conn):
        return False
    row = env.conn.execute("SELECT 1 FROM wa_credencial WHERE company_id = %s AND coalesce(token_enc, '') <> ''",
                           (cid,)).fetchone()
    return bool(row)


def gravar_token(env, valor: str | None, company_id=None) -> None:
    """Grava (cifrado) ou apaga (valor None) o token da empresa. Atualiza também os IDs não secretos, se houver."""
    cid = company_id or env.company_id
    if not cid:
        raise ValueError("token do WhatsApp precisa de uma empresa")
    enc = cifrar(valor) if valor else None
    env.conn.execute(
        """INSERT INTO wa_credencial (id, company_id, token_enc, kid, criado_em, atualizado_em)
           VALUES (%s, %s, %s, %s, now(), now())
           ON CONFLICT (company_id) DO UPDATE
             SET token_enc = EXCLUDED.token_enc, kid = EXCLUDED.kid, atualizado_em = now()""",
        (uuid7(), cid, enc, KID if enc else None))


def sincronizar_ids(env, company_id=None) -> None:
    """Copia phone_number_id e waba_id (não são segredos) de settings para wa_credencial, se a linha existir."""
    cid = company_id or env.company_id
    if not cid or not disponivel(env.conn):
        return
    env.conn.execute(
        """UPDATE wa_credencial c SET
             phone_number_id = (SELECT value #>> '{}' FROM settings_value s
                                 WHERE s.company_id = c.company_id AND s.key = 'servicos.wa_phone_number_id'
                                   AND s.deleted_at IS NULL),
             waba_id = (SELECT value #>> '{}' FROM settings_value s
                         WHERE s.company_id = c.company_id AND s.key = 'servicos.wa_waba_id' AND s.deleted_at IS NULL),
             atualizado_em = now()
           WHERE c.company_id = %s""", (cid,))


# ------------------------------------------------------------------ arquivo da chave da Evolution
def evolution_arquivada(env, company_id=None) -> bool:
    cid = company_id or env.company_id
    if not cid or not _tabela_existe(env.conn, "wa_credencial_arquivo"):
        return False
    return bool(env.conn.execute("SELECT 1 FROM wa_credencial_arquivo WHERE company_id = %s AND origem = %s",
                                 (cid, CHAVE_EVOLUTION)).fetchone())


def evolution_chave(env, company_id=None) -> str | None:
    """Chave da Evolution em claro da empresa ativa, ou None. Uso interno; nunca vai para tela ou log."""
    cid = company_id or env.company_id
    if not cid or not _tabela_existe(env.conn, "wa_credencial_arquivo"):
        return None
    row = env.conn.execute(
        "SELECT valor_enc FROM wa_credencial_arquivo WHERE company_id = %s AND origem = %s",
        (cid, CHAVE_EVOLUTION)).fetchone()
    if not row or not row[0]:
        return None
    try:
        return decifrar(row[0])
    except Exception:  # noqa: BLE001 — chave do servidor mudou: trata como não configurado
        log.warning("whatsapp: chave da Evolution guardada não pôde ser aberta")
        return None


def gravar_evolution_chave(env, valor: str | None, company_id=None) -> None:
    """Grava (cifrada, substituindo a anterior) ou apaga a chave da Evolution da empresa."""
    cid = company_id or env.company_id
    if not cid:
        raise ValueError("chave da Evolution precisa de uma empresa")
    if not valor:
        env.conn.execute("DELETE FROM wa_credencial_arquivo WHERE company_id = %s AND origem = %s",
                         (cid, CHAVE_EVOLUTION))
        return
    env.conn.execute(
        """INSERT INTO wa_credencial_arquivo (id, company_id, origem, valor_enc, kid)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (company_id, origem) DO UPDATE SET valor_enc = EXCLUDED.valor_enc, kid = EXCLUDED.kid""",
        (uuid7(), cid, CHAVE_EVOLUTION, cifrar(valor), KID))


def _arquivar_evolution(conn, company_id, valor: str) -> None:
    conn.execute(
        """INSERT INTO wa_credencial_arquivo (id, company_id, origem, valor_enc, kid)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (company_id, origem) DO NOTHING""",
        (uuid7(), company_id, CHAVE_EVOLUTION, cifrar(valor), KID))


# ------------------------------------------------------------------ migração dos valores antigos
def _texto(v):
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    return str(v).strip()


def migrar_segredos_antigos(conn) -> dict:
    """Tira ``servicos.wa_token`` e ``servicos.wa_chave`` de settings_value.

    Para cada linha com valor: copia cifrada para wa_credencial (token) ou wa_credencial_arquivo (Evolution) e só então
    esvazia o valor em settings_value (``value = NULL``; a linha fica, nada é apagado). Idempotente.
    Linhas globais (company_id nulo) não cabem nas tabelas por empresa: ficam onde estão e a sincronização as pula.
    """
    resumo = {"token": 0, "evolution": 0, "globais": 0}
    if not disponivel(conn):
        return resumo
    antes = conn.execute("SELECT current_setting('mooduo.allowed_company_ids', true)").fetchone()[0]
    empresas = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    try:
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                     ("{" + ",".join(str(c) for c in empresas) + "}",))
        rows = conn.execute(
            "SELECT id, company_id, key, value FROM settings_value WHERE key = ANY(%s) AND value IS NOT NULL"
            " AND deleted_at IS NULL", (list(CHAVES_FORA_DA_SYNC),)).fetchall()
        for sid, cid, key, valor in rows:
            texto = _texto(valor)
            if cid is None:
                resumo["globais"] += 1
                continue
            if texto:
                if key == CHAVE_TOKEN:
                    conn.execute(
                        """INSERT INTO wa_credencial (id, company_id, token_enc, kid) VALUES (%s, %s, %s, %s)
                           ON CONFLICT (company_id) DO UPDATE
                             SET token_enc = coalesce(wa_credencial.token_enc, EXCLUDED.token_enc),
                                 kid = coalesce(wa_credencial.kid, EXCLUDED.kid), atualizado_em = now()""",
                        (uuid7(), cid, cifrar(texto), KID))
                    resumo["token"] += 1
                else:
                    _arquivar_evolution(conn, cid, texto)
                    resumo["evolution"] += 1
            conn.execute("UPDATE settings_value SET value = NULL WHERE id = %s", (sid,))
        for cid in empresas:
            conn.execute(
                """UPDATE wa_credencial c SET
                     phone_number_id = (SELECT value #>> '{}' FROM settings_value s
                                         WHERE s.company_id = c.company_id AND s.key = 'servicos.wa_phone_number_id'
                                           AND s.deleted_at IS NULL),
                     waba_id = (SELECT value #>> '{}' FROM settings_value s
                                 WHERE s.company_id = c.company_id AND s.key = 'servicos.wa_waba_id'
                                   AND s.deleted_at IS NULL)
                   WHERE c.company_id = %s""", (cid,))
    finally:
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", (antes or "",))
    if resumo["token"] or resumo["evolution"]:
        log.info("whatsapp: segredos antigos movidos de settings_value", extra={"evento": "wa_segredos_migrados", **resumo})
    return resumo


# ------------------------------------------------------------------ integração com a tela de Configurações
_instalado = False


def instalar_ganchos() -> None:
    """Faz a tela de Configurações gravar/ler o token nas tabelas novas, sem mexer no app.py nem no template.

    * set_values: antes de gravar, desvia ``servicos.wa_token`` para wa_credencial (cifrado) e ``servicos.wa_chave``
      para wa_credencial_arquivo; settings_value não recebe o segredo.
    * get_values_info: para essas duas chaves devolve só um marcador "definido" quando há valor guardado.
    """
    global _instalado
    if _instalado:
        return
    from ..mooduo_settings import models as S

    original_set = S.set_values
    original_info = S.get_values_info

    def set_values(env, values: dict):
        values = dict(values)
        desviados = []
        if (CHAVE_TOKEN in values or CHAVE_EVOLUTION in values) and not S.is_admin(env):
            raise S.AccessError("Só administradores podem alterar as configurações.")
        if disponivel(env.conn) and env.company_id:
            for chave in (CHAVE_TOKEN, CHAVE_EVOLUTION):
                if chave not in values:
                    continue
                val = values.pop(chave)
                if val is S.MANTER:
                    continue
                texto = _texto(val)
                if chave == CHAVE_TOKEN:
                    gravar_token(env, texto or None)
                else:
                    gravar_evolution_chave(env, texto or None)
                desviados.append(chave)
            for chave in desviados:
                # esvazia o que ainda estiver em settings_value para esta empresa
                env.conn.execute("UPDATE settings_value SET value = NULL WHERE key = %s AND company_id = %s"
                                 " AND value IS NOT NULL", (chave, env.company_id))
        alteradas = original_set(env, values)
        if any(k in values for k in ("servicos.wa_phone_number_id", "servicos.wa_waba_id")):
            sincronizar_ids(env)
        return alteradas + [k for k in desviados if k not in alteradas]

    def get_values_info(env, keys: list[str]):
        out = original_info(env, keys)
        if not disponivel(env.conn):
            return out
        migrar_segredos_antigos(env.conn)
        for chave in (CHAVE_TOKEN, CHAVE_EVOLUTION):
            if chave not in out:
                continue
            definido = token_definido(env) if chave == CHAVE_TOKEN else evolution_arquivada(env)
            # só o marcador: o conteúdo (mesmo um valor antigo global que a migração não moveu) nunca sai daqui
            if not definido and out[chave].get("value") not in (None, ""):
                definido = True
            out[chave] = {"value": "definido" if definido else None,
                          "source": "empresa" if definido else "padrao", "from": None}
        return out

    S.set_values = set_values
    S.get_values_info = get_values_info
    _instalado = True
