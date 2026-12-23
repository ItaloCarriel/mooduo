"""Ponto eletrônico, Fase 1: marcação imutável, numerada (NSR) e encadeada por hash (Portaria MTP 671/2021)."""

from __future__ import annotations

import base64

import psycopg
import pytest

from mooduo.addons.mooduo_ponto import servico as P

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
JPEG = b"\xff\xd8\xff" + b"0" * 32


def _data_url(dados: bytes, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(dados).decode()


def _funcionario_com_jornada(env, login: str):
    from tests.msg_helpers import funcionario, usuario

    uid = usuario(env, login, env.company_id)
    parceiro = funcionario(env, f"Funcionário {login}")
    env.conn.execute("UPDATE core_user SET parceiro_id=%s WHERE id=%s", (parceiro.id, uid))
    jornada = env.conn.execute(
        "INSERT INTO ponto_jornada (id, company_id, nome) VALUES (gen_random_uuid(), %s, 'Comercial') RETURNING id",
        (env.company_id,)).fetchone()[0]
    # A vigência segue a data local da empresa, não CURRENT_DATE do banco.
    from mooduo import clock

    env.conn.execute(
        "INSERT INTO ponto_vinculo (id, company_id, parceiro_id, jornada_id, inicio) "
        "VALUES (gen_random_uuid(), %s, %s, %s, %s)",
        (env.company_id, parceiro.id, jornada, clock.hoje(env)))
    env.user_id = uid
    return uid


def _bater(env, foto=None, lat=-9.9, lon=-67.8, precisao=8.5):
    return P.registrar(env, foto_data_url=foto or _data_url(JPEG, "image/jpeg"), latitude=lat, longitude=lon,
                       precisao=precisao, origem="web", ip="127.0.0.1")


def test_marcacoes_saem_numeradas_sem_buraco_e_encadeadas(make_env):
    with make_env("A") as env:
        _funcionario_com_jornada(env, "ponto.um")
        primeira = _bater(env)
        segunda = _bater(env, foto=_data_url(PNG, "image/png"))
        assert (primeira["nsr"], segunda["nsr"]) == (1, 2)
        ligada = env.conn.execute("SELECT hash_anterior FROM ponto_marcacao WHERE nsr = 2").fetchone()[0]
        assert ligada == primeira["hash"]
        assert P.verificar_cadeia(env) == []


def test_sem_vinculo_a_marcacao_e_recusada(make_env):
    from tests.msg_helpers import funcionario, usuario

    with make_env("A") as env:
        uid = usuario(env, "ponto.sem.vinculo", env.company_id)
        env.conn.execute("UPDATE core_user SET parceiro_id=%s WHERE id=%s", (funcionario(env).id, uid))
        env.user_id = uid
        with pytest.raises(P.PontoErro, match="vínculo|RH"):
            _bater(env)


@pytest.mark.parametrize("foto", [
    "texto qualquer",
    _data_url(b"isto nao e imagem" * 4, "image/jpeg"),
    _data_url(PNG, "image/jpeg"),                    # cabeçalho PNG com tipo JPEG
    _data_url(b"", "image/png"),
    "data:image/gif;base64," + base64.b64encode(b"GIF89a").decode(),
])
def test_foto_invalida_e_recusada(make_env, foto):
    with make_env("A") as env:
        _funcionario_com_jornada(env, "ponto.foto")
        with pytest.raises(P.PontoErro):
            _bater(env, foto=foto)


def test_foto_maior_que_o_limite_e_recusada(make_env):
    grande = b"\xff\xd8\xff" + b"0" * (P.TAMANHO_MAXIMO_FOTO + 1)
    with make_env("A") as env:
        _funcionario_com_jornada(env, "ponto.grande")
        with pytest.raises(P.PontoErro, match="2 MB"):
            _bater(env, foto=_data_url(grande, "image/jpeg"))


@pytest.mark.parametrize("lat, lon", [(91, 0), (0, 181), ("abc", 0), (None, 0), ("nan", 0)])
def test_gps_invalido_e_recusado(make_env, lat, lon):
    with make_env("A") as env:
        _funcionario_com_jornada(env, "ponto.gps")
        with pytest.raises(P.PontoErro, match="GPS|localização"):
            _bater(env, lat=lat, lon=lon)


def test_marcacao_nao_pode_ser_alterada_nem_apagada(make_env):
    with make_env("A") as env:
        _funcionario_com_jornada(env, "ponto.imutavel")
        _bater(env)
        with pytest.raises(psycopg.errors.RaiseException, match="imutável"):
            with env.conn.transaction():
                env.conn.execute("UPDATE ponto_marcacao SET origem = 'mobile' WHERE nsr = 1")
        with pytest.raises(psycopg.errors.RaiseException, match="imutável"):
            with env.conn.transaction():
                env.conn.execute("DELETE FROM ponto_marcacao WHERE nsr = 1")


def test_troca_feita_por_fora_do_trigger_aparece_na_conferencia(make_env):
    """Quem contornar o trigger (superusuário, backup restaurado) quebra a cadeia, e a conferência aponta."""
    with make_env("A") as env:
        _funcionario_com_jornada(env, "ponto.adulterado")
        _bater(env)
        _bater(env)
        env.conn.execute("ALTER TABLE ponto_marcacao DISABLE TRIGGER ponto_marcacao_imutavel")
        env.conn.execute("UPDATE ponto_marcacao SET latitude = 1.000000 WHERE nsr = 1")
        env.conn.execute("ALTER TABLE ponto_marcacao ENABLE TRIGGER ponto_marcacao_imutavel")
        problemas = P.verificar_cadeia(env)
        assert "NSR 1: conteúdo alterado" in problemas


def test_registro_apagado_por_fora_aparece_como_buraco(make_env):
    with make_env("A") as env:
        _funcionario_com_jornada(env, "ponto.buraco")
        _bater(env)
        _bater(env)
        _bater(env)
        env.conn.execute("ALTER TABLE ponto_marcacao DISABLE TRIGGER ponto_marcacao_imutavel")
        env.conn.execute("DELETE FROM ponto_marcacao WHERE nsr = 2")
        env.conn.execute("ALTER TABLE ponto_marcacao ENABLE TRIGGER ponto_marcacao_imutavel")
        assert any("NSR 2 ausente" in p for p in P.verificar_cadeia(env))


def test_decodificar_aceita_jpeg_e_png_reais():
    assert P.decodificar_foto(_data_url(JPEG, "image/jpeg")) == (JPEG, "image/jpeg")
    assert P.decodificar_foto(_data_url(PNG, "image/png")) == (PNG, "image/png")


def test_vinculo_respeita_data_local_e_nao_antecipa_vigencia(make_env, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    from mooduo import clock

    # 03h UTC ainda é o dia anterior na empresa. O vínculo criado hoje não
    # pode ser recusado por uma data default do banco adiantada em um dia.
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 12, 23, 3, tzinfo=timezone.utc))
    monkeypatch.setattr(clock, "fuso", lambda env=None: ZoneInfo("America/Manaus"))
    with make_env("A") as env:
        _funcionario_com_jornada(env, "ponto.fuso")
        assert clock.hoje(env).isoformat() == "2026-12-22"
        assert _bater(env)["nsr"] == 1
        env.conn.execute("UPDATE ponto_vinculo SET inicio=%s WHERE company_id=%s",
                         (clock.hoje(env) + timedelta(days=1), env.company_id))
        with pytest.raises(P.PontoErro, match="vínculo"):
            _bater(env)
