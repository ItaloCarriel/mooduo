"""No DB, credentials, provider calls or user media. Tests use synthetic bytes."""
from __future__ import annotations

import base64
import copy
import hashlib

import pytest

from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_lab as lab
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as transport

NOW = 1_800_000_000
OWNER = "5511999990000@s.whatsapp.net"
PN = "5511999990001@s.whatsapp.net"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + b"\x00" * 20
OGG = b"OggS\x00" + b"\x00" * 23 + b"OpusHead" + b"\x00" * 24
ACCOUNT = transport.Identidade("https://example.invalid", "synthetic", "provider-id",
                              transport.owner_ref(OWNER), "scope")


def b64(raw):
    return base64.b64encode(raw).decode()


def fixture(kind="imageMessage", raw=PNG, mime="image/png", from_me=False):
    field = {"fileLength": len(raw), "fileSha256": b64(hashlib.sha256(raw).digest()), "mimetype": mime}
    key = {"id": "synthetic-msg", "remoteJid": PN, "fromMe": from_me}
    data = {"key": key, "messageType": kind, "messageTimestamp": NOW - 4, "message": {kind: field}}
    event = {"event": "messages.upsert", "instance": ACCOUNT.instancia, "sender": OWNER, "data": data}
    source = {"messages": {"total": 1, "pages": 1, "currentPage": 1,
                           "records": [{**copy.deepcopy(data), "instanceId": ACCOUNT.provider_id}]}}
    response = {"mediaType": kind, "mimetype": mime, "base64": b64(raw)}
    return event, source, response


@pytest.mark.parametrize("kind,raw,mime,from_me", [
    ("imageMessage", PNG, "image/png", True), ("audioMessage", OGG, "audio/ogg; codecs=opus", False),
])
def test_exact_original(kind, raw, mime, from_me):
    event, source, response = fixture(kind, raw, mime, from_me)
    evidence = lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW)
    assert evidence and lab.source_matches(evidence, source)
    assert lab.lookup_query(evidence)["where"]["key"]["id"] == "synthetic-msg"
    result = lab.validate_recovered(evidence, source, response)
    assert result and result.dados == raw and result.estado == "disponivel"


@pytest.mark.parametrize("field,value", [
    ("fileSha256", None), ("fileSha256", "abcd"), ("fileSha256", "A" * 44),
    ("fileSha256", {"type": "Buffer", "data": [True] * 32}),
    ("fileLength", 0), ("fileLength", True), ("fileLength", -1), ("fileLength", 5 * 1024**2),
    ("fileLength", {"low": 36, "high": 1, "unsigned": True}), ("mimetype", "image/svg+xml"),
])
def test_bad_original_metadata(field, value):
    event, _, _ = fixture()
    event["data"]["message"]["imageMessage"][field] = value
    assert lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW) is None


@pytest.mark.parametrize("change", ["wrong_instance", "wrong_sender", "group", "lid", "wrong_pn",
                                     "ambiguous_direction", "already_encoded", "old", "future", "wrong_type"])
def test_no_recovery_without_exact_fresh_original(change):
    event, _, _ = fixture()
    data = event["data"]
    if change == "wrong_instance":
        event["instance"] = "other"
    elif change == "wrong_sender":
        event["sender"] = PN
    elif change == "group":
        data["key"]["remoteJid"] = "123456@g.us"
    elif change == "lid":
        data["key"]["remoteJid"] = "1234567890@lid"
    elif change == "wrong_pn":
        data["key"]["remoteJidAlt"] = OWNER
    elif change == "ambiguous_direction":
        data["key"]["fromMe"] = 0
    elif change == "already_encoded":
        data["message"]["base64"] = "bad"
    elif change == "old":
        data["messageTimestamp"] = NOW - 901
    elif change == "future":
        data["messageTimestamp"] = NOW + 1
    elif change == "wrong_type":
        data["messageType"] = "documentMessage"
    assert lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW) is None


@pytest.mark.parametrize("change", ["total", "multi", "wrong_key", "wrong_pn", "wrong_from_me",
                                     "wrong_instance", "wrong_timestamp", "wrong_type", "wrong_hash",
                                     "wrong_length", "wrong_mime", "bad_record"])
def test_source_filter_is_not_evidence(change):
    event, source, response = fixture()
    evidence = lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW)
    result = source["messages"]
    row = result["records"][0]
    field = row["message"]["imageMessage"]
    if change == "total":
        result["total"] = 2
    elif change == "multi":
        result["records"].append(copy.deepcopy(row))
    elif change == "wrong_key":
        row["key"]["id"] = "other"
    elif change == "wrong_pn":
        row["key"]["remoteJid"] = OWNER
    elif change == "wrong_from_me":
        row["key"]["fromMe"] = True
    elif change == "wrong_instance":
        row["instanceId"] = "other"
    elif change == "wrong_timestamp":
        row["messageTimestamp"] += 1
    elif change == "wrong_type":
        row["messageType"] = "audioMessage"
    elif change == "wrong_hash":
        field["fileSha256"] = b64(b"x" * 32)
    elif change == "wrong_length":
        field["fileLength"] += 1
    elif change == "wrong_mime":
        field["mimetype"] = "image/jpeg"
    elif change == "bad_record":
        result["records"] = [None]
    assert not lab.source_matches(evidence, source)
    assert lab.validate_recovered(evidence, source, response) is None


@pytest.mark.parametrize("field,value", [
    ("base64", "A" * (lab.media.MAX_BASE64 + 1)), ("base64", "malformed!"), ("base64", 123),
    ("base64", b64(b"x" * len(PNG))), ("base64", b64(PNG + b"1")),
    ("mimetype", "image/jpeg"), ("mediaType", "audioMessage"), ("base64", None),
])
def test_response_must_match_original_plaintext(field, value):
    event, source, response = fixture()
    evidence = lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW)
    response[field] = value
    assert lab.validate_recovered(evidence, source, response) is None


def test_equal_hash_but_invalid_media():
    event, source, response = fixture(raw=b"not a valid image")
    evidence = lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW)
    assert lab.source_matches(evidence, source)
    assert lab.validate_recovered(evidence, source, response) is None


def test_buffer_hash_and_long_length_exact_with_lid():
    event, source, response = fixture()
    event["data"]["key"].update(remoteJid="1234567890@lid", remoteJidAlt=PN)
    field = event["data"]["message"]["imageMessage"]
    field["fileSha256"] = {"type": "Buffer", "data": list(hashlib.sha256(PNG).digest())}
    field["fileLength"] = {"low": len(PNG), "high": 0, "unsigned": True}
    evidence = lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW)
    assert evidence and lab.validate_recovered(evidence, source, response)


@pytest.mark.parametrize("kind,raw,mime", [
    ("imageMessage", PNG, "image/png"),
    ("audioMessage", OGG, "audio/ogg; codecs=opus"),
])
def test_evolution_238_actual_node_typedarray_wire_matches_prisma_base64(kind, raw, mime):
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for exact Evolution JSON representation")
    event, source, response = fixture(kind, raw, mime)
    field = event["data"]["message"][kind]
    serialized = subprocess.run(
        [node, "-e", "const h = new Uint8Array(Buffer.from(process.argv[1], 'base64'));"
         "console.log(JSON.stringify({fileSha256:h,fileLength:{low:Number(process.argv[2]),high:0,unsigned:true}}));",
         field["fileSha256"], str(len(raw))], check=True, capture_output=True, text=True, timeout=5,
    )
    field.update(json.loads(serialized.stdout))
    evidence = lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW)
    assert evidence and evidence.sha256 == hashlib.sha256(raw).digest()
    assert lab.source_matches(evidence, source)
    assert lab.validate_recovered(evidence, source, response).dados == raw
    # A provider's stored digest or returned bytes cannot substitute for the
    # independently authenticated original typed-array digest.
    bad_source = copy.deepcopy(source)
    bad_source["messages"]["records"][0]["message"][kind]["fileSha256"] = b64(b"x" * 32)
    assert not lab.source_matches(evidence, bad_source)
    assert lab.validate_recovered(evidence, bad_source, response) is None
    assert lab.validate_recovered(evidence, source, {**response, "base64": b64(b"x" * len(raw))}) is None


@pytest.mark.parametrize("mutation", [
    "missing", "extra", "leading_zero", "negative_key", "boolean", "float",
    "negative_byte", "over_byte", "string_byte", "list", "zero_padded_all",
])
def test_indexed_digest_must_be_exact_canonical_wire_shape(mutation):
    event, _, _ = fixture()
    field = event["data"]["message"]["imageMessage"]
    value = dict(enumerate(hashlib.sha256(PNG).digest()))
    value = {str(k): v for k, v in value.items()}
    if mutation == "missing":
        del value["0"]
    elif mutation == "extra":
        value["32"] = 0
    elif mutation == "leading_zero":
        value["00"] = value.pop("0")
    elif mutation == "negative_key":
        value["-1"] = value.pop("0")
    elif mutation == "boolean":
        value["0"] = True
    elif mutation == "float":
        value["0"] = 1.0
    elif mutation == "negative_byte":
        value["0"] = -1
    elif mutation == "over_byte":
        value["0"] = 256
    elif mutation == "string_byte":
        value["0"] = "1"
    elif mutation == "list":
        value = list(value.values())
    elif mutation == "zero_padded_all":
        value = {k.zfill(2): v for k, v in value.items()}
    field["fileSha256"] = value
    assert lab.evidence_from_authenticated_event(ACCOUNT, event, now=NOW) is None
