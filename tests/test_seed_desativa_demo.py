"""Produção: ana, bruno e carla que ainda usam a senha pública do repositório são desativados (nunca apagados)."""

from __future__ import annotations

import pytest

from mooduo import seed
from mooduo.security import hash_password


@pytest.fixture(autouse=True)
def _restaura_usuarios_demo(conn):
    """Estes testes desativam ana/bruno/carla (e um deles confirma a transação): devolve o estado de antes no fim,
    para não afetar os outros testes da sessão."""
    antes = conn.execute("SELECT login, ativo, password_hash FROM core_user WHERE login = ANY(%s)",
                         (list(seed.LOGINS_DEMO) + ["admin"],)).fetchall()
    conn.commit()
    yield
    conn.rollback()
    for login, ativo, ph in antes:
        conn.execute("UPDATE core_user SET ativo = %s, password_hash = %s WHERE login = %s", (ativo, ph, login))
    conn.execute("DELETE FROM studio_audit WHERE action = 'desativar' AND target = 'core.user'")
    conn.commit()


def _estado(conn):
    return dict(conn.execute("SELECT login, ativo FROM core_user WHERE login = ANY(%s)",
                             (list(seed.LOGINS_DEMO),)).fetchall())


def _por_na_senha_publica(conn, logins):
    for login in logins:
        conn.execute("UPDATE core_user SET password_hash = %s, ativo = true WHERE login = %s",
                     (hash_password(seed.SENHA_PUBLICA_ANTIGA), login))


def test_producao_desativa_so_quem_ainda_usa_a_senha_publica(conn, monkeypatch):
    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    _por_na_senha_publica(conn, ["ana", "bruno"])
    conn.execute("UPDATE core_user SET password_hash = %s, ativo = true WHERE login = 'carla'",
                 (hash_password("senha-propria-da-carla"),))
    assert sorted(seed.desativar_usuarios_demo_com_senha_publica(conn)) == ["ana", "bruno"]
    e = _estado(conn)
    assert e["ana"] is False and e["bruno"] is False and e["carla"] is True
    # segunda vez: nada a fazer
    assert seed.desativar_usuarios_demo_com_senha_publica(conn) == []


def test_desenvolvimento_nao_mexe(conn, monkeypatch):
    monkeypatch.setenv("MOODUO_AMBIENTE", "desenvolvimento")
    _por_na_senha_publica(conn, ["ana", "bruno", "carla"])
    assert seed.desativar_usuarios_demo_com_senha_publica(conn) == []
    assert all(_estado(conn).values())


def test_nao_apaga_ninguem_e_registra_auditoria(conn, monkeypatch):
    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    antes = conn.execute("SELECT count(*) FROM core_user").fetchone()[0]
    _por_na_senha_publica(conn, ["bruno"])
    seed.desativar_usuarios_demo_com_senha_publica(conn)
    assert conn.execute("SELECT count(*) FROM core_user").fetchone()[0] == antes
    linhas = conn.execute("SELECT detail FROM studio_audit WHERE action = 'desativar' AND target = 'core.user'").fetchall()
    assert any("bruno" in str(d) for (d,) in linhas)
    assert all("senha-propria" not in str(d) and "pbkdf2" not in str(d) for (d,) in linhas)


def test_admin_nunca_e_desativado(conn, monkeypatch):
    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    conn.execute("UPDATE core_user SET password_hash = %s WHERE login = 'admin'",
                 (hash_password(seed.SENHA_PUBLICA_ANTIGA),))
    seed.desativar_usuarios_demo_com_senha_publica(conn)
    assert conn.execute("SELECT ativo FROM core_user WHERE login = 'admin'").fetchone()[0] is True

def test_cli_plano_e_aplicar(conn, monkeypatch, capsys):
    from mooduo import cli

    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    _por_na_senha_publica(conn, ["bruno"])
    conn.commit()
    assert cli.main(["desativar-demo-senha-publica"]) == 0
    saida = capsys.readouterr().out
    assert "seria desativado" in saida and "so o plano" in saida
    assert _estado(conn)["bruno"] is True
    assert cli.main(["desativar-demo-senha-publica", "--aplicar"]) == 0
    assert "bruno" in capsys.readouterr().out.split("desativados: ")[1]
    assert _estado(conn)["bruno"] is False


def test_aviso_de_senha_publica_ignora_usuarios_inativos(conn, monkeypatch, caplog):
    monkeypatch.setenv("MOODUO_AMBIENTE", "producao")
    _por_na_senha_publica(conn, ["ana", "bruno", "carla"])
    conn.execute("UPDATE core_user SET ativo = false WHERE login = ANY(%s)", (["ana", "bruno", "carla"],))
    with caplog.at_level("WARNING", logger="mooduo.seed"):
        seed.avisar_senhas_publicas(conn)
    assert "senha pública" not in caplog.text
    conn.execute("UPDATE core_user SET ativo = true WHERE login = 'carla'")
    with caplog.at_level("WARNING", logger="mooduo.seed"):
        seed.avisar_senhas_publicas(conn)
    assert "carla" in caplog.text and "ana" not in caplog.text
