import json
from io import BytesIO

import pytest
from PIL import Image, PngImagePlugin

from mooduo.addons.mooduo_whatsapp import evolution_chat_profile_transport as p


ORIGIN = "https://evo.example.test"
INSTANCE = "test-tenant"
NUMBER = "15551234567"
OTHER = "15557654321"
REF = p._digest(ORIGIN, INSTANCE, "pid", "15550000000@s.whatsapp.net")


def identity(**changes):
    return [{"id": "pid", "name": INSTANCE, "connectionStatus": "open",
             "ownerJid": "15550000000:2@s.whatsapp.net", **changes}]


def contact(**changes):
    return [{"instanceId": "pid", "remoteJid": NUMBER + "@s.whatsapp.net",
             "pushName": "  Ana  Exemplo ", "isGroup": False, **changes}]


class Response:
    status = 200
    def __init__(self, reply):
        self.raw = json.dumps(reply).encode()
    def __enter__(self):
        return self
    def __exit__(self, *_):
        return False
    def read(self, limit):
        return self.raw[:limit]


def run(replies, *, photo=True):
    calls = []
    queue = iter(replies)
    def request(req, timeout):
        calls.append((req.method, req.full_url, json.loads(req.data) if req.data else None))
        assert req.get_header("Apikey") == "test-key"
        return Response(next(queue))
    result = p.fetch(ORIGIN, INSTANCE, NUMBER, "test-key", REF, open_request=request, photo=photo)
    return result, calls


def test_exact_scope_and_cached_name_even_if_photo_absent():
    result, calls = run([identity(), contact(), {"wuid": NUMBER + "@s.whatsapp.net", "profilePictureUrl": None}, identity()])
    assert result == ("Ana Exemplo", None)
    assert len(calls) == 4
    assert calls[1] == ("POST", ORIGIN + "/chat/findContacts/" + INSTANCE,
                        {"where": {"remoteJid": NUMBER + "@s.whatsapp.net"}, "offset": 2, "page": 1})
    assert calls[2][2] == {"number": NUMBER}
    assert all("findMessages" not in x[1] and "fetchProfile/" not in x[1] for x in calls)


@pytest.mark.parametrize("reply", [
    contact(remoteJid=OTHER + "@s.whatsapp.net"), contact(remoteJid="123456789@lid"),
    contact(instanceId="different"), contact(isGroup=True), contact(isGroup=None),
    contact() * 2, {}, None,
])
def test_reject_overbroad_or_other_identity(reply):
    with pytest.raises(p.Unavailable):
        run([identity(), reply])


@pytest.mark.parametrize("reply", [
    identity(ownerJid="15550000001@s.whatsapp.net"),
    identity(connectionStatus="close"), identity(name="another"), identity(id="other"),
    identity() * 2,
])
def test_live_identity_must_match_before_and_after(reply):
    with pytest.raises(p.Unavailable):
        run([reply, contact()])
    with pytest.raises(p.Unavailable):
        run([identity(), contact(), {"wuid": NUMBER + "@s.whatsapp.net", "profilePictureUrl": None}, reply])


def test_wrong_picture_identity_retains_only_exact_name():
    result, _ = run([identity(), contact(), {"wuid": OTHER + "@s.whatsapp.net", "profilePictureUrl": "https://example.invalid/a"}, identity()])
    assert result == ("Ana Exemplo", None)


def test_empty_contact_and_name_only_are_allowed():
    assert run([identity(), [], identity()], photo=False)[0] == ("", None)
    assert run([identity(), contact(), identity()], photo=False)[0] == ("Ana Exemplo", None)


@pytest.mark.parametrize("name", ["", NUMBER, "+" + NUMBER, NUMBER + "@s.whatsapp.net", None, [], "x" * 513])
def test_no_fabricated_names(name):
    assert p.sanitize_name(name, NUMBER) == ""


def test_controls_and_unicode():
    assert p.sanitize_name("A\u202e na \x00 Exemplo", NUMBER) == "A na Exemplo"


def test_duplicate_json_keys_rejected():
    with pytest.raises(p.Unavailable):
        p.strict_json(b'{"instanceId":"pid","instanceId":"other"}')



@pytest.mark.parametrize("fmt,mime", [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")])
def test_recode_only_pixels(fmt, mime):
    im = Image.new("RGB", (400, 300), (10, 117, 72))
    source = BytesIO()
    if fmt == "PNG":
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("GPS", "example secret")
        im.save(source, format=fmt, pnginfo=metadata)
    else:
        im.save(source, format=fmt)
    result = p.normalize(mime, source.getvalue())
    with Image.open(BytesIO(result)) as out:
        assert out.format == "PNG"
        assert out.size == (192, 144)
        assert not out.info
        assert out.getpixel((0, 0))[1] > 100


def test_fake_svg_and_mime_mismatch_rejected():
    with pytest.raises(ValueError):
        p.normalize("image/png", b"<svg onload='x'/>")
    source = BytesIO()
    Image.new("RGB", (3,3)).save(source, format="JPEG")
    with pytest.raises(ValueError):
        p.normalize("image/png", source.getvalue())


def test_huge_dimensions_rejected_before_decode():
    source = BytesIO()
    Image.new("RGB", (2049, 2)).save(source, format="PNG")
    with pytest.raises(ValueError):
        p.normalize("image/png", source.getvalue())


def test_animation_not_allowed():
    source = BytesIO()
    Image.new("RGB", (3,3), "red").save(source, format="PNG", save_all=True,
        append_images=[Image.new("RGB", (3,3), "green")], duration=100, loop=0)
    with pytest.raises(ValueError):
        p.normalize("image/png", source.getvalue())


def test_snapshot_keeps_provider_secret_out_of_cdn_and_only_vetted_url():
    original = BytesIO()
    Image.new("RGB", (12, 12), "green").save(original, format="PNG")
    png = original.getvalue()
    calls = []

    def child(mode, payload, deadline):
        calls.append((mode, payload, deadline))
        return ["Nome", "https://pps.whatsapp.net/v/image?signature=mock"] if mode == "--contact-worker" else png

    assert p.snapshot(ORIGIN, INSTANCE, NUMBER, "test-key", REF, child=child) == ("Nome", png)
    assert calls[1][1] == {"url": "https://pps.whatsapp.net/v/image?signature=mock"}
    assert calls[0][2] == calls[1][2]


@pytest.mark.parametrize("url", ["https://localhost/v/a", "https://pps.whatsapp.net.evil.invalid/v/a",
                                 "http://pps.whatsapp.net/v/a", "https://pps.whatsapp.net/v/%2e%2e/private",
                                 "https://pps.whatsapp.net:8443/v/a", "https://pps.whatsapp.net/v/a#x"])
def test_snapshot_rejects_invalid_cdn_never_fetches(url):
    def child(mode, payload, deadline):
        assert mode == "--contact-worker"
        return ["Nome", url]
    assert p.snapshot(ORIGIN, INSTANCE, NUMBER, "test-key", REF, child=child) == ("Nome", None)


@pytest.mark.parametrize("addresses", [["127.0.0.1"], ["10.0.0.1"], ["169.254.169.254"],
                                        ["8.8.8.8", "192.168.0.1"], ["::1"]])
def test_dns_private_or_mixed_denied(addresses):
    with pytest.raises(p.Unavailable):
        p.public_ipv4(addresses)


def test_cdn_worker_budget_and_no_fallback():
    assert p.public_ipv4(["8.8.8.8", "1.1.1.1"]) == "8.8.8.8"
    with pytest.raises(p.Unavailable):
        p._child("--cdn-worker", {"url": "https://pps.whatsapp.net/v/a"}, 0)
