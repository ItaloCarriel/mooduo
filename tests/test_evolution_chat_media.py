"""Synthetic byte fixtures; no real provider or media."""
import base64
import struct
import shutil
import subprocess
from pathlib import Path
import zlib

import pytest

from mooduo.addons.mooduo_whatsapp import evolution_chat_media as M
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests.test_evolution_chat_transport import ORIGIN, ROW, Response


def png(color=0):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes([0, color]))) + chunk(b"IEND", b""))


SILENCE = base64.b64decode("T2dnUwACAAAAAAAAAAAHwUkNAAAAAPdMaoUBE09wdXNIZWFkAQE4AYC7AAAAAABPZ2dTAAAAAAAAAAAAAAfBSQ0BAAAAEVa6fAE9T3B1c1RhZ3MMAAAATGF2ZjYxLjcuMTAzAQAAAB0AAABlbmNvZGVyPUxhdmM2MS4xOS4xMDEgbGlib3B1c09nZ1MABLgXAAAAAAAAB8FJDQIAAAArtLnlBw8REhISEhJ4C+TBNuzFjYxJRpmkJrB4B8lyJ+FE6lXx8MDV3elSYHgHyXnIyVfAohIj+u9n82TA4HgHyXnIyVfAohIj+u9n82TA4HgHyXnIyVfAohIj+u9n82TA4HgHyXnIyVfAohIj+u9n82TA4HgHyXnIyVfAohIj+u9n82TA4A==")


def data(kind="imageMessage", raw=None, mime="image/png"):
    return {"messageType": kind, "message": {kind: {"mimetype": mime, "url": "https://never.example.invalid"},
             "base64": base64.b64encode(raw).decode() if raw is not None else None}}


def test_bounded_media(monkeypatch):
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", raising=False)
    assert M.interpretar(data(raw=png())).estado == "indisponivel"
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", "1")
    image = M.interpretar(data(raw=png()))
    assert (image.tipo, image.mime, image.dados, image.estado) == ("imagem", "image/png", png(), "disponivel")
    audio = M.interpretar(data("audioMessage", SILENCE, "audio/ogg; codecs=opus"))
    assert (audio.tipo, audio.mime, audio.dados, audio.estado) == ("audio", "audio/ogg", SILENCE, "disponivel")
    assert M.interpretar(data()).estado == "indisponivel"
    assert M.interpretar({"messageType": []}) is None
    assert M.interpretar(data("documentMessage", png())) is None
    assert "base64" not in repr(image) and "never.example" not in repr(image)


def test_reject_untrusted_mime_and_bytes(monkeypatch):
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", "1")
    for raw, mime in [(b"<svg/>", "image/svg+xml"), (b"<html>", "image/png"),
                      (png(), "text/html"), (SILENCE, "image/png"), (b"", "image/png")]:
        assert M.interpretar(data(raw=raw, mime=mime)).dados is None
    broken = data(raw=png())
    broken["message"]["base64"] = "data:image/png;base64,invalid!"
    assert M.interpretar(broken).estado == "rejeitada"
    monkeypatch.setattr(M, "MAX_BYTES", 2)
    assert M.interpretar(data(raw=png())).estado == "rejeitada"
    monkeypatch.setattr(M, "MAX_BASE64", 2)
    assert M.interpretar(data(raw=png())).estado == "rejeitada"


def test_only_own_hook_can_upgrade_base64(monkeypatch):
    identity = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    dest, secret = "https://callback.example.invalid/fixed", "a" * 64
    own = {"enabled": True, "url": dest, "webhookByEvents": False, "webhookBase64": False,
           "events": ["MESSAGES_UPSERT"], "headers": {"x-mooduo-segredo": secret}}
    seen = []

    def fake(method, url, key, payload=None, **kwargs):
        seen.append(method)
        if method == "POST":
            # The real v2.3.8 controller reads request DTO names, not GET names.
            assert payload == {"webhook": {"enabled": True, "url": dest, "byEvents": False, "base64": True,
                                           "events": ["MESSAGES_UPSERT"], "headers": {"x-mooduo-segredo": secret}}}
            dto = payload["webhook"]
            own.update(enabled=dto["enabled"], url=dto["url"], events=dto["events"], headers=dto["headers"],
                       webhookByEvents=dto["byEvents"], webhookBase64=dto["base64"])
        return dict(own)

    monkeypatch.setattr(T, "_json", fake)
    T.configurar_recebimento(identity, "mock", dest, secret, midia=True)
    assert seen == ["GET", "POST", "GET"] and own["webhookBase64"] is True
    seen.clear()
    T.configurar_recebimento(identity, "mock", dest, secret, midia=True)
    assert seen == ["GET"]
    own["headers"] = {"x-mooduo-segredo": "b" * 64}
    seen.clear()
    with pytest.raises(T.ContratoErro):
        T.configurar_recebimento(identity, "mock", dest, secret, midia=True)
    assert seen == ["GET"]


@pytest.mark.parametrize("changed", [
    {"enabled": False}, {"webhookByEvents": True}, {"url": "https://other.example.invalid"},
    {"events": ["MESSAGES_UPSERT", "MESSAGES_UPDATE"]}, {"headers": {"x-mooduo-segredo": "b" * 64}},
])
def test_upgrade_never_overwrites_mismatched_hook(monkeypatch, changed):
    identity = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    dest, secret = "https://callback.example.invalid/fixed", "a" * 64
    row = {"enabled": True, "url": dest, "webhookByEvents": False, "webhookBase64": False,
           "events": ["MESSAGES_UPSERT"], "headers": {"x-mooduo-segredo": secret}, **changed}
    calls = []

    def fake(method, url, key, payload=None, **kwargs):
        calls.append(method)
        return row

    monkeypatch.setattr(T, "_json", fake)
    with pytest.raises(T.ContratoErro, match="outro recebimento"):
        T.configurar_recebimento(identity, "mock", dest, secret, midia=True)
    assert calls == ["GET"]


def test_post_success_without_verified_base64_is_not_confirmation(monkeypatch):
    identity = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    dest, secret = "https://callback.example.invalid/fixed", "a" * 64
    row = {"enabled": True, "url": dest, "webhookByEvents": False, "webhookBase64": False,
           "events": ["MESSAGES_UPSERT"], "headers": {"x-mooduo-segredo": secret}}
    calls = []

    def fake(method, url, key, payload=None, **kwargs):
        calls.append(method)
        if method == "POST":
            assert payload["webhook"]["base64"] is True
            assert "webhookBase64" not in payload["webhook"]
        return row

    monkeypatch.setattr(T, "_json", fake)
    with pytest.raises(T.ContratoErro, match="não confirmou"):
        T.configurar_recebimento(identity, "mock", dest, secret, midia=True)
    assert calls == ["GET", "POST", "GET"]


def test_native_renderer_retains_audio_and_rejects_external_url():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js indisponível no executor")
    js = (Path(__file__).resolve().parents[1] / "mooduo/web/static/chat_evolution.js").read_text()
    snippet = js[js.index("  function messageSignature"):js.index("  function warning")]
    test = "const assert=require(\"node:assert/strict\");\nclass E {\n constructor(tag, cls, txt){ this.tag=tag;this.className=cls;this.textContent=txt;this.dataset={};this.children=[];}\n append(...nodes){ for(const n of nodes)this.insertBefore(n,null); }\n insertBefore(n,b){n.remove();const i=b?this.children.indexOf(b):this.children.length;this.children.splice(i,0,n);n.parentElement=this;}\n replaceWith(n){const p=this.parentElement;p.insertBefore(n,this);this.remove();}\n remove(){if(!this.parentElement || !this.parentElement.children)return;const p=this.parentElement;p.children.splice(p.children.indexOf(this),1);this.parentElement=null;}\n setAttribute(k,v){this[k]=v;}\n}\nconst elem=(...args)=>new E(...args), selected=\"11111111-1111-1111-1111-111111111111\", messages=elem(\"ol\");\nmessages.parentElement={scrollHeight:100,scrollTop:0,clientHeight:100};\nlet messageKey=\"\";\nfunction setBlocked(){}\n" + snippet + "\nconst id=\"22222222-2222-2222-2222-222222222222\", id2=\"33333333-3333-3333-3333-333333333333\";\nconst row={id,direcao:\"saida\",corpo:\"Áudio\",quando:\"2026-12-28T12:00:00+00:00\",estado:\"\",\nmidia:{tipo:\"audio\",estado:\"disponivel\",url:\"/chat/evolution/\"+selected+\"/midia/\"+id}};\nconst info={id:selected,mensagens:[row],bloqueado:false};\nredrawMessages(info);\nconst li=messages.children[0];\nconst flatten=n=>[n,...n.children.flatMap(flatten)];\nconst audio=flatten(li).find(n=>n.tag===\"audio\");assert.equal(audio.controls,true);assert.equal(audio.preload,\"none\");\nassert.equal(audio.src,row.midia.url);\nconst after={...row,id:id2,direcao:\"entrada\",corpo:\"Olá\",midia:null};\nredrawMessages({...info,mensagens:[row,after]});\nassert.equal(messages.children[0],li);\nassert.equal(flatten(messages.children[0]).find(n=>n.tag===\"audio\"),audio);\nredrawMessages({...info,mensagens:[{...row,midia:{...row.midia,url:\"https://unsafe.example.invalid\"}},after]});\nassert.equal(flatten(messages.children[0]).find(n=>n.tag===\"audio\"),undefined);\nconsole.log(\"PASS native media rendering and preservation\");"
    result = subprocess.run([node], input=test, text=True, capture_output=True, check=True)
    assert "PASS native media rendering" in result.stdout
