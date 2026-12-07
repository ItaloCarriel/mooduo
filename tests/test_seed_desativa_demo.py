"""Produção: ana, bruno e carla que ainda usam a senha pública do repositório são desativados (nunca apagados)."""

from __future__ import annotations

from mooduo import seed
from mooduo.security import hash_password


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