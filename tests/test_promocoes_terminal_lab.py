from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mooduo.addons.mooduo_pos_retail import promocoes_terminal_lab as T


@contextmanager
def rejects():
    try:
        yield
    except ValueError:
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
