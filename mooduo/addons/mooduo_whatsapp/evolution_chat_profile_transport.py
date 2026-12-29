"""Exact, deadline-bound Evolution contact lookup and isolated photo proxy.

No automatic discovery, agenda import, message or status queries.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

MAX_RESPONSE = 65536
JID = re.compile(r"[1-9][0-9]{6,14}@s\.whatsapp\.net\Z")
INSTANCE = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")


class Unavailable(ValueError):
    """No remote payloads, URLs, phone numbers or credentials in errors."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Unavailable()


def strict_json(raw):
    def pairs(values):
        result = {}
        for k, v in values:
            if k in result:
                raise Unavailable()
            result[k] = v
        return result
    try:
        return json.loads(raw, object_pairs_hook=pairs)
    except (ValueError, UnicodeError):
        raise Unavailable() from None


def sanitize_name(value, number):
    if not isinstance(value, str) or len(value) > 512:
        return ""
    value = unicodedata.normalize("NFC", value)
    value = "".join(" " if char.isspace() else char for char in value
                    if not unicodedata.category(char).startswith("C"))
    value = " ".join(value.split())[:80].strip()
    if value in (number, "+" + number, number + "@s.whatsapp.net"):
        return ""
    return value


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def _scope(origin, instance, number, key):
    try:
        u = urllib.parse.urlsplit(origin)
        if (u.scheme != "https" or not u.hostname or
                origin != "https://" + u.hostname or u.username or u.password or
                not re.fullmatch(r"[a-z0-9.-]+", u.hostname) or u.path or u.query or u.fragment):
            raise Unavailable()
    except (ValueError, AttributeError, TypeError):
        raise Unavailable() from None
    if (not isinstance(instance, str) or not INSTANCE.fullmatch(instance)
            or not isinstance(number, str) or not JID.fullmatch(number + "@s.whatsapp.net")
            or not isinstance(key, str) or not 1 <= len(key) <= 4096
            or any(ord(char) < 33 or ord(char) > 126 for char in key)):
        raise Unavailable()


def _json(method, url, key, body=None, *, open_request):
    req = urllib.request.Request(url, method=method,
                                 data=json.dumps(body, ensure_ascii=True).encode() if body is not None else None,
                                 headers={"apikey": key, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with open_request(req, timeout=2) as resp:
            if resp.status not in (200, 201):
                raise Unavailable()
            raw = resp.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise Unavailable()
        return strict_json(raw)
    except Exception:
        raise Unavailable() from None


def exact_identity(response, origin, instance, expected_ref):
    if not isinstance(response, list) or len(response) != 1 or not isinstance(response[0], dict):
        raise Unavailable()
    row = response[0]
    pid, owner = row.get("id"), row.get("ownerJid")
    if not isinstance(owner, str):
        raise Unavailable()
    match = re.fullmatch(r"([1-9][0-9]{6,14})(?::[0-9]{1,5})?@s\.whatsapp\.net", owner)
    if (not match or not isinstance(pid, str) or not IDENTIFIER.fullmatch(pid)
            or row.get("name") != instance or row.get("connectionStatus") != "open"):
        raise Unavailable()
    if _digest(origin, instance, pid, match[1] + "@s.whatsapp.net") != expected_ref:
        raise Unavailable()
    return pid


def exact_contact(response, provider_id, number):
    """Return only name; refuse overbroad, duplicate, mismatched or group replies."""
    if not isinstance(response, list) or len(response) > 1:
        raise Unavailable()
    if not response:
        return ""
    row = response[0]
    if (not isinstance(row, dict) or row.get("instanceId") != provider_id
            or row.get("remoteJid") != number + "@s.whatsapp.net" or row.get("isGroup") is not False):
        raise Unavailable()
    return sanitize_name(row.get("pushName"), number)


def exact_picture(response, number):
    """URL remains volatile and MUST be validated by the dedicated CDN proxy."""
    if not isinstance(response, dict) or response.get("wuid") != number + "@s.whatsapp.net":
        raise Unavailable()
    url = response.get("profilePictureUrl")
    if url is None:
        return None
    if not isinstance(url, str) or not 1 <= len(url) <= 4096:
        raise Unavailable()
    return url


def fetch(origin, instance, number, key, expected_ref, *, open_request=None, photo=True):
    """Call inside a hard-deadline child with exact pinned trusted origin and account.

    Read only the provider's exact stored contact, then ask separately for the profile
    photo. No /fetchProfile (which also requests status/business/email), no findMessages.
    """
    _scope(origin, instance, number, key)
    if not isinstance(expected_ref, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_ref):
        raise Unavailable()
    if open_request is None:
        open_request = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()).open
    identity_url = origin + "/instance/fetchInstances?" + urllib.parse.urlencode({"instanceName": instance})
    before = _json("GET", identity_url, key, open_request=open_request)
    provider_id = exact_identity(before, origin, instance, expected_ref)
    contacts = _json("POST", origin + "/chat/findContacts/" + instance, key,
                     {"where": {"remoteJid": number + "@s.whatsapp.net"}, "offset": 2, "page": 1},
                     open_request=open_request)
    name = exact_contact(contacts, provider_id, number)
    url = None
    if photo:
        try:
            picture = _json("POST", origin + "/chat/fetchProfilePictureUrl/" + instance, key,
                            {"number": number}, open_request=open_request)
            url = exact_picture(picture, number)
        except Unavailable:
            # Name can be independently valid. Never infer another contact's photo.
            url = None
    after = _json("GET", identity_url, key, open_request=open_request)
    exact_identity(after, origin, instance, expected_ref)
    return name, url


HOST = "pps.whatsapp.net"
PORT = 443
MAX_BYTES = 1024 * 1024
MAX_URL = 4096
MIMES = {"image/jpeg": b"J", "image/png": b"P", "image/webp": b"W"}
SAFE_HEADERS = {"Host": HOST, "Accept": "image/jpeg, image/png, image/webp",
                "Accept-Encoding": "identity", "Connection": "close"}
TOTAL = 12.0

def target_from_url(url):
    if not isinstance(url, str) or not 1 <= len(url) <= MAX_URL:
        raise Unavailable()
    if not url.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in url) or "\\" in url or "#" in url:
        raise Unavailable()
    if re.search(r"%(?![0-9A-Fa-f]{2})|%(?:0[0-9A-Fa-f]|1[0-9A-Fa-f]|7[fF])", url):
        raise Unavailable()
    try:
        p = urllib.parse.urlsplit(url)
        if (p.scheme != "https" or p.netloc not in (HOST, HOST + ":443") or p.hostname != HOST
                or p.port not in (None, PORT) or p.username is not None or p.password is not None
                or p.fragment or not p.path.startswith("/v/") or len(p.path) <= 3):
            raise Unavailable()
        # Preserve the signed request target byte-for-byte. Only reject ambiguous paths.
        decoded = urllib.parse.unquote(p.path, errors="strict")
        if (decoded.count("/") != p.path.count("/") or "\\" in decoded or "//" in decoded
                or any(s in (".", "..") for s in decoded.split("/"))):
            raise Unavailable()
    except (ValueError, UnicodeError):
        raise Unavailable() from None
    return p.path + ("?" + p.query if p.query else "")


def public_ipv4(values):
    """Pilot is deliberately A-only. Reject the full answer if ANY address is unsafe."""
    if not isinstance(values, (tuple, list)) or not 1 <= len(values) <= 16:
        raise Unavailable()
    addresses = []
    for value in values:
        if not isinstance(value, str):
            raise Unavailable()
        try:
            address = ipaddress.IPv4Address(value)
        except (TypeError, ValueError):
            raise Unavailable() from None
        if (not address.is_global or address.is_private or address.is_reserved or address.is_loopback
                or address.is_link_local or address.is_multicast or address.is_unspecified):
            raise Unavailable()
        addresses.append(str(address))
    return addresses[0]  # one attempt, no fallback/redirect


def resolve_ipv4():
    # Executed ONLY in the hard-timeout child, never by tests or request worker.
    return [answer[4][0] for answer in socket.getaddrinfo(
        HOST, PORT, socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)]


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, address, timeout=2.0):
        self.address = public_ipv4([address])
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        super().__init__(HOST, PORT, timeout=timeout, context=context)

    def connect(self):
        # NO create_connection/getaddrinfo on the validated endpoint. Direct sockaddr,
        # TLS SNI + hostname checking still fixed to the official host.
        raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        try:
            raw.settimeout(self.timeout)
            raw.connect((self.address, PORT))
            self.sock = self._context.wrap_socket(raw, server_hostname=HOST)
        except BaseException:
            raw.close()
            raise


def _jpeg_size(data):
    if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
        return None
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xff:
            return None
        while pos < len(data) and data[pos] == 0xff:
            pos += 1
        if pos >= len(data):
            return None
        marker = data[pos]
        pos += 1
        if marker in (0xda, 0xd9):
            return None
        if marker in (0xd8, 0x01) or 0xd0 <= marker <= 0xd7:
            continue
        if pos + 2 > len(data):
            return None
        length = int.from_bytes(data[pos:pos+2], "big")
        if length < 2 or pos + length > len(data):
            return None
        if marker in (0xc0, 0xc1, 0xc2):
            if length < 8:
                return None
            return (int.from_bytes(data[pos+5:pos+7], "big"),
                    int.from_bytes(data[pos+3:pos+5], "big"))
        pos += length
    return None


def image_size(mime, data):
    if mime == "image/png":
        if (len(data) < 45 or not data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
                or not data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82") or b"acTL" in data):
            return None
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if mime == "image/jpeg":
        return _jpeg_size(data)
    if mime != "image/webp" or len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    if int.from_bytes(data[4:8], "little") + 8 != len(data):
        return None
    kind = data[12:16]
    size = int.from_bytes(data[16:20], "little")
    if size > len(data)-20:
        return None
    if kind == b"VP8X" and size == 10 and not data[20] & 0x02:
        return 1+int.from_bytes(data[24:27], "little"), 1+int.from_bytes(data[27:30], "little")
    if kind == b"VP8L" and size >= 5 and data[20] == 0x2f:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3fff)+1, ((bits >> 14) & 0x3fff)+1
    if kind == b"VP8 " and size >= 10 and data[23:26] == b"\x9d\x01\x2a":
        return (int.from_bytes(data[26:28], "little") & 0x3fff,
                int.from_bytes(data[28:30], "little") & 0x3fff)
    return None


def validate_image(mime, data):
    if not isinstance(mime, str) or mime not in MIMES or not isinstance(data, bytes) or not 1 <= len(data) <= MAX_BYTES:
        raise Unavailable()
    dimensions = image_size(mime, data)
    if not dimensions or not all(1 <= n <= 2048 for n in dimensions):
        raise Unavailable()
    return mime, data


def fetch_cdn(url, *, resolve=resolve_ipv4, connect=PinnedHTTPS):
    target = target_from_url(url)
    address = public_ipv4(resolve())
    conn = connect(address)
    try:
        # http.client doesn't follow redirects. Do not reuse Evolution auth/cookies.
        conn.request("GET", target, headers=dict(SAFE_HEADERS))
        response = conn.getresponse()
        if response.status != 200:
            raise Unavailable()
        headers = {}
        for name, value in response.getheaders():
            name = name.lower()
            if name in ("content-type", "content-length", "content-encoding", "transfer-encoding"):
                if name in headers:
                    raise Unavailable()
                headers[name] = value.strip().lower()
        mime = headers.get("content-type")
        length = headers.get("content-length")
        if (mime not in MIMES or headers.get("content-encoding", "identity") != "identity"
                or headers.get("transfer-encoding", "chunked") != "chunked"
                or ("transfer-encoding" in headers and length is not None)):
            raise Unavailable()
        if length is not None and (not re.fullmatch(r"[0-9]{1,7}", length) or not 1 <= int(length) <= MAX_BYTES):
            raise Unavailable()
        data = response.read(MAX_BYTES+1)
        if length is not None and len(data) != int(length):
            raise Unavailable()
        return validate_image(mime, data)
    finally:
        conn.close()



MAX_PIXELS = 2048 * 2048
MAX_SOURCE = 1024 * 1024
MAX_RESULT = 131072
IMAGE_FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}


def normalize(mime, data):
    if (mime not in IMAGE_FORMATS or not isinstance(data, bytes) or not 1 <= len(data) <= MAX_SOURCE):
        raise ValueError("Imagem indisponível.")
    from io import BytesIO

    from PIL import Image

    try:
        with Image.open(BytesIO(data), formats=[IMAGE_FORMATS[mime]]) as im:
            if im.format != IMAGE_FORMATS[mime] or getattr(im, "n_frames", 1) != 1:
                raise ValueError()
            w, h = im.size
            if not (1 <= w <= 2048 and 1 <= h <= 2048 and w * h <= MAX_PIXELS):
                raise ValueError()
            im.load()
            im.thumbnail((192, 192), Image.Resampling.LANCZOS)
            # New pixels, not .copy(): discard all EXIF, ICC, PNG text, XMP, camera metadata.
            clean = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            out = BytesIO()
            clean.save(out, format="PNG", optimize=True)
            result = out.getvalue()
        if not 1 <= len(result) <= MAX_RESULT:
            raise ValueError()
        return result
    except Exception:
        raise ValueError("Imagem indisponível.") from None


def _child(mode, payload, deadline, *, now=time.monotonic, popen=subprocess.Popen):
    remaining = deadline - now()
    if remaining <= 0 or mode not in ("--contact-worker", "--cdn-worker"):
        raise Unavailable()
    proc = popen([sys.executable, "-I", str(Path(__file__).resolve()), mode],
                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                 env={"LANG": "C.UTF-8"}, close_fds=True, start_new_session=True)
    try:
        remaining = deadline - now()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(mode, 0)
        output, _ = proc.communicate(json.dumps(payload).encode(), timeout=remaining)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.communicate(timeout=0.25)
        except subprocess.TimeoutExpired:
            for stream in (proc.stdin, proc.stdout):
                if stream:
                    stream.close()
        raise Unavailable() from None
    if proc.returncode != 0 or now() >= deadline:
        raise Unavailable()
    if mode == "--contact-worker":
        if len(output) > 8192:
            raise Unavailable()
        result = strict_json(output)
        if not isinstance(result, list) or len(result) != 2:
            raise Unavailable()
        return result
    if len(output) > MAX_RESULT:
        raise Unavailable()
    return validate_image("image/png", output)[1]


def snapshot(origin, instance, number, key, expected_ref, *, child=_child, now=time.monotonic):
    """Provider receives the exact contact; CDN child receives only the vetted URL."""
    deadline = now() + TOTAL
    name, url = child("--contact-worker", {"origin": origin, "instance": instance,
                        "number": number, "key": key, "expected_ref": expected_ref}, deadline)
    name = sanitize_name(name, number)
    if not url:
        return name, None
    try:
        target_from_url(url)
        png = child("--cdn-worker", {"url": url}, deadline)
        if now() >= deadline or not isinstance(png, bytes) or len(png) > MAX_RESULT:
            raise Unavailable()
        return name, validate_image("image/png", png)[1]
    except (Unavailable, ValueError, OSError):
        return name, None


def _worker(mode):
    try:
        payload = strict_json(sys.stdin.buffer.read(16385))
        if not isinstance(payload, dict):
            return 1
        if mode == "--contact-worker":
            name, url = fetch(payload["origin"], payload["instance"], payload["number"],
                              payload["key"], payload["expected_ref"])
            sys.stdout.buffer.write(json.dumps([name, url], ensure_ascii=True).encode())
        elif mode == "--cdn-worker":
            # Constrain decoder in a separate disposable process. No provider key.
            import resource

            resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
            resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
            mime, data = fetch_cdn(payload["url"])
            sys.stdout.buffer.write(normalize(mime, data))
        else:
            return 1
        return 0
    except BaseException:
        # All external details remain in process memory.
        return 1


if __name__ == "__main__":
    sys.exit(_worker(sys.argv[1]) if len(sys.argv) == 2 else 1)
