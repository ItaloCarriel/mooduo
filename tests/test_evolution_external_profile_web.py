"""Synthetic HTTP/PG: hydrate pre-existing chat without retrieving agenda/messages."""
from uuid import uuid4

from mooduo import db
from mooduo.config import settings
from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_whatsapp import evolution_chat_profiles as P
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests.qa_helpers import env_commit, empresa_isolada, web_qa  # noqa: F401
from tests.test_evolution_chat_media import png
from tests.test_evolution_chat_transport import ORIGIN, ROW, Response


def test_external_profile_existing_chat_is_scoped_and_cache_only_on_poll(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", "pilot")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_CALLBACK_ORIGIN", "https://callback.example.invalid")
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    monkeypatch.delenv(P.FLAG, raising=False)
    ident = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    monkeypatch.setattr(T, "verificar", lambda *_a, **_k: ident)
    monkeypatch.setattr(T, "configurar_recebimento", lambda *a: None)
    calls = []

    def snapshot(origin, instance, number, key, expected_ref):
        # Competing DB connection sees the committed claim before network starts.
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            assert env.conn.execute(
                "SELECT count(*) FROM wa_evo_perfil_cache WHERE estado='consultando' AND company_id=%s", (cid,)
            ).fetchone()[0] == 1
        assert (origin, instance, expected_ref) == (ORIGIN, "pilot", ident.conta_ref)
        calls.append(number)
        return "Nome externo sintético", png()

    monkeypatch.setattr(P.transport, "snapshot", snapshot)
    with env_commit(cid) as env:
        segmentos._gravar(env.conn, cid, "mooduo_whatsapp", True, "manual")
        segmentos.limpar_cache()
        S.set_values(env, {"servicos.wa_provedor": "evolution", "servicos.wa_url": ORIGIN,
                           "servicos.wa_instancia": "pilot", "servicos.wa_chave": "mock"})
        env.conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (uid,))
    assert web_qa.post("/chat/evolution/vincular", data={"confirmar": "1"}, follow_redirects=False).status_code == 303
    link = web_qa.post("/chat/evolution/novo", data={"numero": "+14155550100"},
                       follow_redirects=False).headers["location"]
    conversation = link.split("/")[-1]
    assert web_qa.get("/chat/evolution/estado").json()["resumo"]["conversas"][0]["nome"] == ""
    assert web_qa.post(link + "/perfil", data={}).status_code == 404 and not calls
    monkeypatch.setattr(settings, "scheduler_interval_seconds", 0)
    monkeypatch.setenv(P.FLAG, "1")
    monkeypatch.setattr(P, "_last_cleanup", None)
    assert web_qa.post(link + "/perfil", data={}).status_code == 404 and not calls
    assert P.purge()  # the retention SQL succeeds without general automation
    monkeypatch.setattr(P, "_last_cleanup", (cid, P.time.monotonic()))
    assert P.enabled()
    assert web_qa.get("/chat/evolution/estado").json()["resumo"]["conversas"][0]["perfil_pendente"] is True
    assert web_qa.get(link + "/foto").status_code == 404
    assert web_qa.post(f"/chat/evolution/{uuid4()}/perfil", data={}).status_code == 404 and not calls
    web_qa.sem_csrf_auto = True
    try:
        assert web_qa.post(link + "/perfil", data={}).status_code == 403 and not calls
    finally:
        web_qa.sem_csrf_auto = False
    reply = web_qa.post(link + "/perfil", data={})
    assert reply.status_code == 200 and reply.json() == {"atualizado": True}
    assert calls == ["14155550100"]
    response = web_qa.get("/chat/evolution/estado?conversa=" + conversation)
    row = response.json()["resumo"]["conversas"][0]
    assert row["nome"] == "Nome externo sintético" and row["perfil_pendente"] is False
    assert row["foto"].startswith(link + "/foto?v=")
    assert response.json()["conversa"]["foto"] == row["foto"]
    photo = web_qa.get(row["foto"])
    assert photo.status_code == 200 and photo.content == png()
    assert photo.headers["x-content-type-options"] == "nosniff" and "no-store" in photo.headers["cache-control"]
    assert web_qa.post(link + "/perfil", data={}).json() == {"atualizado": False}
    assert calls == ["14155550100"]
    # Expired bytes are not served even before the independent cleanup tick.
    with env_commit(cid) as env:
        env.conn.execute(
            """UPDATE wa_evo_perfil_cache SET consultado_em=clock_timestamp()-interval '2 hours',
               expira_em=clock_timestamp()-interval '1 hour 1 second' WHERE conversa_id=%s""",
            (conversation,))
    assert web_qa.get(link + "/foto").status_code == 404
    assert web_qa.get("/chat/evolution/estado").json()["resumo"]["conversas"][0]["perfil_pendente"]
    P.purge()
    with env_commit(cid) as env:
        assert env.conn.execute("SELECT count(*) FROM wa_evo_perfil_cache WHERE company_id=%s", (cid,)).fetchone()[0] == 0
        env.conn.execute("UPDATE core_user SET is_admin=false WHERE id=%s", (uid,))
    assert web_qa.post(link + "/perfil", data={}).status_code == 404
    assert calls == ["14155550100"]


def test_lifespan_retention_independent_of_business_scheduler(empresa_isolada, monkeypatch):  # noqa: F811
    import time

    from fastapi.testclient import TestClient

    from mooduo.web import app as W

    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(empresa_isolada.id))
    monkeypatch.setenv(P.FLAG, "1")
    monkeypatch.setattr(P, "_last_cleanup", None)
    monkeypatch.setattr(settings, "scheduler_interval_seconds", 0)
    monkeypatch.setattr(settings, "relay_interval_seconds", 0)
    business_calls = []
    monkeypatch.setattr(W, "_scheduler_loop", lambda *_: business_calls.append("scheduler"))
    monkeypatch.setattr(W, "_relay_loop", lambda *_: business_calls.append("relay"))
    with TestClient(W.app):
        deadline = time.monotonic() + 10
        while not P.enabled() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert P.enabled()
        assert not business_calls
    assert not P.enabled()
