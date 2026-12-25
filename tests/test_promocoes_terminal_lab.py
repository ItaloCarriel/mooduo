from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mooduo.addons.mooduo_pos_retail import promocoes_terminal_lab as T


@contextmanager
def rejects(error=ValueError):
    try:
        yield
    except error:
        return
    raise AssertionError('Esperava ValueError')


def make_lab(tmp_path):
    keys = [Ed25519PrivateKey.generate() for _ in range(3)]
    issuer, authority, terminal = keys
    instant = datetime.now(timezone.utc).replace(microsecond=0)
    doc = {k: str(uuid4()) for k in ("empresa", "uso", "caixa", "sessao", "venda", "uuid_local", "forma")}
    doc.update(v=1, permite_cobrar_offline=False, chave_sha256=T.public_hash(issuer.public_key()),
               liquido_centavos="900", inicio=instant.isoformat(), fim=(instant + timedelta(minutes=2)).isoformat())
    raw = T.canonical(doc)
    sig = issuer.sign(T.VOUCHER + raw)
    state = [0]
    local = T.open_ledger(tmp_path / "terminal.db")
    central = T.open_ledger(tmp_path / "server.db")
    device = T.Terminal(local, terminal, issuer.public_key(), authority.public_key(), monotonic_ns=lambda: state[0])
    return device, central, keys, state, raw, sig, T.milliseconds(doc["inicio"]), tmp_path


def activate(lab):
    device, central, (issuer, authority, terminal), state, raw, sig, ms, _ = lab
    nonce = device.challenge_online()
    lease = T.issue_lease(central, raw, sig, issuer=issuer.public_key(), authority=authority,
                          terminal=terminal.public_key(), nonce=nonce, wall_ms=ms)
    state[0] += 50000000
    device.activate_online(*lease, raw, sig)
    return lease


def test_durable_consume_restart_and_reconcile(tmp_path):
    lab = make_lab(tmp_path)
    device, central, (issuer, authority, terminal), _, raw, sig, _, directory = lab
    activate(lab)
    first = device.consume(raw, sig)
    assert device.consume(raw, sig) == first
    device.ledger.close()
    reopened = T.open_ledger(directory / "terminal.db")
    restarted = T.Terminal(reopened, terminal, issuer.public_key(), authority.public_key())
    assert restarted.consume(raw, sig) == first
    kwargs = dict(terminal=terminal.public_key(), issuer=issuer.public_key(), authority=authority.public_key())
    a = T.reconcile(central, *first, raw, sig, **kwargs)
    b = T.reconcile(central, *first, raw, sig, **kwargs)
    assert a == b == {"estado": "pendente", "pagamento_comprovado": False, "permite_cobrar_offline": False}
    assert central.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_expiration_restart_and_wrong_terminal(tmp_path):
    lab = make_lab(tmp_path)
    device, central, (issuer, authority, terminal), state, raw, sig, ms, directory = lab
    with rejects():
        device.consume(raw, sig)
    lease = activate(lab)
    other = Ed25519PrivateKey.generate()
    with rejects():
        T.issue_lease(central, raw, sig, issuer=issuer.public_key(), authority=authority,
                      terminal=other.public_key(), nonce="a" * 64, wall_ms=ms)
    state[0] += 120 * 10**9
    with rejects():
        device.consume(raw, sig)
    restarted = T.Terminal(T.open_ledger(directory / "terminal.db"), terminal, issuer.public_key(), authority.public_key())
    with rejects():
        restarted.consume(raw, sig)
    restarted.challenge_online()
    with rejects():
        restarted.activate_online(*lease, raw, sig)


def test_signed_window_and_conflicting_replay(tmp_path):
    lab = make_lab(tmp_path)
    device, central, (issuer, authority, terminal), _, raw, sig, _, _ = lab
    activate(lab)
    receipt, signature = device.consume(raw, sig)
    kwargs = dict(terminal=terminal.public_key(), issuer=issuer.public_key(), authority=authority.public_key())
    T.reconcile(central, receipt, signature, raw, sig, **kwargs)
    obj = T.json.loads(receipt)
    obj["inicio_ms"] += 1
    obj["fim_ms"] += 1
    altered = T.canonical(obj)
    with rejects():
        T.reconcile(central, altered, terminal.sign(T.RECEIPT + altered), raw, sig, **kwargs)


def test_concurrent_consumption_and_reconciliation(tmp_path):
    lab = make_lab(tmp_path)
    device, central, (issuer, authority, terminal), state, raw, sig, _, directory = lab
    activate(lab)
    # Dois workers do mesmo serviço, com mesma âncora confiável e conexões distintas.
    barrier = Barrier(2)

    def consume():
        local = T.open_ledger(directory / "terminal.db")
        try:
            worker = T.Terminal(local, terminal, issuer.public_key(), authority.public_key(),
                                monotonic_ns=lambda: state[0])
            worker.anchor = device.anchor
            barrier.wait(timeout=5)
            return worker.consume(raw, sig)
        finally:
            local.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        p, q = [pool.submit(consume) for _ in range(2)]
        first, second = p.result(timeout=10), q.result(timeout=10)
    assert first == second
    assert device.ledger.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1
    barrier = Barrier(2)

    def receive():
        conn = T.open_ledger(directory / "server.db")
        try:
            barrier.wait(timeout=5)
            return T.reconcile(conn, *first, raw, sig, terminal=terminal.public_key(),
                               issuer=issuer.public_key(), authority=authority.public_key())
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        p, q = [pool.submit(receive) for _ in range(2)]
        assert p.result(timeout=10) == q.result(timeout=10)
    assert central.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_invalid_signatures_and_altered_payload(tmp_path):
    lab = make_lab(tmp_path)
    device, central, (issuer, authority, terminal), _, raw, sig, _, _ = lab
    activate(lab)
    bad_sig = bytes([sig[0] ^ 1]) + sig[1:]
    with rejects(InvalidSignature):
        device.consume(raw, bad_sig)
    proof, signed = device.consume(raw, sig)
    kwargs = dict(terminal=terminal.public_key(), issuer=issuer.public_key(), authority=authority.public_key())
    with rejects(InvalidSignature):
        T.reconcile(central, proof, bytes([signed[0] ^ 1]) + signed[1:], raw, sig, **kwargs)
    obj = T.json.loads(proof)
    obj["total_centavos"] = "1"
    tampered = T.canonical(obj)
    with rejects(InvalidSignature):
        T.reconcile(central, tampered, signed, raw, sig, **kwargs)
    with rejects(ValueError):
        T.reconcile(central, tampered, terminal.sign(T.RECEIPT + tampered), raw, sig, **kwargs)
    assert central.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0
