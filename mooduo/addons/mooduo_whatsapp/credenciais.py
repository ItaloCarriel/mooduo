"""Credenciais do WhatsApp fora de settings_value (revisão do PR #222: B1, R-b, R-d, R-e).

* Token de acesso da Cloud API: ``wa_credencial`` (uma linha por empresa), cifrado.
* Chave antiga da Evolution (``servicos.wa_chave``): ``wa_credencial_arquivo``, cifrada. Só arquivo; nada é apagado.
* Cifra: o mecanismo do mooduo_email (``mooduo_email/cripto.py``: Fernet com chave derivada de MOODUO_SECRET_KEY), com
  rótulo próprio do WhatsApp (``ROTULO``). Valores cifrados antes com o rótulo do SMTP continuam legíveis: tenta o
  rótulo novo, cai no antigo e regrava com o novo. O ``kid`` diz qual rótulo cifrou o valor.
* As tabelas não têm modelo que publique: a sincronização só publica pelo ORM (``_sync_publish``), então elas não entram
  na ``sync_outbox``. A sincronização também pula ``servicos.wa_token``/``servicos.wa_chave`` em settings_value.
* Tela de Configurações: o módulo registra um guarda para cada chave no ponto de extensão do mooduo_settings
  (``registrar_guarda_segredo``). Gravar vai para as tabelas daqui; ler devolve só "definido"/nada.
* Valores antigos em settings_value: ``migrar_segredos_antigos`` copia cifrado e deixa o valor antigo NULL (a linha fica).
  Roda no agendador (``mooduo_service.envio.tick_envio``), sem depender de alguém abrir a tela. Idempotente.
"""

from __future__ import annotations

import logging

from mooduo.uuid7 import uuid7

log = logging.getLogger("mooduo.whatsapp.credenciais")

CHAVE_TOKEN = "servicos.wa_token"
CHAVE_EVOLUTION = "servicos.wa_chave"
CHAVES_FORA_DA_SYNC = frozenset({CHAVE_TOKEN, CHAVE_EVOLUTION})

ROTULO = "mooduo-whatsapp-credencial"
KID = f"{ROTULO}:sha256(MOODUO_SECRET_KEY)"
ROTULO_ANTIGO = "mooduo-email-smtp"          # o do SMTP, usado até a versão 0.1 deste módulo (commit 4762636)
KID_ANTIGO = f"{ROTULO_ANTIGO}:sha256(MOODUO_SECRET_KEY)"


class CredencialIlegivel(Exception):
    pass


# ------------------------------------------------------------------ cifra
def cifrar(texto: str) -> str:
    from ..mooduo_email import cripto

    return cripto.cifrar(texto, ROTULO)


def decifrar(valor: str) -> tuple[str, bool]:
    """Abre o valor. Devolve (texto, precisa_regravar): True quando só abriu com o rótulo antigo (SMTP)."""
    from ..mooduo_email import cripto

    try:
        return cripto.decifrar(valor, ROTULO), False
    except cripto.SenhaIlegivel:
        pass
    try:
        return cripto.decifrar(valor, ROTULO_ANTIGO), True
    except cripto.SenhaIlegivel:
        raise CredencialIlegivel("credencial do WhatsApp ilegível (a chave de segurança do servidor mudou?)") from None


def _tabela_existe(conn, nome: str) -> bool:
    return bool(conn.execute("SELECT to_regclass(%s)", (nome,)).fetchone()[0])


def disponivel(conn) -> bool:
    """As tabelas novas existem (migração 0002 aplicada)?"""
    return _tabela_existe(conn, "wa_credencial")


def _texto(v) -> str:
    if v is None:
        return ""
    return (v if isinstance(v, str) else str(v)).strip()


# ------------------------------------------------------------------ token da Cloud API
def token(env) -> str | None:
    """Token em claro da empresa ativa, ou None. Uso interno do envio; nunca vai para tela ou log."""
    if not env.company_id or not disponivel(env.conn):
        return None
    row = env.conn.execute("SELECT token_enc FROM wa_credencial WHERE company_id = %s", (env.company_id,)).fetchone()
    if not row or not row[0]:
        return None
    try:
        texto, regravar = decifrar(row[0])
    except CredencialIlegivel:
        log.warning("whatsapp: token guardado não pôde ser aberto", extra={"evento": "wa_token_ilegivel"})
        return None
    if regravar:
        env.conn.execute("UPDATE wa_credencial SET token_enc = %s, kid = %s, atualizado_em = now()"
                         " WHERE company_id = %s", (cifrar(texto), KID, env.company_id))
    return texto


def token_definido(env) -> bool:
    if not env.company_id or not disponivel(env.conn):
        return False
    return bool(env.conn.execute("SELECT 1 FROM wa_credencial WHERE company_id = %s AND coalesce(token_enc, '') <> ''",
                                 (env.company_id,)).fetchone())


def _copiar_ids(conn, company_id=None) -> None:
    """Copia phone_number_id e waba_id (não são segredos) de settings para wa_credencial, só se mudaram."""
    conn.execute(
        """UPDATE wa_credencial c SET phone_number_id = n.pnid, waba_id = n.waba, atualizado_em = now()
             FROM (SELECT c2.company_id,
                          (SELECT value #>> '{}' FROM settings_value s WHERE s.company_id = c2.company_id
                             AND s.key = 'servicos.wa_phone_number_id' AND s.deleted_at IS NULL) AS pnid,
                          (SELECT value #>> '{}' FROM settings_value s WHERE s.company_id = c2.company_id
                             AND s.key = 'servicos.wa_waba_id' AND s.deleted_at IS NULL) AS waba
                     FROM wa_credencial c2) n
            WHERE n.company_id = c.company_id AND (%s::uuid IS NULL OR c.company_id = %s::uuid)
              AND (c.phone_number_id IS DISTINCT FROM n.pnid OR c.waba_id IS DISTINCT FROM n.waba)""",
        (company_id, company_id))


def _gravar_token_enc(conn, company_id, texto: str | None) -> None:
    enc = cifrar(texto) if texto else None
    conn.execute(
        """INSERT INTO wa_credencial (id, company_id, token_enc, kid) VALUES (%s, %s, %s, %s)
           ON CONFLICT (company_id) DO UPDATE
             SET token_enc = EXCLUDED.token_enc, kid = EXCLUDED.kid, atualizado_em = now()""",
        (uuid7(), company_id, enc, KID if enc else None))


def _esvaziar_antigo(conn, company_id, chave: str) -> None:
    conn.execute("UPDATE settings_value SET value = NULL WHERE key = %s AND company_id = %s AND value IS NOT NULL",
                 (chave, company_id))


def gravar_token(env, valor) -> bool:
    """Guarda (cifrado) ou limpa (None) o token da empresa ativa. False se a tabela ainda não existe."""
    if not env.company_id or not disponivel(env.conn):
        return False
    migrar_segredos_antigos(env.conn, empresas=[env.company_id])   # o que houver de antigo vai antes
    _gravar_token_enc(env.conn, env.company_id, _texto(valor) or None)
    _esvaziar_antigo(env.conn, env.company_id, CHAVE_TOKEN)
    _copiar_ids(env.conn, env.company_id)
    return True


# ------------------------------------------------------------------ arquivo da chave da Evolution
def evolution_arquivada(env) -> bool:
    if not env.company_id or not _tabela_existe(env.conn, "wa_credencial_arquivo"):
        return False
    return bool(env.conn.execute("SELECT 1 FROM wa_credencial_arquivo WHERE company_id = %s AND origem = %s",
                                 (env.company_id, CHAVE_EVOLUTION)).fetchone())


def _arquivar_evolution(conn, company_id, valor: str) -> bool:
    """Arquiva cifrado. Já arquivado: fica o primeiro (arquivo não se sobrescreve). Devolve True se gravou agora."""
    row = conn.execute(
        """INSERT INTO wa_credencial_arquivo (id, company_id, origem, valor_enc, kid)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (company_id, origem) DO NOTHING RETURNING id""",
        (uuid7(), company_id, CHAVE_EVOLUTION, cifrar(valor), KID)).fetchone()
    return bool(row)


def gravar_evolution(env, valor) -> bool:
    """A chave da Evolution é descontinuada: um valor novo só vai para o arquivo; "Limpar" não apaga o arquivo."""
    if not env.company_id or not _tabela_existe(env.conn, "wa_credencial_arquivo"):
        return False
    migrar_segredos_antigos(env.conn, empresas=[env.company_id])
    texto = _texto(valor)
    if texto:
        _arquivar_evolution(env.conn, env.company_id, texto)
    _esvaziar_antigo(env.conn, env.company_id, CHAVE_EVOLUTION)
    return True


# ------------------------------------------------------------------ migração dos valores antigos (R-b) e regravação (R-e)
def _recifrar_rotulo_antigo(conn) -> int:
    """Regrava com o rótulo do WhatsApp o que ainda está cifrado com o do SMTP. Ilegível: fica como está, no log."""
    n = 0
    alvos = (("wa_credencial", "token_enc"), ("wa_credencial_arquivo", "valor_enc"))
    for tabela, coluna in alvos:
        rows = conn.execute(f"SELECT id, {coluna} FROM {tabela} WHERE {coluna} IS NOT NULL"
                            " AND kid IS DISTINCT FROM %s", (KID,)).fetchall()
        for rid, enc in rows:
            try:
                texto, _ = decifrar(enc)
            except CredencialIlegivel:
                log.warning("whatsapp: credencial ilegível não regravada",
                            extra={"evento": "wa_credencial_ilegivel", "tabela": tabela})
                continue
            conn.execute(f"UPDATE {tabela} SET {coluna} = %s, kid = %s WHERE id = %s", (cifrar(texto), KID, rid))
            n += 1
    return n


def migrar_segredos_antigos(conn, empresas: list | None = None) -> dict:
    """Tira ``servicos.wa_token`` e ``servicos.wa_chave`` de settings_value e regrava cifras do rótulo antigo.

    Para cada linha com valor: copia cifrada para wa_credencial (token; não sobrescreve um token já guardado) ou para
    wa_credencial_arquivo (Evolution) e só então deixa o valor em settings_value NULL (a linha fica; nada é apagado).
    ``empresas=None`` (agendador): todas as empresas do banco, com o contexto RLS aberto só nesta transação e devolvido
    no final. Com ``empresas``: só elas (já liberadas no contexto de quem chama). Idempotente.
    Linhas globais (company_id nulo) não cabem nas tabelas por empresa: ficam onde estão e a sincronização as pula.
    """
    resumo = {"token": 0, "evolution": 0, "globais": 0, "recifrados": 0}
    if not disponivel(conn):
        return resumo
    antes = None
    if empresas is None:
        antes = conn.execute("SELECT current_setting('mooduo.allowed_company_ids', true)").fetchone()[0]
        todas = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                     ("{" + ",".join(str(c) for c in todas) + "}",))
    try:
        filtro, args = ("", ()) if empresas is None else (" AND company_id = ANY(%s)", (list(empresas),))
        rows = conn.execute(
            "SELECT id, company_id, key, value FROM settings_value WHERE key = ANY(%s) AND value IS NOT NULL"
            " AND deleted_at IS NULL" + filtro, (list(CHAVES_FORA_DA_SYNC), *args)).fetchall()
        for sid, cid, key, valor in rows:
            texto = _texto(valor)
            if cid is None:
                resumo["globais"] += 1
                continue
            if texto and key == CHAVE_TOKEN:
                conn.execute(
                    """INSERT INTO wa_credencial (id, company_id, token_enc, kid) VALUES (%s, %s, %s, %s)
                       ON CONFLICT (company_id) DO UPDATE
                         SET token_enc = coalesce(wa_credencial.token_enc, EXCLUDED.token_enc),
                             kid = CASE WHEN wa_credencial.token_enc IS NULL THEN EXCLUDED.kid
                                        ELSE wa_credencial.kid END,
                             atualizado_em = now()""",
                    (uuid7(), cid, cifrar(texto), KID))
                resumo["token"] += 1
            elif texto:
                _arquivar_evolution(conn, cid, texto)
                resumo["evolution"] += 1
            conn.execute("UPDATE settings_value SET value = NULL WHERE id = %s", (sid,))
        if empresas is None:
            resumo["recifrados"] = _recifrar_rotulo_antigo(conn)
            _copiar_ids(conn)
    finally:
        if empresas is None:
            conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", (antes or "",))
    if resumo["token"] or resumo["evolution"] or resumo["recifrados"]:
        log.info("whatsapp: segredos antigos movidos de settings_value",
                 extra={"evento": "wa_segredos_migrados", **resumo})
    return resumo


# ------------------------------------------------------------------ registro no ponto de extensão do mooduo_settings
def registrar() -> None:
    """Chamado ao carregar o pacote mooduo_whatsapp (``__init__``). Idempotente."""
    from ..mooduo_settings.models import registrar_guarda_segredo

    registrar_guarda_segredo(CHAVE_TOKEN, gravar=gravar_token, definido=token_definido)
    registrar_guarda_segredo(CHAVE_EVOLUTION, gravar=gravar_evolution, definido=evolution_arquivada)
