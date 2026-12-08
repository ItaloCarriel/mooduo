"""A senha pública do repositório ("mooduo") não pode ser a de ana, bruno e carla em produção ou demo publicada."""

from __future__ import annotations

import inspect
import re

import pytest

from mooduo import seed


def test_variavel_define_a_senha_da_demo(monkeypatch):
    monkeypatch.setenv("MOODUO_DEMO_PASSWORD", "  senha-da-demo-x  ")
    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    assert seed._senha_demo() == ("senha-da-demo-x", False)


def test_producao_sem_variavel_gera_senha_aleatoria_diferente_da_publica(monkeypatch):
    monkeypatch.delenv("MOODUO_DEMO_PASSWORD", raising=False)
    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    s1, gerada1 = seed._senha_demo()
    s2, gerada2 = seed._senha_demo()
    assert gerada1 and gerada2
    assert s1 != seed.SENHA_PUBLICA_ANTIGA and s1 != s2 and len(s1) >= 20


def test_desenvolvimento_sem_variavel_mantem_a_senha_do_readme(monkeypatch):
    monkeypatch.delenv("MOODUO_DEMO_PASSWORD", raising=False)
    monkeypatch.setenv("MOODUO_AMBIENTE", "desenvolvimento")
    assert seed._senha_demo() == ("mooduo", False)
    monkeypatch.delenv("MOODUO_AMBIENTE", raising=False)
    assert seed._senha_demo() == ("mooduo", False)


def test_o_seed_cria_os_usuarios_com_a_senha_resolvida_e_nao_com_a_literal():
    fonte = inspect.getsource(seed.seed)
    assert "DEMO_PASSWORD" in fonte and '"mooduo"' not in fonte
    assert "SENHA_PUBLICA_ANTIGA" not in fonte


def test_nada_imprime_a_senha_aleatoria(monkeypatch, caplog, capsys):
    monkeypatch.setattr(seed, "DEMO_PASSWORD", "segredo-aleatorio-da-demo")
    monkeypatch.setattr(seed, "DEMO_PASSWORD_ALEATORIA", True)
    fonte = inspect.getsource(seed)
    assert "print(" in fonte                                            # só a do admin, já existente e só em terminal
    for linha in fonte.splitlines():
        if re.search(r"(?<![A-Z_])DEMO_PASSWORD(?![A-Z_])", linha) and ("log." in linha or "print(" in linha):
            raise AssertionError(f"a senha da demo não pode ir para log ou terminal: {linha}")


@pytest.mark.parametrize("seed_demo,aleatoria,senha,esperado", [
    (True, False, "mooduo", "publica"), (True, False, "outra", "variavel"),
    (True, True, "x", ""), (False, False, "mooduo", "")])
def test_dica_de_login(monkeypatch, seed_demo, aleatoria, senha, esperado):
    monkeypatch.setattr(seed.settings, "seed_demo", seed_demo)
    monkeypatch.setattr(seed, "DEMO_PASSWORD_ALEATORIA", aleatoria)
    monkeypatch.setattr(seed, "DEMO_PASSWORD", senha)
    assert seed.dica_de_login() == esperado


def test_login_so_mostra_a_senha_publica_quando_ela_vale(monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        monkeypatch.setattr(seed, "DEMO_PASSWORD_ALEATORIA", False)
        monkeypatch.setattr(seed, "DEMO_PASSWORD", "mooduo")
        monkeypatch.setattr(seed.settings, "seed_demo", True)
        assert "senha <b>mooduo</b>" in c.get("/login").text
        monkeypatch.setattr(seed, "DEMO_PASSWORD", "outra-senha")
        txt = c.get("/login").text
        assert "mooduo</b>" not in txt.replace("Mooduo", "") and "senha definida na instalação" in txt
        monkeypatch.setattr(seed, "DEMO_PASSWORD_ALEATORIA", True)
        assert "Demonstração:" not in c.get("/login").text


class _Conn:
    def __init__(self, hashes):
        self.hashes = hashes

    def execute(self, q, params=()):
        class R:
            def __init__(s, rows):
                s.rows = rows

            def fetchall(s):
                return s.rows
        return R([(login, h) for login, h in self.hashes.items()])


def test_aviso_de_senha_publica_em_producao_sem_vazar(monkeypatch, caplog):
    from mooduo.security import hash_password

    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    conn = _Conn({"ana": hash_password("mooduo"), "bruno": hash_password("outra-coisa"), "carla": hash_password("mooduo")})
    with caplog.at_level("WARNING", logger="mooduo.seed"):
        seed.avisar_senhas_publicas(conn)
    assert "ana, carla" in caplog.text and "bruno" not in caplog.text
    assert "mooduo," not in caplog.text and "senha pública" in caplog.text
    caplog.clear()
    monkeypatch.setenv("MOODUO_AMBIENTE", "desenvolvimento")
    with caplog.at_level("WARNING", logger="mooduo.seed"):
        seed.avisar_senhas_publicas(conn)
    assert caplog.text == ""
