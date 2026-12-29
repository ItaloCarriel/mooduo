"""Retention worker can run independently of every business scheduler."""
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

from mooduo.addons.mooduo_whatsapp import evolution_chat_profiles as P


class StopAfter:
    def __init__(self, checks):
        self.checks = iter(checks)

    def is_set(self):
        return False

    def wait(self, interval):
        assert interval == P.CLEANUP_INTERVAL
        return next(self.checks)()


def test_cleanup_readiness_fail_closed_without_general_scheduler(monkeypatch):
    company = str(uuid4())
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", company)
    monkeypatch.setenv(P.FLAG, "1")
    monkeypatch.setattr(P, "_last_cleanup", None)
    monkeypatch.setattr(P, "time", SimpleNamespace(monotonic=lambda: 100))
    assert not P.enabled()
    checks = iter([True, False, RuntimeError("never expose details"), True])

    def purge():
        result = next(checks)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(P, "purge", purge)

    def first():
        assert P.enabled()
        monkeypatch.setenv(P.FLAG, "0")
        assert not P.enabled()
        monkeypatch.setenv(P.FLAG, "1")
        monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(uuid4()))
        assert not P.enabled()
        monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", company)
        return False

    def unavailable():
        assert not P.enabled()
        return False

    def final():
        assert P.enabled()
        return True

    P.cleanup_loop(StopAfter([first, unavailable, unavailable, final]))
    assert not P.enabled()


def test_cleanup_readiness_expires_and_requires_exact_pin(monkeypatch):
    company = uuid4()
    monkeypatch.setenv(P.FLAG, "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(company))
    monkeypatch.setattr(P, "_last_cleanup", (company, 100))
    monkeypatch.setattr(P, "time", SimpleNamespace(monotonic=lambda: 219.9))
    assert P.enabled()
    monkeypatch.setattr(P, "time", SimpleNamespace(monotonic=lambda: 220))
    assert not P.enabled()
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", company.hex)
    assert P.cleanup_company() is None


def test_purge_scopes_direct_transaction_without_orm_hooks(monkeypatch):
    company = uuid4()
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(company))
    calls = []

    class Conn:
        def transaction(self):
            return nullcontext()

        def execute(self, sql, params=()):
            calls.append((sql, params))
            return self

        def fetchone(self):
            return (True,)

    class Pool:
        def connection(self, *, timeout):
            assert timeout == 3
            return nullcontext(Conn())

    monkeypatch.setattr(P.db, "init_pool", lambda: Pool())

    def no_orm(*_a, **_kw):
        raise AssertionError("ORM hooks must not run")

    monkeypatch.setattr(P.db, "pooled_env", no_orm)
    assert P.purge()
    assert len(calls) == 6
    assert calls[2][1] == ("{" + str(company) + "}", "")
    assert calls[4][0].lstrip().startswith("UPDATE wa_evo_perfil_cache")
    assert calls[5][0].lstrip().startswith("DELETE FROM wa_evo_perfil_cache")
    assert calls[4][1] == calls[5][1] == (company,)
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY")
    assert not P.purge()
    assert len(calls) == 6
