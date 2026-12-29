"""Only synthetic provider responses; no credentials, network, or DB."""
from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest

from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_lab as lab
from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_transport_lab as trans
from tests.test_evolution_chat_media_recovery_lab import ACCOUNT, NOW, OGG, fixture


class Response:
    def __init__(self, value, status=200, headers=None, raw=None):
        self.data = json.dumps(value).encode() if raw is None else raw
        self.headers = headers or {}
        self.status = status
        self.read_limits = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def read(self, limit):
        self.read_limits.append(limit)
        return self.data[:limit]


def bound():
    event, source, response = fixture("audioMessage", OGG, "audio/ogg", True)
    item = lab.BoundItem(ACCOUNT, event["data"]["key"]["id"], "5511999990001", True,
                         event["data"]["messageTimestamp"], "audioMessage")
    return item, source, response


def run(item, replies, *, identities=None, bindings=None):
    messages = iter(replies)
    ids = iter(identities or [ACCOUNT] * 3)
    checks = iter(bindings or [True] * 3)
    requests = []

    def abrir(request, timeout):
        requests.append((request, timeout))
        return next(messages)

    result = trans.recover_lab(item, "synthetic-apikey", now=NOW, abrir=abrir,
                               authenticate=lambda: next(ids), same_binding=lambda: next(checks))
    return result, requests


def test_exact_recent_bound_source_and_two_requests():
    item, source, data = bound()
    # Real diagnostic shape: fileSha256 string, protobuf length object, Ogg without base64 in provider record.
    field = source["messages"]["records"][0]["message"]["audioMessage"]
    field["fileLength"] = {"low": len(OGG), "high": 0, "unsigned": True}
    one, two = Response(source), Response(data)
    result, reqs = run(item, [one, two])
    assert result and result.dados == OGG and len(reqs) == 2
    assert reqs[0][0].full_url == "https://example.invalid/chat/findMessages/synthetic"
    assert reqs[1][0].full_url == "https://example.invalid/chat/getBase64FromMediaMessage/synthetic"
    assert json.loads(reqs[0][0].data)["offset"] == 2
    assert json.loads(reqs[1][0].data) == {"message": {"key": {"id": item.message_id}}, "convertToMp4": False}
    assert one.read_limits == [trans.MAX_LOOKUP + 1] and two.read_limits == [trans.MAX_RESULT + 1]
    assert all(timeout == trans.TIMEOUT for _, timeout in reqs)


@pytest.mark.parametrize("reason", ["group", "stale", "future", "unknown_type", "wrong_direction", "fake_id"])
def test_bad_local_item_never_calls_provider(reason):
    item, source, data = bound()
    if reason == "group":
        item = replace(item, number="123@g.us")
    elif reason == "stale":
        item = replace(item, timestamp=NOW - 901)
    elif reason == "future":
        item = replace(item, timestamp=NOW + 1)
    elif reason == "unknown_type":
        item = replace(item, kind="documentMessage")
    elif reason == "wrong_direction":
        item = replace(item, from_me=1)
    else:
        item = replace(item, message_id="../unexpected")
    result, reqs = run(item, [Response(source), Response(data)])
    assert result is None and reqs == []


@pytest.mark.parametrize("change", ["wrong_number", "wrong_hash", "wrong_timestamp", "wrong_account", "multiple",
                                     "from_me_false", "no_hash"])
def test_mismatched_source_never_fetches_media(change):
    item, source, data = bound()
    row = source["messages"]["records"][0]
    if change == "wrong_number":
        row["key"]["remoteJid"] = "5511999990002@s.whatsapp.net"
    elif change == "wrong_hash":
        row["message"]["audioMessage"]["fileSha256"] = "not-sha256"
    elif change == "wrong_timestamp":
        row["messageTimestamp"] += 1
    elif change == "wrong_account":
        row["instanceId"] = "other"
    elif change == "multiple":
        source["messages"]["total"] = 2
        source["messages"]["records"].append(copy.deepcopy(row))
    elif change == "from_me_false":
        row["key"]["fromMe"] = False
    else:
        row["message"]["audioMessage"].pop("fileSha256")
    result, reqs = run(item, [Response(source), Response(data)])
    assert result is None and len(reqs) == 1


@pytest.mark.parametrize("stage,kind", [(0, "identity"), (1, "identity"), (2, "identity"),
                                       (0, "binding"), (1, "binding"), (2, "binding")])
def test_repair_or_binding_change_fails_closed(stage, kind):
    item, source, data = bound()
    ids, bindings = [ACCOUNT] * 3, [True] * 3
    if kind == "identity":
        ids[stage] = replace(ACCOUNT, conta_ref="changed")
    else:
        bindings[stage] = False
    result, reqs = run(item, [Response(source), Response(data)], identities=ids, bindings=bindings)
    assert result is None
    assert len(reqs) == stage


@pytest.mark.parametrize("stage,reason", [(0, "large"), (1, "large"), (0, "declared"), (1, "declared"),
                                          (0, "redirect"), (1, "redirect"), (0, "duplicate"), (1, "duplicate")])
def test_transport_rejects_oversize_redirect_duplicate(stage, reason):
    item, source, data = bound()
    results = [Response(source), Response(data)]
    maximum = [trans.MAX_LOOKUP, trans.MAX_RESULT][stage]
    if reason == "large":
        results[stage] = Response(None, raw=b"x" * (maximum + 1))
    elif reason == "declared":
        results[stage] = Response(None, headers={"Content-Length": str(maximum + 1)})
    elif reason == "redirect":
        results[stage] = Response(None, status=302)
    else:
        results[stage] = Response(None, raw=b'{"duplicate":1,"duplicate":2}')
    result, reqs = run(item, results)
    assert result is None and len(reqs) == stage + 1
    assert not results[stage].read_limits if reason in ("declared", "redirect") else True


def test_response_bytes_hash_mismatch():
    item, source, data = bound()
    data["base64"] = "QUJDRA=="
    result, reqs = run(item, [Response(source), Response(data)])
    assert result is None and len(reqs) == 2


def test_queued_event_preserves_original_hash():
    event, source, response = fixture("audioMessage", OGG, "audio/ogg", True)
    evidence = lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW)
    replies = iter([Response(source), Response(response)])
    calls = []

    def abrir(req, timeout):
        calls.append(req.full_url)
        return next(replies)

    assert trans.recover_event_lab(evidence, "test-key", now=NOW, abrir=abrir,
                                   authenticate=lambda: ACCOUNT, same_binding=lambda: True).dados == OGG
    assert len(calls) == 2
    # A new digest from the provider cannot substitute for the original event's hash.
    source["messages"]["records"][0]["message"]["audioMessage"]["fileSha256"] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    replies = iter([Response(source)])
    calls.clear()
    assert trans.recover_event_lab(evidence, "test-key", now=NOW, abrir=abrir,
                                   authenticate=lambda: ACCOUNT, same_binding=lambda: True) is None
    assert len(calls) == 1
