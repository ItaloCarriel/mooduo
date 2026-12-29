"""Pure tests for authorization snapshot and strict local inbox input."""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from itsdangerous import TimestampSigner

from mooduo.web import evolution_inbox as inbox

SECRET = "synthetic-signing-key"
SCOPE = (uuid4(), uuid4(), uuid4())
CV = uuid4()
IDS = [str(uuid4()), str(uuid4())]
SESSION = {"uid": str(SCOPE[2]), "csrf": "csrf-synthetic-session"}


def test_snapshot_binds_session_active_scope_and_exact_subset(monkeypatch):
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: 10000)
    token = inbox.snapshot(SESSION, SCOPE, CV, IDS, secret=SECRET)
    assert inbox.verificar_snapshot(SESSION, SCOPE, CV, token, IDS[1:], secret=SECRET) == IDS[1:]
    for session, scope, cv, ids in [
        ({**SESSION, "csrf": "other-session"}, SCOPE, CV, IDS),
        ({**SESSION, "uid": str(uuid4())}, SCOPE, CV, IDS),
        (SESSION, (uuid4(), SCOPE[1], SCOPE[2]), CV, IDS),
        (SESSION, (SCOPE[0], uuid4(), SCOPE[2]), CV, IDS),
        (SESSION, SCOPE, uuid4(), IDS),
        (SESSION, SCOPE, CV, [str(uuid4())]),
        (SESSION, SCOPE, CV, []),
        (SESSION, SCOPE, CV, IDS + IDS),
    ]:
        with pytest.raises(ValueError):
            inbox.verificar_snapshot(session, scope, cv, token, ids, secret=SECRET)
    with pytest.raises(ValueError):
        inbox.verificar_snapshot(SESSION, SCOPE, CV, token + "a", IDS, secret=SECRET)
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: 10000 + inbox.SNAPSHOT_TTL + 1)
    with pytest.raises(ValueError):
        inbox.verificar_snapshot(SESSION, SCOPE, CV, token, IDS, secret=SECRET)


@pytest.mark.parametrize("bad", [None, {}, "abc", [str(uuid4())] * 2, [1], ["not-a-uuid"],
                                 [str(uuid4()) for _ in range(101)]])
def test_snapshot_rejects_invalid_ids(bad):
    with pytest.raises(ValueError):
        inbox.snapshot(SESSION, SCOPE, CV, bad, secret=SECRET)


def request(headers, session=SESSION, chunks=()):
    async def stream():
        for chunk in chunks:
            yield chunk
    return SimpleNamespace(headers=headers, scope={"headers": [(k.encode(), v.encode()) for k,v in headers.items()]},
                           session=session, stream=stream)


def test_csrf_fails_closed_even_if_middleware_off():
    valid = {"x-csrf-token": SESSION["csrf"], "host": "synthetic.invalid",
             "origin": "https://synthetic.invalid", "sec-fetch-site": "same-origin"}
    inbox.exigir_csrf(request(valid))
    for change in [{"x-csrf-token": ""}, {"origin": "https://foreign.invalid"},
                   {"origin": "null"}, {"sec-fetch-site": "cross-site"}, {"authorization": "Bearer synthetic"}]:
        with pytest.raises(HTTPException) as exc:
            inbox.exigir_csrf(request({**valid, **change}))
        assert exc.value.status_code == 403


@pytest.mark.parametrize(("content", "status"), [
    (b'{"favorita":true,"favorita":false}', 422),
    (b'{"favorita":true,"company":"other"}', 422),
    (b'{"favorita":', 422),
    (b' ' * (inbox.MAX_BODY + 1), 413),
])
def test_bounded_strict_json(content, status):
    with pytest.raises(HTTPException) as exc:
        asyncio.run(inbox.ler_json(request({"content-type": "application/json"}, chunks=(content,)), ("favorita",)))
    assert exc.value.status_code == status


def test_flag_off_no_database_or_mutation(monkeypatch):
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_LOCAL_STATE", raising=False)
    assert not inbox.habilitado(None)
    with pytest.raises(HTTPException) as e:
        inbox.favoritar(None, CV, True)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        inbox.marcar_visiveis(None, request({}), CV, "synthetic", IDS)
    assert e.value.status_code == 404
