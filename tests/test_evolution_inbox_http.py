"""Synthetic HTTP/PG: session-bound view snapshots, per-operator local state.

No provider call is permitted; all messages/accounts are isolated fixture rows.
"""
import re
from uuid import uuid4

from mooduo import db
from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_settings import models as settings
from mooduo.addons.mooduo_whatsapp import evolution_chat_local_state as local
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as transport
from tests.msg_helpers import usuario
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_evolution_chat_local_state import INSTANCE, ORIGIN, account, conversation, message


def test_local_inbox_http_snapshot_scope_csrf_and_no_provider(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", INSTANCE)
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_LOCAL_STATE", raising=False)
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_RECEIPTS", raising=False)

    def no_provider(*args, **kwargs):
        raise AssertionError("A exposição local nunca deve comunicar o provedor")

    for name in ("verificar", "enviar", "configurar_recebimento"):
        monkeypatch.setattr(transport, name, no_provider)
    with env_commit(cid) as env:
        segmentos._gravar(env.conn, cid, "mooduo_whatsapp", True, "manual")
        segmentos.limpar_cache()
        settings.set_values(env, {"servicos.wa_provedor": "evolution", "servicos.wa_url": ORIGIN,
                                  "servicos.wa_instancia": INSTANCE, "servicos.wa_chave": "mock"})
        env.conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (uid,))
        login2 = "qa-evo-" + uuid4().hex[:8]
        uid2 = usuario(env, login2, cid, admin=True)
        aid = account(env, cid, uid)
        cv = conversation(env, cid, aid)
        cv2 = conversation(env, cid, aid, "14155550124")
        elsewhere = message(env, cid, aid, cv2)
        oldest = message(env, cid, aid, cv, stamp="2026-11-01T00:00:00Z")
        newer = [message(env, cid, aid, cv, stamp="2026-12-01T00:00:00Z") for _ in range(100)]
        outgoing = message(env, cid, aid, cv, direction="saida_externa", stamp="2026-12-02T00:00:00Z")
    url = f"/chat/evolution/{cv}"
    poll = f"/chat/evolution/estado?conversa={cv}"
    disabled = web_qa.get(poll).json()
    assert not disabled["resumo"].get("estado_local_ativo")
    assert "vistos_token" not in disabled["conversa"]
    assert web_qa.post(url + "/favorita", json={"favorita": True}).status_code == 404

    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_LOCAL_STATE", "1")
    data = web_qa.get(poll).json()
    assert data["resumo"]["estado_local_ativo"]
    # Provider receipt flags are opt-in independently of local state.
    assert not any(m["recibo"] for m in data["conversa"]["mensagens"])
    with env_commit(cid) as env:
        mid = env.conn.execute("SELECT id_externo FROM wa_evo_item WHERE id=%s", (outgoing,)).fetchone()[0]
        env.conn.execute("INSERT INTO wa_evo_recibo(company_id,conta_id,conversa_id,id_externo,nivel) VALUES (%s,%s,%s,%s,2)",
                         (cid, aid, cv, mid))
    assert not any(m["recibo"] for m in web_qa.get(poll).json()["conversa"]["mensagens"])
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_RECEIPTS", "1")
    data = web_qa.get(poll).json()
    assert next(m for m in data["conversa"]["mensagens"] if m["id"] == str(outgoing))["recibo"] == "lida"
    assert next(r for r in data["resumo"]["conversas"] if r["id"] == str(cv))["previa_recibo"] == "lida"
    assert 'ch-evo-recibo ch-evo-lida' in web_qa.get(url).text
    ficha = data["conversa"]
    assert ficha["nao_lidas"] == 101 and not ficha["favorita"]
    ids = [m["id"] for m in ficha["mensagens"] if m["direcao"] == "entrada"]
    assert str(oldest) not in ids and str(outgoing) not in ids and len(ids) == 99
    assert set(ids) <= {str(x) for x in newer}
    html = web_qa.get(url).text
    match = re.search(r'data-evo-vistos-token="([^"]+)"', html)
    assert match
    token = match[1]
    # Poll and SSR must not mark the conversation viewed.
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        local._escopo(env)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_conversa_usuario").fetchone()[0] == 0

    payload = {"snapshot": token, "entradas": [ids[0]]}
    web_qa.sem_csrf_auto = True
    try:
        assert web_qa.post(url + "/lidas", json=payload).status_code == 403
        assert web_qa.post(url + "/favorita", json={"favorita": True}).status_code == 403
    finally:
        web_qa.sem_csrf_auto = False
    assert web_qa.post(url + "/lidas", json=payload, headers={"Origin": "https://foreign.invalid"}).status_code == 403
    for bad in (oldest, outgoing, elsewhere, uuid4()):
        assert web_qa.post(url + "/lidas", json={"snapshot": token, "entradas": [str(bad)]}).status_code == 409
    assert web_qa.post(f"/chat/evolution/{cv2}/lidas", json=payload).status_code == 409
    assert web_qa.post(url + "/lidas", json={"snapshot": token, "entradas": ids + ids}).status_code == 409
    assert web_qa.post(url + "/favorita", json={"favorita": "true"}).status_code == 422
    assert web_qa.get(poll).json()["conversa"]["nao_lidas"] == 101

    assert web_qa.post(url + "/lidas", json=payload).json() == {"ok": True}
    assert web_qa.post(url + "/lidas", json=payload).json() == {"ok": True}
    assert web_qa.get(poll).json()["conversa"]["nao_lidas"] == 100
    assert web_qa.post(url + "/favorita", json={"favorita": True}).json() == {"favorita": True}
    assert web_qa.post(url + "/favorita", json={"favorita": True}).json() == {"favorita": True}
    assert web_qa.get(poll).json()["conversa"]["favorita"] is True
    assert 'data-ch-favorita="1"' in web_qa.get(url).text

    # Different session of the same operator cannot replay a signed snapshot.
    assert web_qa.post("/logout", follow_redirects=False).status_code == 303
    assert web_qa.post("/login", data={"login": web_qa.empresa.login, "senha": web_qa.empresa.senha},
                       follow_redirects=False).status_code == 303
    assert web_qa.post(url + "/lidas", json=payload).status_code == 409

    # A second administrator has independent unread/favorites.
    assert web_qa.post("/logout", follow_redirects=False).status_code == 303
    assert web_qa.post("/login", data={"login": login2, "senha": "seg123456"},
                       follow_redirects=False).status_code == 303
    other = web_qa.get(poll).json()["conversa"]
    assert other["nao_lidas"] == 101 and not other["favorita"]
    assert web_qa.post(url + "/lidas", json=payload).status_code == 409
    other_payload = {"snapshot": other["vistos_token"], "entradas": [ids[0]]}

    # Account rotation invalidates the authorized snapshot even within the same session.
    with env_commit(cid) as env:
        env.conn.execute("UPDATE wa_evo_conta SET ativo=false WHERE id=%s", (aid,))
        aid2 = account(env, cid, uid2)
        conversation(env, cid, aid2, "14155550125")
    assert web_qa.post(url + "/lidas", json=other_payload).status_code == 409
    assert web_qa.post(url + "/favorita", json={"favorita": True}).status_code == 404
    with env_commit(cid) as env:
        env.conn.execute("UPDATE core_user SET is_admin=false WHERE id=%s", (uid2,))
    assert web_qa.post(url + "/lidas", json=other_payload).status_code == 404
