"""Only synthetic provider payloads/identities; never a real network call."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_whatsapp import evolution_chat_receipts as R
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests.test_evolution_chat_transport import DEST, ORIGIN, ROW, Response

MID = "mock-receipt"
PID = ROW["id"]
DATA = {"keyId": MID, "remoteJid": DEST + "@s.whatsapp.net",
        "fromMe": True, "instanceId": PID, "status": "DELIVERY_ACK"}


@pytest.mark.parametrize(("changes","expected"), [
    ({}, (MID, DEST, 1)),
    ({"status":"READ"}, (MID, DEST, 2)),
    ({"status":"SERVER_ACK"}, None),
    ({"status":"PENDING"}, None),
    ({"status":"PLAYED"}, None),
    ({"status":"ERROR"}, None),
    ({"status":"DELETED"}, None),
    ({"status": [4]}, None),
    ({"status":4}, None),
    ({"fromMe":False}, None),
    ({"fromMe":1}, None),
    ({"instanceId":"other"}, None),
    ({"keyId":"../unsupported"}, None),
    ({"remoteJid":"1234567890@lid"}, None),
    ({"remoteJid":"123@g.us"}, None),
    ({"remoteJid":"status@broadcast"}, None),
    ({"remoteJidAlt":"1234567890@lid"}, None),
    ({"participant":"1234567890@s.whatsapp.net"}, None),
    ({"pollUpdates":[]}, None),
    ({"message":{}}, None),
])
def test_exact_contract(changes, expected):
    assert R.interpretar({**DATA, **changes}, PID) == expected


@pytest.mark.parametrize(("mid", "valid"), [
    ("A", True), ("A" * 255, True), ("A" * 256, True),
    ("A" * 257, False), ("", False), ("id com espaço", False),
    ("a\n", False), ("á", False), (None, False), ("Ab_09-", True),
])
def test_message_id_boundary_matches_database(mid, valid):
    result = R.interpretar({**DATA, "keyId":mid}, PID)
    assert bool(result) is valid


def test_default_off_no_sql(monkeypatch):
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_RECEIPTS", raising=False)
    assert not R.gravar(None, uuid4(), PID, DATA)


@pytest.mark.parametrize("rows", [[], [(uuid4(), "1234567890")],
                                  [(uuid4(), DEST), (uuid4(), DEST)]])
def test_no_known_exact_conversation_no_write(monkeypatch, rows):
    cid, aid = uuid4(), uuid4()
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_RECEIPTS", "1")
    def execute(sql, args):
        assert sql.startswith("SELECT DISTINCT") and args == (cid, aid, MID, MID)
        return SimpleNamespace(fetchall=lambda: rows)
    env = SimpleNamespace(company_id=cid, conn=SimpleNamespace(execute=execute))
    assert not R.gravar(env, aid, PID, DATA)


def test_existing_exact_webhook_upgrade_preserves_media():
    identity = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    target, secret = "https://callback.example.invalid/mock", "a" * 64
    previous = {"enabled": True, "url": target, "webhookByEvents": False,
                "webhookBase64": True, "events": ["MESSAGES_UPSERT"],
                "headers": {"x-mooduo-segredo": secret}}
    current = {**previous, "events": ["MESSAGES_UPSERT", "MESSAGES_UPDATE"]}
    responses = iter([previous, {}, current])
    calls = []
    def abrir(req, **_kwargs):
        calls.append(req)
        return Response(next(responses))
    T.configurar_recebimento(identity, "mock", target, secret, abrir=abrir, midia=True, recibos=True)
    import json
    assert [req.get_method() for req in calls] == ["GET", "POST", "GET"]
    assert json.loads(calls[1].data)["webhook"] == {
        "enabled": True, "url": target, "byEvents": False, "base64": True,
        "events": current["events"], "headers": previous["headers"]}
    for invalid in ({**previous, "url":"https://other.example.invalid"},
                    {**previous, "events":["MESSAGES_UPSERT","CONTACTS_UPDATE"]},
                    {**previous, "headers":{}}, {**previous, "enabled":False}):
        calls.clear()
        def abrir(req, **_kwargs):
            calls.append(req)
            return Response(invalid)
        with pytest.raises(T.ContratoErro):
            T.configurar_recebimento(identity, "mock", target, secret, abrir=abrir, midia=True, recibos=True)
        assert len(calls) == 1 and calls[0].get_method() == "GET"
    # Turning flags off does not change or downgrade the existing hook.
    for media, receipt in ((True, False), (False, True), (False, False)):
        calls.clear()
        def abrir(req, **_kwargs):
            calls.append(req)
            return Response(current)
        with pytest.raises(T.ContratoErro):
            T.configurar_recebimento(identity, "mock", target, secret, abrir=abrir, midia=media, recibos=receipt)
        assert len(calls) == 1 and calls[0].get_method() == "GET"


def test_receipt_monotonic_existing_item_and_rls(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_settings import models as S
    from mooduo.addons.mooduo_whatsapp import evolution_chat as C
    from mooduo.orm import Environment
    from tests.msg_helpers import como, usuario

    cid = companies["A"]
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", "pilot")
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_RECEIPTS", "1")
    ident = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    monkeypatch.setattr(T, "verificar", lambda *_a, **_k: ident)
    with make_env("A", allowed="AB") as env:
        S.set_values(env, {"servicos.wa_provedor": "evolution", "servicos.wa_url": ORIGIN,
                           "servicos.wa_instancia": "pilot", "servicos.wa_chave": "mock"})
        e = como(env, usuario(env, "evo.receipt.admin", cid, admin=True))
        aid = C.vincular(e, confirmar=True)
        cv = C.iniciar_numero(e, DEST)
        secret = C.segredo_webhook(e)
        item, _ = C.reservar(e, cv, uuid4(), "sintetico", consentimento=True)
        assert C._claim(e, cv, item)
        payload = {"event":"messages.update", "instance":"pilot", "sender":ROW["ownerJid"], "data":DATA}
        def receber(changes, supplied=secret):
            incoming = Environment(env.conn, user_id=None, company_id=cid, company_ids=[cid])
            incoming.apply_db_context()
            try:
                return C.receber(incoming, aid, supplied, {**payload, "data": {**DATA, **changes}})
            finally:
                e.apply_db_context()
        # An uncertain dispatch has no provider ID; receipt must not falsely confirm it.
        assert not receber({})
        assert not C.ficha(e, cv)["bloqueado"]
        assert C.ficha(e, cv)["mensagens"][0]["estado"] == "incerto"
        C._finalizar(e, item, "aceito", MID)
        assert all(m["recibo"] == "" for m in C.ficha(e, cv)["mensagens"])
        assert not receber({}, "0"*64)
        assert not receber({"remoteJid":"1234567890@s.whatsapp.net"})
        assert not receber({"instanceId":"different"})
        assert receber({})
        assert C.ficha(e, cv)["mensagens"][0]["recibo"] == "entregue"
        assert receber({"status":"READ"})
        assert receber({})
        assert receber({"status":"READ"})
        m = C.ficha(e, cv)["mensagens"][0]
        assert m["recibo"] == "lida" and m["estado"] == "aceito"
        assert env.conn.execute("SELECT count(*) FROM wa_evo_recibo").fetchone()[0] == 1
        assert not receber({"keyId":"foreign-id"})
        uncertain, _ = C.reservar(e, cv, uuid4(), "outro", consentimento=False)
        claim = C._claim(e, cv, uncertain)
        C._marcar_terminal(e, cv, uncertain, claim.token)
        assert C.registrar_conferencia(e, cv, uncertain, uncertain, confirmar=True)
        assert not receber({"keyId":"unknown-manual", "status":"READ"})
        m2 = next(m for m in C.ficha(e, cv)["mensagens"] if m["id"] == str(uncertain))
        assert m2["recibo"] == "" and m2["estado"] == "resolvido_manual"
        b = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]])
        b.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM wa_evo_recibo").fetchone()[0] == 0
        assert not C.receber(b, aid, secret, payload)
        e.apply_db_context()
        monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_RECEIPTS")
        assert all(m["recibo"] == "" for m in C.ficha(e, cv)["mensagens"])
        assert not receber({"status":"READ"})
        # Test the live migration's CHECK, not a duplicate Python expression.
        from psycopg.errors import CheckViolation, NotNullViolation
        sql = """INSERT INTO wa_evo_recibo(company_id,conta_id,conversa_id,id_externo,nivel)
                 VALUES (%s,%s,%s,%s,1)"""
        for valid in ("A", "A"*255, "A"*256, "Ab_09-"):
            env.conn.execute(sql, (cid, aid, cv, valid))
        for invalid in ("", "A"*257, "id com espaço", "a\n", "á"):
            with pytest.raises(CheckViolation), env.conn.transaction():
                env.conn.execute(sql, (cid, aid, cv, invalid))
        with pytest.raises(NotNullViolation), env.conn.transaction():
            env.conn.execute(sql, (cid, aid, cv, None))
