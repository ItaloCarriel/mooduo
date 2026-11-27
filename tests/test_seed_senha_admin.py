"""Senha do Administrador vem de MOODUO_ADMIN_PASSWORD (nunca fixa no código)."""

from __future__ import annotations

import os

from mooduo import seed
from mooduo.security import hash_password, verify_password


def test_senha_vem_da_variavel(monkeypatch):
    monkeypatch.setenv("MOODUO_ADMIN_PASSWORD", "  senha-do-env-teste  ")
    assert seed._senha_admin() == ("senha-do-env-teste", False)


def test_sem_variavel_gera_senha_aleatoria(monkeypatch):
    monkeypatch.delenv("MOODUO_ADMIN_PASSWORD", raising=False)
    s1, gerada1 = seed._senha_admin()
    s2, gerada2 = seed._senha_admin()
    assert gerada1 and gerada2
    assert len(s1) >= 12 and s1 != s2


def test_testes_usam_senha_descartavel():
    assert seed.ADMIN_PASSWORD == os.environ["MOODUO_ADMIN_PASSWORD"]
    assert not seed.ADMIN_PASSWORD_GERADA


def test_aviso_nao_mostra_senha_no_log(monkeypatch, caplog, capsys):
    monkeypatch.setattr(seed, "ADMIN_PASSWORD", "segredo-que-nao-pode-vazar")
    monkeypatch.setattr(seed.sys.stdout, "isatty", lambda: False, raising=False)
    with caplog.at_level("WARNING", logger="mooduo.seed"):
        seed._avisar_senha_gerada()
    assert "MOODUO_ADMIN_PASSWORD" in caplog.text
    assert "segredo-que-nao-pode-vazar" not in caplog.text
    assert "segredo-que-nao-pode-vazar" not in capsys.readouterr().out


class _Conn:
    """Conexão falsa: o admin ainda está na senha de demonstração."""

    def __init__(self):
        self.updates = []
        self._ph = hash_password(seed.DEMO_PASSWORD)

    def execute(self, q, params=()):
        if q.startswith("SELECT"):
            ph = self._ph

            class R:
                def fetchone(self):
                    return ("u1", "Administrador", ph)
            return R()
        self.updates.append((q, params))

    def transaction(self):
        import contextlib
        return contextlib.nullcontext()


def test_admin_na_senha_demo_so_troca_com_variavel(monkeypatch):
    monkeypatch.setattr(seed, "ADMIN_PASSWORD_GERADA", True)
    c = _Conn()
    seed.garantir_administrador(c)
    assert c.updates == []                       # sem a variável, não troca para uma senha que ninguém conhece

    monkeypatch.setattr(seed, "ADMIN_PASSWORD_GERADA", False)
    monkeypatch.setattr(seed, "ADMIN_PASSWORD", "senha-nova-do-env")
    c = _Conn()
    seed.garantir_administrador(c)
    assert len(c.updates) == 1
    assert verify_password("senha-nova-do-env", c.updates[0][1][0])
