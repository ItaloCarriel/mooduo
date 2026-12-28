"""Synthetic provider responses and transaction doubles; no real traffic."""
import json
from contextlib import contextmanager
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T

ORIGIN = "https://evo.example.invalid"
OWNER = "5569999990001@s.whatsapp.net"
DEST = "5569999990002"
ROW = {"id": "dummy-id", "name": "pilot", "connectionStatus": "open", "ownerJid": OWNER}


class Response:
    status = 200

    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def read(self, size):
        return self.payload[:size]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_strict_fetch_and_post(monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    requests = []

    def abrir(req, timeout):
        requests.append((req.method, req.full_url, req.data))
        return Response([ROW] if req.method == "GET" else
                        {"key": {"id": "mock-message", "fromMe": True, "remoteJid": DEST + "@s.whatsapp.net"}})

    ident = T.verificar(ORIGIN, "dummy-key", "pilot", abrir=abrir)
    assert ident.owner_ref == T.owner_ref(OWNER)
    assert T.enviar(ident, "dummy-key", DEST, "hello", abrir=abrir) == "mock-message"
    assert requests[0][:2] == ("GET", ORIGIN + "/instance/fetchInstances?instanceName=pilot")
    assert requests[1][:2] == ("POST", ORIGIN + "/message/sendText/pilot")
    assert json.loads(requests[1][2]) == {"number": DEST, "text": "hello"}


@pytest.mark.parametrize("response", [[], [ROW, ROW], {"instance": ROW},
    [{**ROW, "name": "other"}], [{**ROW, "connectionStatus": "close"}],
    [{**ROW, "ownerJid": "fake@g.us"}], [{**ROW, "id": None}]])
def test_fetch_must_be_exact_single_open_instance(response):
    with pytest.raises(T.ContratoErro):
        T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response(response))


@pytest.mark.parametrize("url", ["http://evo.example.invalid", "https://u:p@evo.example.invalid",
                                  ORIGIN + "/api", ORIGIN + "?x=1", ORIGIN + "#f", ORIGIN + ":8080"])
def test_origin_rejects_paths_userinfo(url):
    with pytest.raises(T.ContratoErro):
        T.origin(url)


@pytest.mark.parametrize("response", [{"key": {"id": "fake"}}, {"ok": True},
    {"key": {"id": "fake", "fromMe": False, "remoteJid": DEST + "@s.whatsapp.net"}},
    {"key": {"id": "fake", "fromMe": True, "remoteJid": OWNER}}])
def test_ack_must_explicitly_match_recipient(monkeypatch, response):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    ident = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    with pytest.raises(T.ContratoErro):
        T.enviar(ident, "mock", DEST, "hello", abrir=lambda *_a, **_k: Response(response))


def test_no_post_when_gate_off(monkeypatch):
    monkeypatch.delenv("MOODUO_WHATSAPP_ENVIO_REAL", raising=False)
    ident = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    with pytest.raises(T.ContratoErro):
        T.enviar(ident, "mock", DEST, "hello", abrir=lambda *_a, **_k: pytest.fail("unexpected network"))


@pytest.mark.parametrize("number", ["fake69999990000", "69999990000 ext2", "000000000000", "", None])
def test_phone_rejects_arbitrary_text(number):
    with pytest.raises(C.ChatErro):
        C.telefone(number)


@pytest.mark.parametrize("failure", [None, "reserve", "claim", "post", "finalize"])
def test_post_only_after_committed_claim(monkeypatch, failure):
    events = []
    stage = ["reserve", "claim", "finalize"]
    claim = C.Claim(None, "mock", DEST, "hello")

    @contextmanager
    def factory():
        name = stage.pop(0)
        events.append("begin-" + name)
        yield None
        if name == failure:
            raise RuntimeError("synthetic failed commit")
        events.append("commit-" + name)

    monkeypatch.setattr(C, "reservar", lambda *_a, **_k: (uuid4(), "incerto"))
    monkeypatch.setattr(C, "_claim", lambda *_a: claim)
    monkeypatch.setattr(C, "_finalizar", lambda *_a: None)

    def post(*_):
        assert events[-1] == "commit-claim"
        events.append("post")
        if failure == "post":
            raise RuntimeError("synthetic timeout")
        return "mock"

    monkeypatch.setattr(T, "enviar", post)
    if failure in ("reserve", "claim"):
        with pytest.raises(RuntimeError):
            C._enviar(factory, uuid4(), uuid4(), "hello", consentimento=True)
        assert "post" not in events
    else:
        assert C._enviar(factory, uuid4(), uuid4(), "hello", consentimento=True) == (
            "aceito" if failure is None else "incerto")
        assert events.count("post") == 1

@pytest.mark.parametrize(("given", "expected"), [
    ("+1 (415) 555-0100", "14155550100"),
    ("+351 912345678", "351912345678"),
    ("(69) 99999-0002", DEST),
    ("+675 1234567", "6751234567"),
])
def test_any_number_explicit_country_or_brazil(given, expected):
    assert C.telefone(given) == expected

def test_hook_config_single_post_verified_and_no_override():
    ident = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    target = "https://callback.example.invalid/webhooks/whatsapp/evolution-chat/mock"
    secret = "a" * 64
    result = {"enabled": True, "url": target, "webhookByEvents": False, "webhookBase64": False,
              "events": ["MESSAGES_UPSERT"], "headers": {"x-mooduo-segredo": secret}}
    calls = []

    def abrir(req, timeout):
        calls.append(req.method)
        if len(calls) == 1:
            return Response(None)
        if req.method == "POST":
            assert json.loads(req.data) == {"webhook": result}
        return Response(result)

    T.configurar_recebimento(ident, "mock", target, secret, abrir=abrir)
    assert calls == ["GET", "POST", "GET"]
    calls.clear()

    def other(req, timeout):
        calls.append(req.method)
        return Response({**result, "url": "https://other.example.invalid"})

    with pytest.raises(T.ContratoErro):
        T.configurar_recebimento(ident, "mock", target, secret, abrir=other)
    assert calls == ["GET"]


def test_eligible_phone_fields_deduplicate_and_ignore_invalid():
    class Partner:
        _fields = {"telefone", "telefone_2"}
        telefone = "+55 69 99999-0002"
        telefone_2 = "(69) 99999-0002"

    assert list(C._telefones_validos(Partner)) == ["telefone"]
    Partner.telefone_2 = "+1 415 555 0101"
    assert list(C._telefones_validos(Partner)) == ["telefone", "telefone_2"]
    Partner.telefone = "not-a-phone"
    assert list(C._telefones_validos(Partner)) == ["telefone_2"]
