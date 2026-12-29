"""Local per-operator inbox state; no provider call, history import or read receipt.

Unwired laboratory service. A web integration must use authenticated, CSRF-checked
POSTs for mutations; GET/polling must only call resumir.
"""
from uuid import UUID

from . import evolution_chat as chat

MAX_VISIVEIS = 100


def _ids(values):
    if not isinstance(values, (list, tuple)) or len(values) > MAX_VISIVEIS:
        raise chat.ChatErro("Seleção de mensagens inválida.")
    try:
        ids = [v if isinstance(v, UUID) else UUID(v) for v in values if isinstance(v, (str, UUID))]
    except ValueError:
        raise chat.ChatErro("Seleção de mensagens inválida.") from None
    if len(ids) != len(values):
        raise chat.ChatErro("Seleção de mensagens inválida.")
    return list(dict.fromkeys(ids))


def _escopo(env, *, lock=False):
    chat._admin(env)
    chat._config(env)
    account = chat._conta(env, lock=lock)
    if not account:
        raise chat.ChatErro("Conversa indisponível.")
    env.conn.execute("SELECT set_config('mooduo.evo_estado_empresa',%s,true)", (str(env.company_id),))
    return env.company_id, account[0], env.user_id


def _conversa(env, conversa):
    ids = _ids([conversa])
    cid, aid, uid = _escopo(env, lock=True)
    cv = ids[0]
    if not chat._conversa(env, cv, aid, lock=True):
        raise chat.ChatErro("Conversa indisponível.")
    return cid, aid, cv, uid


def _criar_estado(env, key):
    env.conn.execute("""INSERT INTO wa_evo_conversa_usuario(company_id,conta_id,conversa_id,user_id)
                        VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""", key)


def resumir(env, conversas):
    """Return only owned state for at most 100 existing chats of the active account."""
    ids = _ids(conversas)
    cid, aid, uid = _escopo(env)
    rows = env.conn.execute(
        """SELECT c.id,coalesce(s.favorita,false),count(i.id)
           FROM wa_evo_conversa c LEFT JOIN wa_evo_conversa_usuario s
             ON (s.company_id,s.conta_id,s.conversa_id,s.user_id)=(c.company_id,c.conta_id,c.id,%s)
           LEFT JOIN wa_evo_item i ON (i.company_id,i.conta_id,i.conversa_id)=(c.company_id,c.conta_id,c.id)
             AND i.direcao='entrada' AND i.ordem_local>coalesce(s.cursor_local,0)
             AND NOT EXISTS (SELECT 1 FROM wa_evo_entrada_vista v
               WHERE (v.company_id,v.conta_id,v.conversa_id,v.user_id,v.item_id)=
                     (c.company_id,c.conta_id,c.id,%s,i.id))
           WHERE c.company_id=%s AND c.conta_id=%s AND c.id=ANY(%s)
           GROUP BY c.id,s.favorita""", (uid, uid, cid, aid, ids)).fetchall()
    return {str(row[0]): {"favorita": row[1], "nao_lidas": row[2]} for row in rows}


def favoritar(env, conversa, favorita):
    """Set desired boolean (not toggle), so repeated posts are idempotent."""
    if type(favorita) is not bool:
        raise chat.ChatErro("Favorito inválido.")
    key = _conversa(env, conversa)
    _criar_estado(env, key)
    env.conn.execute("""UPDATE wa_evo_conversa_usuario SET favorita=%s
                        WHERE (company_id,conta_id,conversa_id,user_id)=(%s,%s,%s,%s)""", (favorita, *key))


def marcar_visiveis(env, conversa, entradas):
    """Explicitly acknowledge rendered inbound IDs. Never accept an order or timestamp.

    A sparse seen set prevents the cursor jumping over an unseen older/late item.
    Both this operation and ingestion lock the same conversation before proceeding.
    The transaction is owned by the caller and must commit atomically.
    """
    ids = _ids(entradas)
    # No creation or state transition for a malformed/foreign/empty input. Check all
    # IDs under the same conversation lock before writing state.
    cv = _ids([conversa])[0]
    cid, aid, uid = _escopo(env, lock=True)
    if not chat._conversa(env, cv, aid, lock=True):
        raise chat.ChatErro("Conversa indisponível.")
    if not ids:
        return
    scoped = (cid, aid, cv)
    found = env.conn.execute("""SELECT id FROM wa_evo_item
                              WHERE (company_id,conta_id,conversa_id)=(%s,%s,%s)
                              AND direcao='entrada' AND id=ANY(%s)""", (*scoped, ids)).fetchall()
    if {r[0] for r in found} != set(ids):
        raise chat.ChatErro("Uma ou mais mensagens não pertencem a esta conversa.")
    key = (cid, aid, cv, uid)
    _criar_estado(env, key)
    cursor = env.conn.execute("""SELECT cursor_local FROM wa_evo_conversa_usuario
                               WHERE (company_id,conta_id,conversa_id,user_id)=(%s,%s,%s,%s)
                               FOR UPDATE""", key).fetchone()[0]
    env.conn.execute("""INSERT INTO wa_evo_entrada_vista(company_id,conta_id,conversa_id,user_id,item_id)
                        SELECT company_id,conta_id,conversa_id,%s,id FROM wa_evo_item
                        WHERE (company_id,conta_id,conversa_id)=(%s,%s,%s) AND direcao='entrada'
                          AND ordem_local>%s AND id=ANY(%s) ON CONFLICT DO NOTHING""",
                     (uid, *scoped, cursor, ids))
    # The first unseen order is a hard barrier. Gaps due to outbound, rollback,
    # other chats, or deleted rows do not count as messages and are harmless.
    new = env.conn.execute("""WITH pendente AS (
          SELECT min(i.ordem_local) AS primeira FROM wa_evo_item i
          WHERE (i.company_id,i.conta_id,i.conversa_id)=(%s,%s,%s)
            AND i.direcao='entrada' AND i.ordem_local>%s AND NOT EXISTS (
              SELECT 1 FROM wa_evo_entrada_vista v
              WHERE (v.company_id,v.conta_id,v.conversa_id,v.user_id,v.item_id)=
                    (i.company_id,i.conta_id,i.conversa_id,%s,i.id)))
        SELECT coalesce(max(i.ordem_local),%s) FROM wa_evo_item i CROSS JOIN pendente p
        WHERE (i.company_id,i.conta_id,i.conversa_id)=(%s,%s,%s)
          AND i.direcao='entrada' AND i.ordem_local>%s
          AND (p.primeira IS NULL OR i.ordem_local<p.primeira)""",
        (*scoped, cursor, uid, cursor, *scoped, cursor)).fetchone()[0]
    env.conn.execute("""UPDATE wa_evo_conversa_usuario SET cursor_local=%s
                        WHERE (company_id,conta_id,conversa_id,user_id)=(%s,%s,%s,%s)""", (new, *key))
    env.conn.execute("""DELETE FROM wa_evo_entrada_vista v USING wa_evo_item i
                        WHERE (v.company_id,v.conta_id,v.conversa_id,v.user_id)=(%s,%s,%s,%s)
                          AND (i.company_id,i.conta_id,i.conversa_id,i.id)=
                              (v.company_id,v.conta_id,v.conversa_id,v.item_id)
                          AND i.ordem_local<=%s""", (*key, new))
