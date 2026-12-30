"""HTTP tests of the native pilot; real external connections are impossible in this fixture."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

from mooduo import db
from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests.qa_helpers import env_commit, empresa_isolada, web_qa  # noqa: F401
from tests.test_evolution_chat_media import SILENCE, data, png
from tests.test_evolution_chat_transport import DEST, ORIGIN, ROW, Response


def test_native_chat_routes_and_incoming_poll(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", "pilot")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_CALLBACK_ORIGIN", "https://callback.example.invalid")
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    ident = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    monkeypatch.setattr(T, "verificar", lambda *_a, **_k: ident)
    hooks, sends = [], []
    monkeypatch.setattr(T, "configurar_recebimento", lambda *a: hooks.append(a[2]))

    def send(*args):
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            assert env.conn.execute(
                "SELECT count(*) FROM wa_evo_item WHERE disparada_em IS NOT NULL AND envio_estado='incerto' AND corpo=%s",
                (args[3],)).fetchone()[0] == 1
        sends.append(args[2:])
        if args[3] == "ambíguo sintético":
            raise RuntimeError("resultado desconhecido sintético")
        return "mock-new-send" if args[3] == "mensagem independente" else "mock-send"

    monkeypatch.setattr(T, "enviar", send)
    with env_commit(cid) as env:
        segmentos._gravar(env.conn, cid, "mooduo_whatsapp", True, "manual")
        segmentos.limpar_cache()
        S.set_values(env, {"servicos.wa_provedor": "evolution", "servicos.wa_url": ORIGIN,
                           "servicos.wa_instancia": "pilot", "servicos.wa_chave": "mock"})
    assert web_qa.get("/chat/evolution/estado").status_code == 404
    assert web_qa.post("/chat/evolution/novo", data={"numero": DEST}, follow_redirects=False).status_code == 303
    with env_commit(cid) as env:
        env.conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (uid,))
    web_qa.sem_csrf_auto = True
    try:
        r = web_qa.post("/chat/evolution/vincular", data={"confirmar": "1"}, follow_redirects=False)
        assert r.status_code == 403 and not hooks
    finally:
        web_qa.sem_csrf_auto = False
    assert web_qa.post("/chat/evolution/vincular", data={"confirmar": "1"}, follow_redirects=False).status_code == 303
    assert len(hooks) == 1
    pagina = web_qa.get("/chat/evolution")
    assert "Registrar autorizações de contato" in pagina.text
    token = re.search(r'name="evo_csrf" value="([^"]+)"', pagina.text)[1]
    r = web_qa.post("/chat/evolution/autorizacoes", data={"numeros": "+14155550112", "confirmar": "1"}, follow_redirects=False)
    assert r.status_code == 403
    r = web_qa.post("/chat/evolution/autorizacoes", data={"numeros": "+14155550112", "confirmar": "1", "evo_csrf": token}, follow_redirects=False)
    assert r.status_code == 303
    r = web_qa.post("/chat/evolution/novo", data={"numero": "+14155550112"}, follow_redirects=False)
    assert 'data-evo-consentido="1"' in web_qa.get(r.headers["location"]).text
    assert not sends
    with env_commit(cid) as env:
        customer = env["core.parceiro"].create({"nome": "Cliente escolha sintético", "company_id": cid,
                                                "eh_cliente": True, "telefone": DEST,
                                                "telefone_2": "+1 415 555 0102", "foto": png()}).id
    listed = web_qa.get("/chat/evolution/clientes?q=escolha")
    assert listed.status_code == 200 and listed.json()["clientes"] == [
        {"id": str(customer), "nome": "Cliente escolha sintético"}]
    phones = web_qa.get(f"/chat/evolution/clientes/{customer}")
    assert phones.status_code == 200 and len(phones.json()["telefones"]) == 2
    invalid = web_qa.post("/chat/evolution/novo", data={"parceiro": str(customer), "campo": "telefone",
                                                      "numero": "+14155550199"}, follow_redirects=False)
    assert invalid.headers["location"] == "/chat/evolution"
    chosen = web_qa.post("/chat/evolution/novo", data={"parceiro": str(customer), "campo": "telefone_2"},
                         follow_redirects=False)
    assert chosen.status_code == 303
    assert "+14155550102" in web_qa.get(chosen.headers["location"]).text
    photo_url = chosen.headers["location"] + "/foto"
    photo = web_qa.get(photo_url)
    assert photo.status_code == 200 and photo.content == png()
    assert "no-store" in photo.headers["cache-control"] and photo.headers["x-content-type-options"] == "nosniff"
    assert photo_url in web_qa.get(chosen.headers["location"]).text
    r = web_qa.post("/chat/evolution/novo", data={"numero": "+14155550100"}, follow_redirects=False)
    assert r.status_code == 303
    link = r.headers["location"]
    assert link.startswith("/chat/evolution/")
    page = web_qa.get(link)
    assert page.status_code == 200
    # First contact: consent is contextual, not a permanently visible checkbox.
    composer = re.search(r'<form\b[^>]*id="evo-composer"[^>]*>(.*?)</form>', page.text, re.S)
    assert composer and 'data-evo-consentido="0"' in composer[0]
    assert 'name="consentimento" value=""' in composer[1]
    assert 'type="checkbox"' not in composer[1]
    dialog = re.search(r'<dialog\b[^>]*id="evo-consent-dialog"[^>]*>(.*?)</dialog>', page.text, re.S)
    assert dialog and not re.search(r'\sopen(?:\s|=|$)', dialog[0].split(">", 1)[0])
    assert 'Confirmar primeiro envio' in dialog[1]
    assert 'id="evo-consent-confirm" type="checkbox" autocomplete="off">' in dialog[1]
    assert 'id="evo-consent-submit" disabled' in dialog[1]
    assert 'Autorização do destinatário confirmada' not in composer[1]
    nonce = re.search(r'name="chave" value="([0-9a-f-]{36})"', page.text)[1]
    r = web_qa.post(link + "/mensagens", data={"chave": nonce, "corpo": "manual"}, follow_redirects=False)
    assert r.status_code == 303 and not sends
    r = web_qa.post(link + "/mensagens", data={"chave": nonce, "corpo": "manual", "consentimento": "1"}, follow_redirects=False)
    assert r.status_code == 303 and sends == [("14155550100", "manual")]
    web_qa.post(link + "/mensagens", data={"chave": nonce, "corpo": "manual"}, follow_redirects=False)
    assert len(sends) == 1
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        secret = C.segredo_webhook(env)
    webhook = hooks[0].split(".invalid", 1)[1]
    payload = {"event": "messages.upsert", "instance": "pilot", "sender": ROW["ownerJid"],
               "data": {"messageType": "conversation", "pushName": "<Contato sintético>", "messageTimestamp": int(time.time()),
                        "key": {"fromMe": False, "id": "incoming", "remoteJid": DEST + "@s.whatsapp.net"},
                        "message": {"conversation": "Nova mensagem"}}}
    # No unauthenticated writes; duplicate receipt is idempotent.
    assert web_qa.post(webhook, json=payload, headers={"x-mooduo-segredo": "0" * 64}).status_code == 403
    assert web_qa.post(webhook, json=payload, headers={"x-mooduo-segredo": secret}).status_code == 200
    assert web_qa.post(webhook, json=payload, headers={"x-mooduo-segredo": secret}).status_code == 200
    poll = web_qa.get("/chat/evolution/estado")
    assert poll.status_code == 200 and "no-store" in poll.headers["cache-control"]
    rows = poll.json()["resumo"]["conversas"]
    assert len(rows) == 4
    found = next(row for row in rows if row["numero"] == "+" + DEST)
    detail = web_qa.get("/chat/evolution/estado?conversa=" + found["id"]).json()
    assert len(detail["conversa"]["mensagens"]) == 1
    assert detail["conversa"]["mensagens"][0]["corpo"] == "Nova mensagem"
    assert found["nome"] == "<Contato sintético>" and not found["foto"]
    assert detail["conversa"]["nome"] == "<Contato sintético>"
    assert web_qa.get("/chat/evolution/" + found["id"] + "/foto").status_code == 404
    assert "&lt;Contato sintético&gt;" in web_qa.get("/chat/evolution/" + found["id"]).text

    # A reply addressed by LID with alternate PN must land in the existing outgoing conversation, not a duplicate.
    reply = {**payload, "data": {**payload["data"], "messageType": "extendedTextMessage",
             "key": {"fromMe": False, "id": "reply-lid", "remoteJid": "123456789012345@lid",
                     "remoteJidAlt": "14155550100@s.whatsapp.net"},
             "message": {"extendedTextMessage": {"text": "Resposta sintética"}}}}
    missing_alt = {**reply, "data": {**reply["data"], "key": {**reply["data"]["key"], "remoteJidAlt": None}}}
    assert web_qa.post(webhook, json=missing_alt, headers={"x-mooduo-segredo": secret}).status_code == 403
    assert web_qa.post(webhook, json=reply, headers={"x-mooduo-segredo": secret}).status_code == 200
    assert web_qa.post(webhook, json=reply, headers={"x-mooduo-segredo": secret}).status_code == 200
    state = web_qa.get("/chat/evolution/estado?conversa=" + link.rsplit("/", 1)[1]).json()
    assert len(state["resumo"]["conversas"]) == 4
    assert [m["corpo"] for m in state["conversa"]["mensagens"]] == ["manual", "Resposta sintética"]
    assert state["conversa"]["consentido"] is True

    # Text sent from the connected phone appears in the same view, without operator/ack inference.
    phone_send = {**reply, "data": {**reply["data"], "key": {**reply["data"]["key"],
                   "fromMe": True, "id": "phone-send"}, "pushName": "Conta própria",
                   "message": {"extendedTextMessage": {"text": "Mensagem celular sintética"}}}}
    assert web_qa.post(webhook, json=phone_send, headers={"x-mooduo-segredo": secret}).status_code == 200
    assert web_qa.post(webhook, json=phone_send, headers={"x-mooduo-segredo": secret}).status_code == 200
    # The provider echo of the accepted Mooduo send is not another visible message.
    ack_echo = {**phone_send, "data": {**phone_send["data"], "key": {**phone_send["data"]["key"],
                "id": "mock-send"}, "message": {"extendedTextMessage": {"text": "manual"}}}}
    assert web_qa.post(webhook, json=ack_echo, headers={"x-mooduo-segredo": secret}).status_code == 200
    state = web_qa.get("/chat/evolution/estado?conversa=" + link.rsplit("/", 1)[1]).json()
    messages = state["conversa"]["mensagens"]
    assert len(messages) == 3
    external = next(m for m in messages if m["corpo"] == "Mensagem celular sintética")
    assert external["direcao"] == "saida" and external["origem"] == "whatsapp" and not external["estado"]
    assert [m["quando"] for m in messages] == sorted(m["quando"] for m in messages)
    assert "Mensagem celular sintética" in web_qa.get(link).text
    assert state["conversa"]["nome"] == "<Contato sintético>"

    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", "1")
    headers = {"x-mooduo-segredo": secret}
    for mid, direction, fixture in [
        ("img-test", False, data(raw=png())),
        ("audio-test", True, data("audioMessage", SILENCE, "audio/ogg; codecs=opus")),
        ("missing-test", False, data()),
    ]:
        event = {**reply, "data": {**reply["data"], **fixture,
                 "key": {**reply["data"]["key"], "fromMe": direction, "id": mid}}}
        assert web_qa.post(webhook, json=event, headers=headers).status_code == 200
        assert web_qa.post(webhook, json=event, headers=headers).status_code == 200
    state = web_qa.get("/chat/evolution/estado?conversa=" + link.rsplit("/", 1)[1]).json()
    items = [m for m in state["conversa"]["mensagens"] if m["midia"]]
    assert len(items) == 3
    picture = next(m for m in items if m["midia"]["tipo"] == "imagem" and m["midia"]["url"])
    audio = next(m for m in items if m["midia"]["tipo"] == "audio")
    missing = next(m for m in items if not m["midia"]["url"])
    assert missing["midia"]["estado"] == "indisponivel" and audio["origem"] == "whatsapp"
    assert "base64" not in str(items) and "never.example" not in str(items)
    url = picture["midia"]["url"]
    image = web_qa.get(url)
    assert image.status_code == 200 and image.content == png()
    assert image.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in image.headers["cache-control"] and "sandbox" in image.headers["content-security-policy"]
    head = web_qa.head(url)
    assert head.status_code == 200 and int(head.headers["content-length"]) == len(png())
    audio_url = audio["midia"]["url"]
    part = web_qa.get(audio_url, headers={"Range": "bytes=0-7"})
    assert part.status_code == 206 and part.content == SILENCE[:8]
    assert web_qa.get(audio_url, headers={"Range": "bytes=999999-"}).status_code == 416
    assert web_qa.get(url.rsplit("/", 1)[0] + "/" + str(uuid4())).status_code == 404
    rendered = web_qa.get(link).text
    assert "<audio " in rendered and "preload=\"none\"" in rendered and url in rendered
    assert web_qa.post(webhook, content=b"{}", headers={"x-mooduo-segredo": "0" * 64, "Content-Length": "99999999"}).status_code == 403
    assert web_qa.post(webhook, content=b"{}", headers={**headers, "Content-Length": "99999999"}).status_code == 413
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", "0")
    assert web_qa.get(url).status_code == 404


    # New prospective timeout: provider mock returns an error, terminal token commits.
    created = web_qa.post("/chat/evolution/novo", data={"numero": "+14155550109"}, follow_redirects=False)
    review_link = created.headers["location"]
    draft_page = web_qa.get(review_link)
    draft_nonce = re.search(r'name="chave" value="([0-9a-f-]{36})"', draft_page.text)[1]
    reply = web_qa.post(review_link + "/mensagens",
                        data={"chave": draft_nonce, "corpo": "ambíguo sintético", "consentimento": "1"},
                        follow_redirects=False)
    assert reply.status_code == 303
    review_id = review_link.rsplit("/", 1)[1]
    state = web_qa.get("/chat/evolution/estado?conversa=" + review_id).json()["conversa"]
    m = state["mensagens"][0]
    assert not state["bloqueado"] and m["estado"] == "incerto" and m["conferencia"]
    assert "Registrar conferência" in web_qa.get(review_link).text
    # The composer remains enabled. A distinct send has an independent nonce and
    # does not resolve/retry the original provider timeout.
    assert 'data-evo-bloqueado="0"' in web_qa.get(review_link).text
    duplicate_nonce = str(uuid4())
    web_qa.post(review_link + "/mensagens", data={"chave": duplicate_nonce, "corpo": "ambíguo sintético"},
                follow_redirects=False)
    assert sends.count(("14155550109", "ambíguo sintético")) == 1
    new_nonce = str(uuid4())
    web_qa.post(review_link + "/mensagens", data={"chave": new_nonce, "corpo": "mensagem independente"},
                follow_redirects=False)
    web_qa.post(review_link + "/mensagens", data={"chave": new_nonce, "corpo": "mensagem independente"},
                follow_redirects=False)
    assert sends.count(("14155550109", "mensagem independente")) == 1
    state = web_qa.get("/chat/evolution/estado?conversa=" + review_id).json()["conversa"]
    by_id = {row["id"]: row for row in state["mensagens"]}
    assert by_id[m["id"]]["estado"] == "incerto"
    assert next(row for row in state["mensagens"] if row["corpo"] == "mensagem independente")["estado"] == "aceito"
    action = review_link + "/mensagens/" + m["id"] + "/conferencia"
    fields = {"chave": m["id"], "confirmar": "1"}
    web_qa.sem_csrf_auto = True
    try:
        assert web_qa.post(action, data=fields, follow_redirects=False).status_code == 403
    finally:
        web_qa.sem_csrf_auto = False
    assert web_qa.post(action, data={"chave": m["id"]}, follow_redirects=False).status_code == 303
    state = web_qa.get("/chat/evolution/estado?conversa=" + review_id).json()["conversa"]
    assert not state["bloqueado"] and next(row for row in state["mensagens"] if row["id"] == m["id"])["estado"] == "incerto"
    # Both transactions contend for the same account lock, so only one writes the attestation.
    def confer(_):
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
            return C.registrar_conferencia(env, UUID(review_id), UUID(m["id"]), UUID(m["id"]), confirmar=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(confer, range(2))) == [False, True]
    assert web_qa.post(action, data=fields, follow_redirects=False).status_code == 303
    state = web_qa.get("/chat/evolution/estado?conversa=" + review_id).json()["conversa"]
    resolved = next(row for row in state["mensagens"] if row["id"] == m["id"])
    assert not state["bloqueado"] and resolved["estado"] == "resolvido_manual"
    assert not resolved["conferencia"]
    assert "Conferida manualmente" in web_qa.get(review_link).text
    # The original form nonce cannot ever call the provider again.
    assert web_qa.post(review_link + "/mensagens", data={"chave": draft_nonce, "corpo": "ambíguo sintético"},
                       follow_redirects=False).status_code == 303
    assert sends.count(("14155550109", "ambíguo sintético")) == 1
