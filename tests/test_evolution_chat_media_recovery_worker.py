"""Synthetic worker sequencing, provider calls and stop/fence tests."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_worker as worker
from tests.test_evolution_chat_media_recovery_lab import ACCOUNT, NOW, OGG, fixture
from tests.test_evolution_chat_media_recovery_transport_lab import Response


def _mock_worker(monkeypatch):
    cid, aid, cv, item, token = [uuid4() for _ in range(5)]
    event, source, result = fixture("audioMessage", OGG, "audio/ogg", True)
    evidence = worker.proof.evidence_from_authenticated_event(ACCOUNT, event, now=NOW)
    ticket = worker.queue.Ticket(cid, aid, cv, item, token, evidence)
    stop = Event()
    state = SimpleNamespace(active=False, config=(ACCOUNT, "key"), ticket=ticket,
                            bound=True, requests=[], writes=[], claims=0)
    monkeypatch.setenv(worker.queue.RUNTIME_FLAG, "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))

    @contextmanager
    def fresh():
        assert not state.active
        state.active = True
        try:
            yield SimpleNamespace(company_id=cid)
        finally:
            state.active = False

    def configured(_env):
        assert state.active
        return state.config

    def claim(_env, _identity):
        assert state.active
        state.claims += 1
        return state.ticket

    def check(_env, got):
        assert state.active and got == ticket
        return state.bound

    def finish(_env, got, recovered):
        assert state.active and got == ticket
        state.writes.append(recovered)
        return recovered is not None

    def verify(*_args, **_kwargs):
        assert not state.active
        state.requests.append("identity")
        return ACCOUNT

    def open_mock(req, **_kwargs):
        assert not state.active
        if "/findMessages/" in req.full_url:
            state.requests.append("source")
            return Response(source)
        assert "/getBase64FromMediaMessage/" in req.full_url
        state.requests.append("media")
        return Response(result)

    monkeypatch.setattr(worker, "_configured", configured)
    monkeypatch.setattr(worker.queue, "limpar_expirados", lambda *_: 0)
    monkeypatch.setattr(worker.selected, "limpar", lambda *_: None)
    monkeypatch.setattr(worker.queue, "reservar_proximo", claim)
    monkeypatch.setattr(worker.queue, "vinculo_valido", check)
    monkeypatch.setattr(worker.queue, "concluir", finish)
    monkeypatch.setattr(worker.provider, "verificar", verify)

    def run(abrir=open_mock):
        return worker.tick(cid, stop, env_factory=fresh, abrir=abrir, now=lambda: NOW)

    return state, run, stop, open_mock


def test_worker_reads_after_claim_commit_and_writes_under_new_fence(monkeypatch):
    state, run, _, _ = _mock_worker(monkeypatch)
    assert run()
    assert state.requests == ["identity", "source", "identity", "media", "identity"]
    assert state.claims == 1 and len(state.writes) == 1 and state.writes[0].dados == OGG
    assert not state.active


@pytest.mark.parametrize("case", ["disabled", "no_claim", "stop"])
def test_worker_disabled_empty_stopped_no_network(monkeypatch, case):
    state, run, stop, _ = _mock_worker(monkeypatch)
    if case == "disabled":
        monkeypatch.delenv(worker.queue.RUNTIME_FLAG)
    elif case == "no_claim":
        state.ticket = None
    else:
        stop.set()
    assert not run()
    assert not state.requests and not state.writes


@pytest.mark.parametrize("change", ["credential", "binding", "account", "stop"])
def test_worker_does_not_fetch_after_source_scope_changes(monkeypatch, change):
    state, run, stop, open_mock = _mock_worker(monkeypatch)

    def open_changed(req, **kwargs):
        result = open_mock(req, **kwargs)
        if "/findMessages/" in req.full_url:
            if change == "credential":
                state.config = (ACCOUNT, "different")
            elif change == "binding":
                state.bound = False
            elif change == "account":
                state.config = (replace(ACCOUNT, conta_ref="different"), "key")
            else:
                stop.set()
        return result

    assert not run(open_changed)
    assert "media" not in state.requests and not state.writes


def test_worker_changed_binding_after_fetch_discards_bytes(monkeypatch):
    state, run, _, open_mock = _mock_worker(monkeypatch)

    def open_changed(req, **kwargs):
        result = open_mock(req, **kwargs)
        if "/getBase64FromMediaMessage/" in req.full_url:
            state.bound = False
        return result

    assert not run(open_changed)
    assert "media" in state.requests and not state.writes


def test_worker_wrong_digest_closes_without_storage(monkeypatch):
    state, run, _, open_mock = _mock_worker(monkeypatch)

    def open_changed(req, **kwargs):
        result = open_mock(req, **kwargs)
        if "/getBase64FromMediaMessage/" in req.full_url:
            return Response({"mediaType": "audioMessage", "mimetype": "audio/ogg", "base64": "QUJDRA=="})
        return result

    assert not run(open_changed)
    assert state.writes == [None]


def test_flag_disabled_never_enqueues(monkeypatch):
    monkeypatch.delenv(worker.queue.RUNTIME_FLAG, raising=False)
    monkeypatch.setattr(worker.proof, "evidence_from_authenticated_event",
                        lambda *_a, **_k: pytest.fail("disabled parser"))
    env = SimpleNamespace(company_id=uuid4())
    assert not worker.enqueue_authenticated(env, uuid4(), uuid4(), ACCOUNT, {})


def test_bounded_response_stops_slow_drip_and_closes(monkeypatch):
    ticks = iter([0.0, 0.1, 0.2, 2.0])
    monkeypatch.setattr(worker.time, "monotonic", lambda: next(ticks))
    closed = []
    reads = []
    def read1(length):
        reads.append(length)
        return b"x"
    raw = SimpleNamespace(read1=read1, close=lambda: closed.append(True), status=200, headers={})
    with pytest.raises(TimeoutError), worker._BoundedResponse(raw, 1.0, Event()) as response:
        response.read(200000)
    assert reads == [65536, 65536]
    assert closed == [True]


def test_bounded_response_reads_only_cap_and_honors_shutdown():
    closed = []
    reads = []
    stop = Event()
    def read1(length):
        reads.append(length)
        return b"x"*length
    raw = SimpleNamespace(read1=read1, close=lambda: closed.append(True), status=200, headers={})
    with worker._BoundedResponse(raw, worker.time.monotonic()+10, stop) as response:
        assert len(response.read(65537)) == 65537
        assert reads == [65536, 1]
        stop.set()
        with pytest.raises(TimeoutError):
            response.read(1)
    assert closed == [True]
