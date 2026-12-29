"""Only synthetic bytes and provider fixtures. No calls to Evolution."""
import base64
import io
from dataclasses import replace
from uuid import uuid4

import pytest
from PIL import Image

from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T

IDENT = T.Identidade("https://evo.example.invalid", "lab", "synthetic", "a" * 64, "b" * 64)
DEST = "5569999990001"


def png():
    f = io.BytesIO()
    Image.new("RGB", (8, 8), "green").save(f, "PNG")
    return f.getvalue()


def page(flags, granule, seq, packet):
    raw = (
        b"OggS\x00" + bytes([flags]) + granule.to_bytes(8, "little")
        + b"\x01\x00\x00\x00" + seq.to_bytes(4, "little")
        + b"\x00" * 4 + b"\x01" + bytes([len(packet)]) + packet
    )
    return raw[:22] + M._crc_ogg(raw).to_bytes(4, "little") + raw[26:]


def opus():
    return (
        page(2, 0, 0, b"OpusHead\x01\x01\x00\x00\x80\xbb\x00\x00\x00\x00\x00")
        + page(0, 0, 1, b"OpusTags" + b"\x00" * 8)
        + page(4, 960, 2, b"\xf8\xff\xfe")
    )


def reserva(a):
    return M.ReservaAnexo(*[uuid4() for _ in range(6)], IDENT.conta_ref, DEST,
                          a.sha256, a.tipo, a.origem)


@pytest.mark.parametrize(("dados", "mime", "nome", "origem", "caminho", "tipo"), [
    (png(), "image/png", "captura.png", "camera", "sendMedia", "imagem"),
    (opus(), "audio/ogg", "gravacao.ogg", "microfone", "sendWhatsAppAudio", "audio"),
    (b"Documento simples", "text/plain", "arquivo.txt", "arquivo", "sendMedia", "documento"),
])
def test_contract(dados, mime, nome, origem, caminho, tipo):
    a = M.preparar(dados, mime, nome, origem, confirmado=True)
    assert a.tipo == tipo
    url, payload = M.contrato(reserva(a), a, IDENT, usado_conta=0, confirmado=True)
    assert url == IDENT.origin + "/message/" + caminho + "/" + IDENT.instancia
    assert payload["number"] == DEST
    assert base64.b64decode(payload.get("audio", payload.get("media"))) == a.dados
    if tipo == "audio":
        assert payload == {"number": DEST, "audio": base64.b64encode(a.dados).decode(), "encoding": False}
    else:
        assert payload["fileName"] in ("imagem.jpg", "documento.txt")
    if tipo == "imagem":
        assert a.dados != dados and a.dados.startswith(b"\xff\xd8")


@pytest.mark.parametrize(("dados", "mime", "nome", "origem"), [
    (b"", "text/plain", "f.txt", "arquivo"),
    (b"x" * (M.MAX_BYTES + 1), "text/plain", "f.txt", "arquivo"),
    (b"https://example.invalid", "text/plain", "f.txt", "URL"),
    (b"MZ...", "application/octet-stream", "f.exe", "arquivo"),
    (b"<svg>...", "image/svg+xml", "f.svg", "arquivo"),
    (b"<script>", "text/plain", "f.txt", "arquivo"),
    (b"PK\x03\x04", "text/plain", "f.txt", "arquivo"),
    (b"%PDF-1.7", "application/pdf", "f.pdf", "arquivo"),
    (png(), "image/jpeg", "f.jpg", "arquivo"),
    (png(), "image/png", "../f.png", "camera"),
    (png(), "image/png", "f.png.exe", "arquivo"),
    (png(), "image/png", "f.png", "microfone"),
    (b"not ogg", "audio/ogg", "f.ogg", "microfone"),
    (opus()[:-1], "audio/ogg", "f.ogg", "microfone"),
    (opus() + b"extra", "audio/ogg", "f.ogg", "arquivo"),
    (opus(), "audio/webm", "f.webm", "microfone"),
])
def test_reject(dados, mime, nome, origem):
    with pytest.raises(M.AnexoErro):
        M.preparar(dados, mime, nome, origem, confirmado=True)


def test_explicit_consent():
    with pytest.raises(M.AnexoErro):
        M.preparar(png(), "image/png", "f.png", "camera", confirmado=False)


@pytest.mark.parametrize("changes", [
    {"conta_ref": "z" * 64}, {"destino": "test@g.us"}, {"sha256": "z" * 64},
    {"origem": "camera"}, {"tipo": "audio"}, {"nonce": None}, {"item": None},
])
def test_binding_mismatch(changes):
    a = M.preparar(b"Arquivo", "text/plain", "f.txt", "arquivo", confirmado=True)
    with pytest.raises(M.AnexoErro):
        M.contrato(replace(reserva(a), **changes), a, IDENT, usado_conta=0, confirmado=True)


@pytest.mark.parametrize("usado", [-1, True, M.MAX_ACCOUNT])
def test_quota(usado):
    a = M.preparar(b"Arquivo", "text/plain", "f.txt", "arquivo", confirmado=True)
    with pytest.raises(M.AnexoErro):
        M.contrato(reserva(a), a, IDENT, usado_conta=usado, confirmado=True)


def test_wrong_digest_and_consent():
    a = M.preparar(b"Arquivo", "text/plain", "f.txt", "arquivo", confirmado=True)
    with pytest.raises(M.AnexoErro):
        M.contrato(reserva(a), replace(a, dados=b"alterado"), IDENT, usado_conta=0, confirmado=True)
    with pytest.raises(M.AnexoErro):
        M.contrato(reserva(a), a, IDENT, usado_conta=0, confirmado=False)


@pytest.mark.parametrize("tipo,campo", [("imagem", "imageMessage"), ("audio", "audioMessage"),
                                       ("documento", "documentMessage")])
def test_exact_ack(tipo, campo):
    a = M.preparar(b"Arquivo", "text/plain", "f.txt", "arquivo", confirmado=True)
    r = replace(reserva(a), tipo=tipo)
    ack = {"key": {"id": "synthetic", "fromMe": True, "remoteJid": DEST + "@s.whatsapp.net"},
           "messageType": campo, "message": {campo: {"mimetype": "synthetic"}}}
    assert M.confirmar_ack(r, ack) == "synthetic"
    for bad in ({**ack, "messageType": "conversation"}, {**ack, "message": {}},
                {**ack, "key": {**ack["key"], "fromMe": False}},
                {**ack, "key": {**ack["key"], "remoteJid": "1234567890@g.us"}},
                {**ack, "key": {**ack["key"], "id": "garbage!"}}):
        with pytest.raises(M.AnexoErro):
            M.confirmar_ack(r, bad)
