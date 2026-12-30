"""Manual, explicitly scoped Evolution Chat ledger.

This service has no public route or worker. A caller must enforce CSRF/session and
supply fresh transaction contexts; never call delivery from an enclosing DB transaction.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from mooduo import db
from mooduo.config import settings
from mooduo.orm.domain import Filter
from mooduo.uuid7 import uuid7

from ..mooduo_core import segmentos
from . import cloud_api, credenciais
from . import evolution_chat_media as media
from . import evolution_chat_profiles as profiles
from . import evolution_chat_receipts as receipts
from . import evolution_chat_transport as provider
from .envio_wa import modulo_instalado


class ChatErro(ValueError):
    pass


INCERTO = "Tentativa sem confirmação. Não reenvie até conferir a resposta."
SEM_PROVA_TERMINAL = "Não foi possível comprovar o encerramento da tentativa. O suporte precisa verificar o processo de envio; não tente reenviar."
PENDENTE_ANTES_DISPARO = "Há uma tentativa pendente sem disparo. Cancele-a antes de tentar a mesma mensagem novamente."
PENDENTE_TERMINAL = "A tentativa anterior pode ter sido entregue. Registre a conferência ou o encerramento sem confirmação antes de repetir o mesmo texto."


class TentativaPendente(ChatErro):
    """Only fixed, native messages may leave the MCP generic rejection."""
    def __init__(self, motivo):
        self.codigo = motivo
        super().__init__({"antes_disparo": PENDENTE_ANTES_DISPARO,
                          "terminal": PENDENTE_TERMINAL,
                          "sem_prova": SEM_PROVA_TERMINAL}[motivo])


def cancelamento_habilitado():
    return os.getenv("MOODUO_WA_EVOLUTION_CHAT_CANCELAMENTO") == "1"


def _motivo_pendente(disparada, token, terminal):
    if disparada is None and token is None and terminal is None:
        return "antes_disparo"
    if disparada is not None and token is not None and terminal is not None:
        return "terminal"
    return "sem_prova"


INDISPONIVEL = "Chat Evolution indisponível para esta empresa."


def _config(env):
    cid = env.company_id
    if (not cid or cid not in env.company_ids
            or str(cid) != os.getenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY")
            or not modulo_instalado(env.conn)
            or "mooduo_whatsapp" in segmentos.desligados(env.conn, cid)):
        raise ChatErro(INDISPONIVEL)
    values = dict(env.conn.execute(
        """SELECT key,value #>> '{}' FROM settings_value WHERE company_id=%s AND deleted_at IS NULL
           AND key IN ('servicos.wa_provedor','servicos.wa_url','servicos.wa_instancia')""",
        (cid,)).fetchall())
    url, inst = values.get("servicos.wa_url"), values.get("servicos.wa_instancia")
    try:
        if (values.get("servicos.wa_provedor") != "evolution" or not inst
                or inst != os.getenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE")
                or provider.origin(url) != os.getenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN")):
            raise ChatErro(INDISPONIVEL)
    except provider.ContratoErro:
        raise ChatErro(INDISPONIVEL) from None
    key = credenciais.evolution_chave(env)
    if not key:
        raise ChatErro(INDISPONIVEL)
    return url, key, inst


def _admin(env):
    if not env.user_id or not env.company_id or not env.acesso.e_super():
        raise ChatErro("Acesso ao Chat indisponível.")
    if not env.conn.execute(
        """SELECT 1 FROM core_user u WHERE u.id=%s AND u.ativo AND u.is_admin
           AND (u.company_id=%s OR EXISTS(SELECT 1 FROM core_user_company c
             WHERE c.user_id=u.id AND c.company_id=%s))""",
        (env.user_id, env.company_id, env.company_id)).fetchone():
        raise ChatErro("Acesso ao Chat indisponível.")


def _identidade(env):
    url, key, inst = _config(env)
    return provider.verificar(url, key, inst), key


def _conta(env, *, lock=False):
    return env.conn.execute(
        """SELECT id,conta_ref,owner_ref,instancia,vinculado_em FROM wa_evo_conta
            WHERE company_id=%s AND ativo AND origin=%s AND instancia=%s""" + (" FOR UPDATE" if lock else ""),
        (env.company_id, os.getenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN"),
         os.getenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE"))).fetchone()


def vincular(env, *, confirmar: bool):
    """Explicit bind. Different identities must not inherit any previous conversations."""
    _admin(env)
    if confirmar is not True:
        raise ChatErro("Confirme a conta antes de vincular.")
    identity, _ = _identidade(env)
    current = _conta(env, lock=True)
    if current:
        if current[1] != identity.conta_ref:
            raise ChatErro("A conta mudou. O vínculo anterior precisa ser revisto.")
        return current[0]
    rid = uuid7()
    env.conn.execute(
        """INSERT INTO wa_evo_conta (id,company_id,conta_ref,origin,instancia,provider_id,owner_ref,vinculado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (rid, env.company_id, identity.conta_ref, identity.origin, identity.instancia,
         identity.provider_id, identity.owner_ref, env.user_id))
    return rid


def telefone(value):
    if not isinstance(value, str) or not re.fullmatch(r"\+?[0-9 ()-]{7,30}", value.strip()):
        raise ChatErro("O telefone do cliente é inválido.")
    value = value.strip()
    digits = re.sub(r"\D", "", value)
    if not value.startswith("+"):
        try:
            digits = cloud_api.normalizar_numero(value)
        except cloud_api.WhatsAppErro:
            raise ChatErro("Informe DDD ou o número internacional com + e código do país.") from None
    if not provider.JID.fullmatch(digits + "@s.whatsapp.net"):
        raise ChatErro("O telefone do cliente é inválido.")
    return digits


def _clientes_model(env):
    model = env["core.parceiro"]
    if not {"ativo", "eh_cliente", "telefone"} <= set(model._fields) or not env.conn.execute(
        "SELECT 1 FROM mooduo_module_state WHERE name='mooduo_clientes' AND state='installed'"
    ).fetchone():
        raise ChatErro("Cadastro de clientes indisponível.")
    return model


def _clientes_dominio(env):
    return (Filter.eq("company_id", env.company_id), Filter.eq("ativo", True), Filter.eq("eh_cliente", True))


def _telefones_validos(record):
    """Only explicit fields of the selected record; deduplicate equivalent numbers."""
    choices = {}
    for field, label in (("telefone", "Telefone principal"), ("telefone_2", "Segundo telefone")):
        if field not in record._fields:
            continue
        try:
            digits = telefone(getattr(record, field))
        except ChatErro:
            continue
        if digits not in (v["numero"] for v in choices.values()):
            choices[field] = {"campo": field, "rotulo": label, "numero": digits}
    return choices


def _cadastro(env, parceiro):
    p = _clientes_model(env).search(Filter.and_(Filter.eq("id", parceiro), *_clientes_dominio(env)), limit=1)
    if not p:
        raise ChatErro("Selecione um cliente ativo desta empresa.")
    return p


def _exigir_conta(env):
    _admin(env)
    _config(env)
    if not _conta(env):
        raise ChatErro(INDISPONIVEL)


def buscar_clientes(env, q):
    """Bounded customer picker; divulge only id and name, no phone until explicitly selected."""
    _exigir_conta(env)
    q = q.strip() if isinstance(q, str) else ""
    if not 2 <= len(q) <= 80 or sum(c.isalnum() for c in q) < 2 or any(c in q for c in ("%","_","\\")):
        return []
    p = _clientes_model(env).search(Filter.and_(*_clientes_dominio(env), Filter.ilike("nome", q)), order="nome", limit=20)
    return [{"id": str(r.id), "nome": r.nome} for r in p if _telefones_validos(r)]


def telefones_cliente(env, parceiro):
    _exigir_conta(env)
    p = _cadastro(env, parceiro)
    choices = _telefones_validos(p)
    if not choices:
        raise ChatErro("O cliente não tem telefone válido.")
    return [{"campo": item["campo"], "rotulo": item["rotulo"], "numero": "+" + item["numero"]}
            for item in choices.values()]


def _parceiro(env, parceiro, campo=None):
    choices = _telefones_validos(_cadastro(env, parceiro))
    if not choices:
        raise ChatErro("O cliente não tem telefone válido.")
    if campo is None and len(choices) == 1:
        return next(iter(choices.values()))["numero"]
    if not isinstance(campo, str) or campo not in choices:
        raise ChatErro("Escolha o telefone do cliente.")
    return choices[campo]["numero"]


def _vinculo_valido(env, parceiro, number):
    return number in {item["numero"] for item in _telefones_validos(_cadastro(env, parceiro)).values()}


def iniciar(env, parceiro: UUID, campo=None):
    """Explicitly link an active registered customer, never trust a posted phone."""
    _exigir_conta(env)
    return _iniciar(env, _parceiro(env, parceiro, campo), parceiro)


def iniciar_numero(env, numero: str):
    """Start/open one explicit destination; no bulk import or automatic customer creation."""
    _admin(env)
    return _iniciar(env, telefone(numero), None)


def _iniciar(env, number, parceiro):
    _config(env)
    account = _conta(env, lock=True)
    if not account:
        raise ChatErro(INDISPONIVEL)
    cid, aid = env.company_id, account[0]
    rid = uuid7()
    env.conn.execute(
        """INSERT INTO wa_evo_conversa(id,company_id,conta_id,contato,parceiro_id)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT(company_id,conta_id,contato) DO NOTHING""",
        (rid, cid, aid, number, parceiro))
    row = env.conn.execute(
        """SELECT id,parceiro_id FROM wa_evo_conversa WHERE company_id=%s AND conta_id=%s
           AND contato=%s FOR UPDATE""", (cid, aid, number)).fetchone()
    if parceiro and row[1] and row[1] != parceiro:
        raise ChatErro("Esse número já tem outro vínculo. Revise o cadastro.")
    if parceiro and not row[1]:
        env.conn.execute("UPDATE wa_evo_conversa SET parceiro_id=%s WHERE company_id=%s AND id=%s",
                         (parceiro, cid, row[0]))
    return row[0]


def registrar_autorizacoes(env, numeros, *, confirmar):
    """Registra uma declaração explícita do administrador para cada número informado."""
    _admin(env)
    if confirmar is not True or not isinstance(numeros, str) or len(numeros) > 5000:
        raise ChatErro("Confirme as autorizações antes de registrar.")
    entradas = [n.strip() for n in numeros.splitlines() if n.strip()]
    if not 1 <= len(entradas) <= 100:
        raise ChatErro("Informe de 1 a 100 números, um por linha.")
    # Valide o lote inteiro antes de gravar para não registrar parcialmente.
    numeros_validos = list(dict.fromkeys(telefone(n) for n in entradas))
    for numero in numeros_validos:
        conversa = _iniciar(env, numero, None)
        env.conn.execute(
            """UPDATE wa_evo_conversa SET consentido_por=%s,consentido_em=now()
               WHERE company_id=%s AND id=%s AND consentido_em IS NULL""",
            (env.user_id, env.company_id, conversa))
    return len(numeros_validos)


def _conversa(env, conversa, account, *, lock=False):
    return env.conn.execute(
        """SELECT contato,parceiro_id,consentido_em FROM wa_evo_conversa
           WHERE company_id=%s AND conta_id=%s AND id=%s""" + (" FOR UPDATE" if lock else ""),
        (env.company_id, account, conversa)).fetchone()


def listar(env):
    _admin(env)
    _config(env)
    account = _conta(env)
    if not account:
        return []
    return env.conn.execute(
        """SELECT id,contato,parceiro_id FROM wa_evo_conversa WHERE company_id=%s AND conta_id=%s
           ORDER BY criada_em DESC,id DESC LIMIT 100""", (env.company_id, account[0])).fetchall()


def _nome_whatsapp(value):
    if not isinstance(value, str) or len(value) > 512:
        return ""
    value = unicodedata.normalize("NFC", value)
    # Strip controls, bidi overrides and invisible format characters. The UI must
    # still escape all names (they are user-controlled text, never markup).
    value = "".join(" " if c.isspace() else c for c in value
                    if not unicodedata.category(c).startswith("C"))
    return " ".join(value.split())[:80].strip()


def _perfil_cadastro(record, number):
    if not record or number not in {v["numero"] for v in _telefones_validos(record).values()}:
        return "", None
    raw = record._records[0].get("foto") if "foto" in record._fields else None
    if isinstance(raw, (bytes, bytearray, memoryview)) and 0 < len(raw) <= media.MAX_BYTES:
        raw = bytes(raw)
        for mime in ("image/png", "image/jpeg", "image/webp"):
            if media._imagem(mime, raw):
                return record.nome, (mime, raw)
    return record.nome, None


def foto_cadastro(env, conversa):
    """Exact active conversation and client, with optional private external cache."""
    _exigir_conta(env)
    account = _conta(env)
    cv = _conversa(env, conversa, account[0]) if account else None
    if not cv:
        raise ChatErro("Foto indisponível.")
    if cv[1]:
        try:
            _, avatar = _perfil_cadastro(_cadastro(env, cv[1]), cv[0])
        except ChatErro:
            avatar = None
        if avatar:
            return avatar
    avatar = profiles.photo(env, account[0], conversa)
    if not avatar:
        raise ChatErro("Foto indisponível.")
    return avatar


def resumo(env, q=""):
    """Returns only this active account; polling never calls the provider."""
    _admin(env)
    _config(env)
    if not env.conn.execute("SELECT to_regclass('wa_evo_conta') IS NOT NULL").fetchone()[0]:
        raise ChatErro(INDISPONIVEL)
    account = _conta(env)
    if not account:
        return {"vinculada": False, "conversas": []}
    rows = env.conn.execute(
        """SELECT c.id,c.contato,c.parceiro_id,m.corpo,m.criada_em,c.nome_whatsapp,
                  m.direcao,m.envio_estado,m.tipo,m.nivel
           FROM wa_evo_conversa c
           LEFT JOIN LATERAL (SELECT i.corpo,date_trunc('second',i.criada_em) AS criada_em,
                    i.direcao,CASE WHEN (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL) THEN 'aceito' ELSE i.envio_estado END AS envio_estado,
                    CASE WHEN i.midia_fonte='provider' THEN i.tipo_saida ELSE md.tipo END AS tipo,rec.nivel
             FROM wa_evo_item i
             LEFT JOIN wa_evo_media md ON md.company_id=i.company_id AND md.conta_id=i.conta_id
               AND md.conversa_id=i.conversa_id AND md.item_id=i.id
             LEFT JOIN wa_evo_recibo rec ON rec.company_id=i.company_id AND rec.conta_id=i.conta_id
               AND rec.conversa_id=i.conversa_id AND rec.id_externo=CASE WHEN (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL AND NOT EXISTS (
                 SELECT 1 FROM wa_evo_item e LEFT JOIN wa_evo_media em
                  ON em.company_id=e.company_id AND em.conta_id=e.conta_id AND em.conversa_id=e.conversa_id AND em.item_id=e.id
                 WHERE e.company_id=i.company_id AND e.conta_id=i.conta_id AND e.direcao='saida_externa'
                   AND e.id_externo=i.midia_ack_id AND (e.conversa_id<>i.conversa_id OR em.tipo IS DISTINCT FROM i.tipo_saida))) THEN i.midia_ack_id ELSE i.id_externo END
               AND (i.direcao='saida_externa' OR (i.direcao='saida' AND (i.envio_estado='aceito' OR (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL AND NOT EXISTS (
                 SELECT 1 FROM wa_evo_item e LEFT JOIN wa_evo_media em
                  ON em.company_id=e.company_id AND em.conta_id=e.conta_id AND em.conversa_id=e.conversa_id AND em.item_id=e.id
                 WHERE e.company_id=i.company_id AND e.conta_id=i.conta_id AND e.direcao='saida_externa'
                   AND e.id_externo=i.midia_ack_id AND (e.conversa_id<>i.conversa_id OR em.tipo IS DISTINCT FROM i.tipo_saida))))))
             WHERE i.company_id=c.company_id AND i.conta_id=c.conta_id AND i.conversa_id=c.id
             AND NOT (i.direcao='saida_externa' AND EXISTS (
               SELECT 1 FROM wa_evo_item a
               WHERE a.company_id=i.company_id AND a.conta_id=i.conta_id AND a.conversa_id=i.conversa_id
                 AND (a.direcao='saida' AND ((a.envio_estado='aceito' AND a.id_externo=i.id_externo)
                 OR (a.midia_fonte='provider' AND a.midia_ack_id=i.id_externo AND a.tipo_saida=coalesce(md.tipo,''))))) )
             ORDER BY date_trunc('second',i.criada_em) DESC,i.id DESC LIMIT 1) m ON true
           WHERE c.company_id=%s AND c.conta_id=%s
           ORDER BY coalesce(m.criada_em,c.criada_em) DESC,c.id DESC LIMIT 100""",
        (env.company_id, account[0])).fetchall()
    names = {}
    partners = [r[2] for r in rows if r[2]]
    if partners:
        try:
            model = _clientes_model(env)
            names = {p.id: p for p in model.search(Filter.and_(*_clientes_dominio(env), Filter.in_("id", partners)))}
        except ChatErro:
            pass
    digits = re.sub(r"\D", "", q) if q and re.fullmatch(r"[+0-9 ()-]+", q) else ""
    term = q.casefold() if q else ""
    perfis = profiles.cached(env, account[0], [r[0] for r in rows])
    conversas = []
    for r in rows:
        nome, avatar = _perfil_cadastro(names.get(r[2]), r[1])
        perfil = perfis.get(r[0])
        nome = nome or r[5] or (perfil[0] if perfil else "")
        foto = f"/chat/evolution/{r[0]}/foto" if avatar else ""
        if not foto and perfil and perfil[1]:
            foto = f"/chat/evolution/{r[0]}/foto?v={perfil[2]}"
        if q and not ((digits and digits in r[1]) or term in nome.casefold()):
            continue
        conversas.append({"id": str(r[0]), "numero": "+" + r[1], "nome": nome,
                          "foto": foto, "perfil_pendente": profiles.enabled() and perfil is None,
                          "previa": (r[3] or "")[:120], "quando": r[4].isoformat() if r[4] else "",
                          "previa_direcao": "saida" if r[6] in ("saida", "saida_externa") else r[6] or "",
                          "previa_estado": r[7] or "",
                          "previa_midia": r[8] if r[8] in ("imagem", "audio") else "",
                          "previa_recibo": receipts.ROTULOS.get(r[9], "") if receipts.habilitado() else ""})
    return {"vinculada": True, "conversas": conversas, "perfis_ativos": profiles.enabled()}


def _anexos_habilitados(env):
    from . import evolution_chat_outbound_media as outgoing
    return outgoing.disponivel(env)


def ficha(env, conversa):
    _admin(env)
    _config(env)
    account = _conta(env)
    cv = _conversa(env, conversa, account[0]) if account else None
    if not cv:
        raise ChatErro("Conversa indisponível.")
    rows = ler(env, conversa)
    # Uncertain real sends are shown on their own bubble, not a conversation-wide lock.
    # Synthetic typed reservations are still guarded outside the live composer.
    incerto = env.conn.execute(
        """SELECT (i.dispatch_token IS NOT NULL AND i.dispatch_terminado_em IS NOT NULL)
           FROM wa_evo_item i WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s
           AND i.envio_estado='incerto' AND i.tipo_saida<>'texto' AND i.midia_fonte='laboratorio' AND NOT EXISTS (
             SELECT 1 FROM wa_evo_resolucao_efetiva() r
             WHERE r.company_id=i.company_id AND r.conta_id=i.conta_id AND r.conversa_id=i.conversa_id
               AND r.item_id=i.id) LIMIT 1""", (env.company_id, account[0], conversa)).fetchone()
    nome, avatar = "", None
    if cv[1]:
        try:
            nome, avatar = _perfil_cadastro(_cadastro(env, cv[1]), cv[0])
        except ChatErro:
            pass
    if not nome:
        profile = env.conn.execute(
            "SELECT nome_whatsapp FROM wa_evo_conversa WHERE company_id=%s AND conta_id=%s AND id=%s",
            (env.company_id, account[0], conversa)).fetchone()
        nome = profile[0] if profile and profile[0] else ""
    perfil = profiles.cached(env, account[0], [conversa]).get(conversa)
    nome = nome or (perfil[0] if perfil else "")
    foto = f"/chat/evolution/{conversa}/foto" if avatar else ""
    if not foto and perfil and perfil[1]:
        foto = f"/chat/evolution/{conversa}/foto?v={perfil[2]}"
    pendencia = next((r[11] for r in rows if cancelamento_habilitado() and len(r) > 11 and r[11]), "")
    bloqueio_cancelamento = ("Envio bloqueado. O suporte precisa verificar a tentativa."
                             if pendencia == "sem_prova" else
                             "Há uma tentativa pendente. Decida antes de uma nova mensagem."
                             if pendencia in ("antes_disparo", "encerrado_sem_confirmacao") else "")
    result = {"id": str(conversa), "numero": "+" + cv[0], "nome": nome,
            "foto": foto, "perfil_pendente": profiles.enabled() and perfil is None, "consentido": bool(cv[2]),
            "bloqueado": bool(incerto) or not cloud_api.envio_real(),
            "anexos_habilitados": _anexos_habilitados(env),
            "bloqueio": (bloqueio_cancelamento if incerto and bloqueio_cancelamento else
                         "Envio anterior sem confirmação. Registre a conferência para continuar."
                         if incerto and incerto[0] else
                         "Encerramento da tentativa não comprovado. O envio continua bloqueado."
                         if incerto else "Envio indisponível. Confira a configuração da conta."
                         if not cloud_api.envio_real() else ""),
            "mensagens": [{"direcao": "saida" if r[0] == "saida_externa" else r[0],
                           "origem": "mooduo" if r[0] == "saida" else "whatsapp",
                           "id": str(r[4]), "corpo": r[1], "quando": r[2].isoformat(),
                           "estado": "resolvido_manual" if r[3] == "incerto" and r[7] else r[3] or "",
                           "conferencia": bool(r[8] and not r[7]),
                           "recibo": receipts.ROTULOS.get(r[9], "") if receipts.habilitado() and len(r) > 9 else "",
                           "resolucao_motivo": r[10] if len(r) > 10 else None,
                           "cancelamento": r[11] if cancelamento_habilitado() and len(r) > 11 else "",
                           "midia": {"tipo": r[5], "estado": r[6] if ((len(r)>12 and r[12] == 'provider') or media.habilitado()) else "indisponivel",
                                     "url": f"/chat/evolution/{conversa}/midia/{r[4]}"
                                     if r[6] == "disponivel" and ((len(r)>12 and r[12] == 'provider') or media.habilitado()) else ""}
                           if r[5] else None}
                          for r in reversed(rows)]}
    from . import evolution_chat_media_selected as selected

    selected.estados(env, conversa, result["mensagens"])
    return result


def ler(env, conversa):
    _admin(env)
    _config(env)
    account = _conta(env)
    if not account or not _conversa(env, conversa, account[0]):
        raise ChatErro("Conversa indisponível.")
    rows = env.conn.execute(
        """SELECT i.direcao,i.corpo,date_trunc('second',i.criada_em),(CASE WHEN (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL) THEN 'aceito' ELSE i.envio_estado END),i.id,
                 CASE WHEN i.midia_fonte='provider' THEN i.tipo_saida ELSE m.tipo END,
                 CASE WHEN i.midia_fonte='provider' THEN 'disponivel' ELSE m.estado END,
                 r.item_id IS NOT NULL,
                 (i.direcao='saida' AND i.envio_estado='incerto' AND i.id_externo IS NULL
                   AND i.dispatch_token IS NOT NULL AND i.dispatch_terminado_em IS NOT NULL),
                 rec.nivel, r.motivo,
                 CASE WHEN i.direcao='saida' AND i.envio_estado='incerto' AND NOT (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL)
                        AND i.id_externo IS NULL AND r.item_id IS NULL THEN
                   CASE WHEN i.midia_fonte='provider' AND i.midia_token IS NOT NULL AND i.midia_terminal_em IS NOT NULL THEN 'encerrado_sem_confirmacao'
                        WHEN i.midia_token IS NOT NULL THEN 'sem_prova'
                        WHEN i.disparada_em IS NULL AND i.dispatch_token IS NULL
                             AND i.dispatch_terminado_em IS NULL THEN 'antes_disparo'
                        WHEN i.disparada_em IS NOT NULL AND i.dispatch_token IS NOT NULL
                             AND i.dispatch_terminado_em IS NOT NULL THEN 'encerrado_sem_confirmacao'
                        ELSE 'sem_prova' END
                   ELSE '' END, i.midia_fonte
           FROM wa_evo_item i LEFT JOIN wa_evo_media m
             ON m.company_id=i.company_id AND m.conta_id=i.conta_id AND m.conversa_id=i.conversa_id AND m.item_id=i.id
           LEFT JOIN wa_evo_resolucao_efetiva() r
             ON r.company_id=i.company_id AND r.conta_id=i.conta_id AND r.conversa_id=i.conversa_id AND r.item_id=i.id
           LEFT JOIN wa_evo_recibo rec
             ON rec.company_id=i.company_id AND rec.conta_id=i.conta_id AND rec.conversa_id=i.conversa_id
               AND rec.id_externo=CASE WHEN (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL AND NOT EXISTS (
                 SELECT 1 FROM wa_evo_item e LEFT JOIN wa_evo_media em
                  ON em.company_id=e.company_id AND em.conta_id=e.conta_id AND em.conversa_id=e.conversa_id AND em.item_id=e.id
                 WHERE e.company_id=i.company_id AND e.conta_id=i.conta_id AND e.direcao='saida_externa'
                   AND e.id_externo=i.midia_ack_id AND (e.conversa_id<>i.conversa_id OR em.tipo IS DISTINCT FROM i.tipo_saida))) THEN i.midia_ack_id ELSE i.id_externo END
               AND (i.direcao='saida_externa' OR (i.direcao='saida' AND (i.envio_estado='aceito' OR (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL AND NOT EXISTS (
                 SELECT 1 FROM wa_evo_item e LEFT JOIN wa_evo_media em
                  ON em.company_id=e.company_id AND em.conta_id=e.conta_id AND em.conversa_id=e.conversa_id AND em.item_id=e.id
                 WHERE e.company_id=i.company_id AND e.conta_id=i.conta_id AND e.direcao='saida_externa'
                   AND e.id_externo=i.midia_ack_id AND (e.conversa_id<>i.conversa_id OR em.tipo IS DISTINCT FROM i.tipo_saida))))))
           WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s
             AND NOT (i.direcao='saida_externa' AND EXISTS (
               SELECT 1 FROM wa_evo_item a
               WHERE a.company_id=i.company_id AND a.conta_id=i.conta_id AND a.conversa_id=i.conversa_id
                 AND (a.direcao='saida' AND ((a.envio_estado='aceito' AND a.id_externo=i.id_externo)
                 OR (a.midia_fonte='provider' AND a.midia_ack_id=i.id_externo AND a.tipo_saida=coalesce(m.tipo,''))))) )
           ORDER BY coalesce(i.envio_estado='incerto' AND NOT (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL) AND r.item_id IS NULL,false) DESC,
                    date_trunc('second',i.criada_em) DESC,i.id DESC LIMIT 100""",
        (env.company_id, account[0], conversa)).fetchall()
    # Keep a still-blocking item visible even after many inbound messages.
    return sorted(rows, key=lambda r: (r[2], r[4]), reverse=True)


def arquivo_midia(env, conversa, item):
    """Read only the currently authenticated account/company and exact conversation."""
    _exigir_conta(env)
    from . import evolution_chat_outbound_media as outgoing
    from .evolution_chat_outbound_media_lab import AnexoErro
    try:
        return outgoing.arquivo(env, conversa, item)
    except AnexoErro:
        pass
    if not media.habilitado():
        raise ChatErro("Mídia indisponível.")
    account = _conta(env)
    if not _conversa(env, conversa, account[0]):
        raise ChatErro("Mídia indisponível.")
    row = env.conn.execute(
        """SELECT mime,dados,tipo FROM wa_evo_media
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND item_id=%s AND estado='disponivel'""",
        (env.company_id, account[0], conversa, item)).fetchone()
    if not row or not row[1] or len(row[1]) > media.MAX_BYTES:
        raise ChatErro("Mídia indisponível.")
    return row[0], bytes(row[1]), row[2]


def _gravar_midia(env, aid, conversa, item, attachment):
    """Account row is locked by receber; quota and insert share its transaction."""
    cid = env.company_id
    estado, mime, dados = attachment.estado, attachment.mime, attachment.dados
    if dados is not None:
        usado = env.conn.execute(
            """SELECT coalesce(sum(octet_length(dados)),0) FROM wa_evo_media
               WHERE company_id=%s AND conta_id=%s""", (cid, aid)).fetchone()[0]
        if usado + len(dados) > media.MAX_ACCOUNT:
            estado, mime, dados = "indisponivel", None, None
    env.conn.execute(
        """INSERT INTO wa_evo_media (item_id,company_id,conta_id,conversa_id,tipo,estado,mime,dados)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (item_id) DO UPDATE SET estado=EXCLUDED.estado,mime=EXCLUDED.mime,dados=EXCLUDED.dados
           WHERE wa_evo_media.company_id=EXCLUDED.company_id AND wa_evo_media.conta_id=EXCLUDED.conta_id
             AND wa_evo_media.conversa_id=EXCLUDED.conversa_id AND wa_evo_media.tipo=EXCLUDED.tipo
             AND wa_evo_media.estado='indisponivel' AND EXCLUDED.estado='disponivel'""",
        (item, cid, aid, conversa, attachment.tipo, estado, mime, dados))


def reservar(env, conversa: UUID, nonce: UUID, corpo: str, *, consentimento: bool):
    _admin(env)
    _config(env)
    if not cloud_api.envio_real() or not isinstance(nonce, UUID):
        raise ChatErro(INDISPONIVEL)
    if not isinstance(corpo, str) or not 1 <= len(corpo.strip()) <= 4096 or "\x00" in corpo:
        raise ChatErro("Informe uma mensagem de até 4096 caracteres.")
    corpo = corpo.strip()
    # Account lock serializes concurrent nonces across conversations.
    acc = _conta(env, lock=True)
    if not acc:
        raise ChatErro(INDISPONIVEL)
    cid, aid = env.company_id, acc[0]
    cv = _conversa(env, conversa, aid, lock=True)
    if not cv or (cv[1] and not _vinculo_valido(env, cv[1], cv[0])):
        raise ChatErro("Vínculo com o cliente não está confirmado.")
    prev = env.conn.execute(
        """SELECT i.conversa_id,i.corpo,i.autor,
              CASE WHEN i.envio_estado='incerto' AND r.item_id IS NOT NULL THEN 'resolvido_manual' ELSE i.envio_estado END, i.tipo_saida
           FROM wa_evo_item i LEFT JOIN wa_evo_resolucao_efetiva() r
             ON r.company_id=i.company_id AND r.conta_id=i.conta_id AND r.conversa_id=i.conversa_id AND r.item_id=i.id
           WHERE i.company_id=%s AND i.conta_id=%s AND i.direcao='saida' AND i.chave=%s""",
        (cid, aid, str(nonce))).fetchone()
    if prev:
        if prev[:3] != (conversa, corpo, env.user_id) or prev[4] != "texto":
            raise ChatErro("Identificador de tentativa já utilizado.")
        return None, prev[3]
    # A pending attempt is never retried; a deliberately new, distinct text has its own nonce.
    # Retain laboratory-only typed guards and keep all old rows/receipts immutable.
    pendente = env.conn.execute(
        """SELECT coalesce(i.disparada_em,i.midia_claim_em),coalesce(i.dispatch_token,i.midia_token),
                  coalesce(i.dispatch_terminado_em,CASE WHEN i.midia_fonte='provider' THEN i.midia_terminal_em END) FROM wa_evo_item i
           WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s
           AND i.envio_estado='incerto'
           AND ((i.tipo_saida='texto' AND i.corpo=%s)
                OR (i.tipo_saida<>'texto' AND i.midia_fonte='laboratorio'))
           AND NOT EXISTS (
             SELECT 1 FROM wa_evo_resolucao_efetiva() r
             WHERE r.company_id=i.company_id AND r.conta_id=i.conta_id AND r.conversa_id=i.conversa_id
               AND r.item_id=i.id) LIMIT 1""", (cid, aid, conversa, corpo)).fetchone()
    if pendente:
        motivo = _motivo_pendente(*pendente)
        if not cancelamento_habilitado() and motivo != "sem_prova":
            raise ChatErro(INCERTO)
        raise TentativaPendente(motivo)
    if cv[2] is None:
        if consentimento is not True:
            raise ChatErro("Confirme a autorização do cliente antes de iniciar o contato.")
        env.conn.execute(
            "UPDATE wa_evo_conversa SET consentido_por=%s,consentido_em=now() WHERE company_id=%s AND id=%s",
            (env.user_id, cid, conversa))
    rid = uuid7()
    env.conn.execute(
        """INSERT INTO wa_evo_item(id,company_id,conta_id,conversa_id,direcao,chave,corpo,autor,envio_estado)
           VALUES (%s,%s,%s,%s,'saida',%s,%s,%s,'incerto')""",
        (rid, cid, aid, conversa, str(nonce), corpo, env.user_id))
    return rid, "incerto"


@dataclass(frozen=True, repr=False)
class Claim:
    identity: provider.Identidade
    key: str
    number: str
    body: str
    token: UUID


def _claim(env, conversa, rid):
    _admin(env)
    account = _conta(env, lock=True)
    if not account:
        return None
    cv = _conversa(env, conversa, account[0], lock=True)
    cid = env.company_id
    if not cv:
        return None
    token = uuid4()
    row = env.conn.execute(
        """UPDATE wa_evo_item SET disparada_em=clock_timestamp(),dispatch_token=%s
           WHERE company_id=%s AND conta_id=%s AND id=%s AND conversa_id=%s AND autor=%s AND direcao='saida'
           AND tipo_saida='texto' AND envio_estado='incerto' AND disparada_em IS NULL AND dispatch_token IS NULL RETURNING corpo""",
        (token, cid, account[0], rid, conversa, env.user_id)).fetchone()
    if not row:
        # A concurrent cancellation can win after reserva committed but before
        # claim begins. Never report uncertainty for a proven pre-claim cancel.
        canceled = env.conn.execute(
            """SELECT 1 FROM wa_evo_item i JOIN wa_evo_cancelamento c
               ON c.company_id=i.company_id AND c.conta_id=i.conta_id AND c.conversa_id=i.conversa_id AND c.item_id=i.id
               WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s AND i.id=%s
                 AND i.autor=%s AND i.direcao='saida' AND i.envio_estado='nao_enviado'
                 AND i.disparada_em IS NULL AND i.dispatch_token IS NULL AND i.id_externo IS NULL""",
            (cid, account[0], conversa, rid, env.user_id)).fetchone()
        return "nao_enviado" if canceled else None
    try:
        if not cloud_api.envio_real() or not cv[2] or (cv[1] and not _vinculo_valido(env, cv[1], cv[0])):
            raise ChatErro(INDISPONIVEL)
        identity, key = _identidade(env)
        if identity.conta_ref != account[1]:
            raise ChatErro(INDISPONIVEL)
    except (ChatErro, cloud_api.WhatsAppErro):
        _marcar_terminal(env, conversa, rid, token)
        _finalizar(env, rid, "nao_enviado")
        return "nao_enviado"
    return Claim(identity, key, cv[0], row[0], token)


def _marcar_terminal(env, conversa, rid, token):
    """CAS by the actual claim token. Only called after the sole dispatch returns
    or fails; no elapsed-time inference, administrative endpoint or legacy backfill.
    A dead worker without a terminal commit remains ineligible.
    """
    _admin(env)
    account = _conta(env, lock=True)
    if not account or not _conversa(env, conversa, account[0], lock=True):
        raise ChatErro(INCERTO)
    row = env.conn.execute(
        """UPDATE wa_evo_item SET dispatch_terminado_em=coalesce(dispatch_terminado_em,clock_timestamp())
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND autor=%s
             AND direcao='saida' AND tipo_saida='texto' AND disparada_em IS NOT NULL AND dispatch_token=%s
           RETURNING id""", (env.company_id, account[0], conversa, rid, env.user_id, token)).fetchone()
    if not row:
        raise ChatErro(INCERTO)


def registrar_conferencia(env, conversa, rid, nonce, *, confirmar):
    """Record an operator's attestation, not a provider acknowledgement."""
    _admin(env)
    _config(env)
    if confirmar is not True or nonce != rid or not isinstance(rid, UUID):
        raise ChatErro("Confirme que este envio foi recebido e que deseja permitir somente novas mensagens.")
    account = _conta(env, lock=True)
    cv = _conversa(env, conversa, account[0], lock=True) if account else None
    if not cv or (cv[1] and not _vinculo_valido(env, cv[1], cv[0])):
        raise ChatErro("Conversa indisponível.")
    cid, aid = env.company_id, account[0]
    existing = env.conn.execute(
        """SELECT autor,nonce,motivo FROM wa_evo_resolucao_manual
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND item_id=%s""",
        (cid, aid, conversa, rid)).fetchone()
    if existing:
        if existing == (env.user_id, nonce, "destinatario_confirmou"):
            return False
        raise ChatErro("Esta tentativa já foi conferida; o registro não pode ser alterado.")
    row = env.conn.execute(
        """SELECT dispatch_token FROM wa_evo_item
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND direcao='saida'
             AND envio_estado='incerto' AND id_externo IS NULL AND disparada_em IS NOT NULL
             AND dispatch_token IS NOT NULL AND dispatch_terminado_em IS NOT NULL FOR UPDATE""",
        (cid, aid, conversa, rid)).fetchone()
    if not row:
        raise ChatErro("Não foi possível comprovar o encerramento da tentativa. O envio continua bloqueado.")
    # Recheck current connected identity before clearing the guard. The callback is
    # a read-only verification, never a message send.
    try:
        identity, _ = _identidade(env)
    except cloud_api.WhatsAppErro:
        raise ChatErro("Não foi possível confirmar a conta conectada.") from None
    if identity.conta_ref != account[1]:
        raise ChatErro("A conta mudou. Revise o vínculo antes de continuar.")
    env.conn.execute(
        """INSERT INTO wa_evo_resolucao_manual
           (item_id,company_id,conta_id,conversa_id,autor,nonce,dispatch_token,motivo)
           VALUES (%s,%s,%s,%s,%s,%s,%s,'destinatario_confirmou')""",
        (rid, cid, aid, conversa, env.user_id, nonce, row[0]))
    return True


def cancelar_tentativa(env, conversa, rid, nonce, *, modo, confirmar):
    """Manual administrative decision only, never a resend or a provider cancel.

    In-flight or legacy claims cannot be inferred as terminal from elapsed time.
    The only safe post-dispatch decision uses the existing real terminal proof.
    """
    _admin(env)
    _config(env)
    if not cancelamento_habilitado():
        raise ChatErro("Cancelamento de tentativa ainda não está habilitado.")
    if (confirmar is not True or nonce != rid or not isinstance(rid, UUID)
            or modo not in ("antes_disparo", "encerrado_sem_confirmacao")):
        raise ChatErro("Confirme a decisão e o risco de uma possível entrega anterior.")
    account = _conta(env, lock=True)
    cv = _conversa(env, conversa, account[0], lock=True) if account else None
    if not cv or (cv[1] and not _vinculo_valido(env, cv[1], cv[0])):
        raise ChatErro("Conversa indisponível.")
    cid, aid = env.company_id, account[0]
    previous = env.conn.execute(
        """SELECT autor,nonce,motivo FROM wa_evo_cancelamento
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND item_id=%s
           UNION ALL SELECT autor,nonce,motivo FROM wa_evo_resolucao_efetiva()
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND item_id=%s""",
        (cid, aid, conversa, rid, cid, aid, conversa, rid)).fetchall()
    if previous:
        if previous == [(env.user_id, nonce, modo)]:
            return False
        raise ChatErro("A decisão anterior sobre esta tentativa é imutável.")
    row = env.conn.execute(
        """SELECT CASE WHEN midia_fonte='provider' AND midia_ack_id IS NOT NULL THEN 'aceito' ELSE envio_estado END,
                  id_externo,coalesce(disparada_em,midia_claim_em),coalesce(dispatch_token,midia_token),
                  coalesce(dispatch_terminado_em,CASE WHEN midia_fonte='provider' THEN midia_terminal_em END),
                  midia_fonte
           FROM wa_evo_item WHERE company_id=%s AND conta_id=%s AND conversa_id=%s
             AND id=%s AND direcao='saida' FOR UPDATE""",
        (cid, aid, conversa, rid)).fetchone()
    if not row or row[:2] != ("incerto", None):
        raise ChatErro("Tentativa indisponível para cancelamento.")
    motivo = _motivo_pendente(*row[2:5])
    if motivo == "sem_prova":
        raise TentativaPendente("sem_prova")
    if modo == "antes_disparo":
        if motivo != "antes_disparo":
            raise ChatErro("A tentativa já foi disparada e pode ter sido entregue. Não é possível marcá-la como não enviada.")
        # Audit trigger performs the guarded state transition under the same row lock.
        env.conn.execute(
            """INSERT INTO wa_evo_cancelamento
               (item_id,company_id,conta_id,conversa_id,autor,nonce,motivo)
               VALUES (%s,%s,%s,%s,%s,%s,'antes_disparo')""",
            (rid, cid, aid, conversa, env.user_id, nonce))
    else:
        if motivo != "terminal":
            raise ChatErro("A tentativa ainda não foi disparada; escolha cancelar antes do disparo.")
        typed = len(row)>5 and row[5] == 'provider'
        if not typed:
            try:
                identity, _ = _identidade(env)
            except cloud_api.WhatsAppErro:
                raise ChatErro("Não foi possível confirmar a conta conectada.") from None
            if identity.conta_ref != account[1]:
                raise ChatErro("A conta mudou. Revise o vínculo antes de continuar.")
        # Typed abandonment is local and only preserves uncertainty. Exact
        # active account, claim token and terminal proof are already fenced.
        ledger = "wa_evo_midia_resolucao" if typed else "wa_evo_resolucao_manual"
        env.conn.execute(
            f"""INSERT INTO {ledger}
               (item_id,company_id,conta_id,conversa_id,autor,nonce,dispatch_token,motivo)
               VALUES (%s,%s,%s,%s,%s,%s,%s,'encerrado_sem_confirmacao')""",
            (rid, cid, aid, conversa, env.user_id, nonce, row[3]))
    return True


def _finalizar(env, rid, estado, mid=None):
    _admin(env)
    row = env.conn.execute(
        """UPDATE wa_evo_item SET envio_estado=%s,id_externo=%s WHERE company_id=%s AND id=%s
           AND direcao='saida' AND tipo_saida='texto' AND autor=%s AND envio_estado='incerto' AND disparada_em IS NOT NULL RETURNING id""",
        (estado, mid, env.company_id, rid, env.user_id)).fetchone()
    if not row:
        raise ChatErro(INCERTO)


def _enviar(env_factory, conversa, nonce, corpo, *, consentimento):
    """Each factory context MUST commit and exit before the next stage, including the POST."""
    with env_factory() as env:
        rid, estado = reservar(env, conversa, nonce, corpo, consentimento=consentimento)
    if not rid:
        return estado
    with env_factory() as env:
        claim = _claim(env, conversa, rid)
    if isinstance(claim, str):
        return claim
    if not claim:
        return "incerto"
    try:
        mid = provider.enviar(claim.identity, claim.key, claim.number, claim.body)
    except Exception:  # noqa: BLE001 — a network error is not proof of non-delivery
        try:
            with env_factory() as env:
                _marcar_terminal(env, conversa, rid, claim.token)
        except Exception:  # noqa: BLE001 — no terminal commit means manual release stays blocked
            pass
        return "incerto"
    try:
        with env_factory() as env:
            _marcar_terminal(env, conversa, rid, claim.token)
            _finalizar(env, rid, "aceito", mid)
    except Exception:  # noqa: BLE001 — no repeat POST after ambiguous DB commit
        # If the transaction failed, persist terminality independently. This never
        # changes the provider status or repeats the message. A failed second
        # commit still leaves review ineligible until separate verified evidence.
        try:
            with env_factory() as env:
                _marcar_terminal(env, conversa, rid, claim.token)
        except Exception:  # noqa: BLE001
            pass
        return "incerto"
    return "aceito"


def enviar(*, user_id, company_id, conversa, nonce, corpo, consentimento):
    """Use three independent transactions, scoped to one company; no request DB handle."""
    def fresh():
        return db.pooled_env(user_id=user_id, company_id=company_id, company_ids=[company_id])
    return _enviar(fresh, conversa, nonce, corpo, consentimento=consentimento)


def _secret(cid, account):
    return hmac.new(settings.secret_key.encode(), f"evo-chat:v1:{cid}:{account}".encode(), hashlib.sha256).hexdigest()


def configurar_recebimento(env):
    """Explicit admin action only; no automatic re-configuration or broad existing-hook overwrite."""
    _admin(env)
    account = _conta(env, lock=True)
    if not account:
        raise ChatErro(INDISPONIVEL)
    identity, key = _identidade(env)
    if identity.conta_ref != account[1]:
        raise ChatErro("A conta mudou. Revise o vínculo antes de ativar o recebimento.")
    try:
        callback = provider.origin(os.getenv("MOODUO_WA_EVOLUTION_CHAT_CALLBACK_ORIGIN"))
    except provider.ContratoErro:
        raise ChatErro("O endereço de recebimento ainda não foi configurado neste ambiente.") from None
    target = f"{callback}/webhooks/whatsapp/evolution-chat/{env.company_id}/{account[0]}"
    if receipts.habilitado():
        provider.configurar_recebimento(identity, key, target, _secret(env.company_id, account[0]),
                                         midia=media.habilitado(), recibos=True)
    elif media.habilitado():
        provider.configurar_recebimento(identity, key, target, _secret(env.company_id, account[0]), midia=True)
    else:
        provider.configurar_recebimento(identity, key, target, _secret(env.company_id, account[0]))


def segredo_webhook(env):
    """May be returned only to explicit tenant admin configuration; never log the value."""
    _admin(env)
    _config(env)
    account = _conta(env)
    if not account:
        raise ChatErro(INDISPONIVEL)
    return _secret(env.company_id, account[0])


def receber(env, account_id, supplied: str, payload) -> bool:
    """Trusted caller sets exact company-only RLS context; no scans or quarantines.
    Require instance + owner sender proof, individual text from either direction,
    and exact provider-id dedup. External sends never impersonate an ERP operator or
    prove acceptance/delivery/read status of a manual Mooduo reservation.
    No public endpoint is registered by this service.
    """
    if (env.user_id is not None or tuple(env.company_ids) != (env.company_id,)
            or not isinstance(supplied, str) or not re.fullmatch(r"[0-9a-f]{64}", supplied)
            or not hmac.compare_digest(supplied, _secret(env.company_id, account_id))):
        return False
    try:
        _config(env)
    except ChatErro:
        return False
    account = _conta(env, lock=True)
    if not account or account[0] != account_id or not isinstance(payload, dict):
        return False
    event = payload.get("event")
    if ((event != "messages.upsert" and not (event == "messages.update" and receipts.habilitado()))
            or payload.get("instance") != account[3]
            or provider.owner_ref(payload.get("sender")) != account[2]):
        return False
    # Reject a stale event after a re-pair even with the previously valid webhook secret.
    try:
        identity, _ = _identidade(env)
    except (ChatErro, cloud_api.WhatsAppErro):
        return False
    if identity.conta_ref != account[1]:
        return False
    data = payload.get("data")
    if event == "messages.update":
        return receipts.gravar(env, account_id, identity.provider_id, data)
    if not isinstance(data, dict) or data.get("messageType") not in ("conversation", "extendedTextMessage", *media.TYPES):
        return False
    stamp = data.get("messageTimestamp")
    if isinstance(stamp, str) and re.fullmatch(r"[0-9]{1,12}", stamp):
        stamp = int(stamp)
    if (type(stamp) is not int or stamp < int(account[4].timestamp())
            or stamp > int(datetime.now(timezone.utc).timestamp()) + 300):
        return False
    key, message = data.get("key"), data.get("message")
    if not isinstance(key, dict) or type(key.get("fromMe")) is not bool or not isinstance(message, dict):
        return False
    mid = key.get("id")
    number = provider.numero_entrada(key)
    if not number or not isinstance(mid, str) or not provider.MSG_ID.fullmatch(mid):
        return False
    attachment = media.interpretar(data)
    extended = message.get("extendedTextMessage")
    body = attachment.corpo if attachment else (
        message.get("conversation") if data["messageType"] == "conversation"
        else extended.get("text") if isinstance(extended, dict) else None)
    if not isinstance(body, str) or not 1 <= len(body.strip()) <= 4096 or "\x00" in body:
        return False
    cid = env.company_id
    direction = "saida_externa" if key["fromMe"] else "entrada"
    # An external echo matches a Mooduo send only by the provider id AND the exact
    # canonical contact within this account. If ACK is still unknown, retain the
    # external event independently. A later ACK makes the duplicate invisible at
    # read time, never updating the echo or guessing the reservation by body/time.
    seen = env.conn.execute(
        """SELECT c.contato,i.id,i.direcao,c.id FROM wa_evo_item i JOIN wa_evo_conversa c
           ON c.company_id=i.company_id AND c.conta_id=i.conta_id AND c.id=i.conversa_id
           WHERE i.company_id=%s AND i.conta_id=%s AND i.id_externo=%s
             AND (i.direcao=%s OR (%s='saida_externa' AND i.direcao='saida' AND i.envio_estado='aceito'))""",
        (cid, account_id, mid, direction, direction)).fetchall()
    if seen:
        if not all(row[0] == number for row in seen):
            return False
        # Only fill an existing attachment placeholder for this exact event; never
        # attach media to a different item or overwrite already accepted bytes.
        if attachment and attachment.estado == "disponivel":
            for row in seen:
                if row[2] == direction and env.conn.execute(
                    """SELECT 1 FROM wa_evo_media WHERE company_id=%s AND conta_id=%s AND conversa_id=%s
                       AND item_id=%s AND tipo=%s AND estado='indisponivel'""",
                    (cid, account_id, row[3], row[1], attachment.tipo)).fetchone():
                    _gravar_midia(env, account_id, row[3], row[1], attachment)
        return True
    env.conn.execute(
        """INSERT INTO wa_evo_conversa(id,company_id,conta_id,contato)
           VALUES (%s,%s,%s,%s) ON CONFLICT(company_id,conta_id,contato) DO NOTHING""",
        (uuid7(), cid, account_id, number))
    conversa = env.conn.execute(
        "SELECT id FROM wa_evo_conversa WHERE company_id=%s AND conta_id=%s AND contato=%s",
        (cid, account_id, number)).fetchone()[0]
    item = uuid7()
    env.conn.execute(
        """INSERT INTO wa_evo_item(id,company_id,conta_id,conversa_id,direcao,chave,corpo,id_externo,criada_em)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,to_timestamp(%s))""",
        (item, cid, account_id, conversa, direction, mid, body.strip(), mid, stamp))
    if attachment:
        _gravar_midia(env, account_id, conversa, item, attachment)
        # Only a newly inserted, already authenticated webhook can enqueue.
        # A replay or old placeholder never creates a recovery job.
        if attachment.estado == "indisponivel":
            from . import evolution_chat_media_recovery_worker as recovery
            recovery.enqueue_authenticated(env, conversa, item, identity, payload)
    nome = _nome_whatsapp(data.get("pushName")) if direction == "entrada" else ""
    if nome and nome not in (number, "+" + number):
        env.conn.execute(
            """UPDATE wa_evo_conversa SET nome_whatsapp=%s,nome_whatsapp_em=to_timestamp(%s)
               WHERE company_id=%s AND conta_id=%s AND id=%s
                 AND (nome_whatsapp_em IS NULL OR nome_whatsapp_em < to_timestamp(%s))""",
            (nome, stamp, cid, account_id, conversa, stamp))
    return True
