"""R-b da revisão do #222: os tokens antigos do WhatsApp saem de settings_value na primeira volta do agendador,
sem depender de alguém abrir Configurações."""

from __future__ import annotations

import contextlib

import pytest

from mooduo.addons.mooduo_service import envio as EV
from mooduo.addons.mooduo_whatsapp import credenciais as CR
from mooduo.addons.mooduo_whatsapp import envio_wa as WA
from tests.test_whatsapp_revisao import _gravar_settings_direto


@pytest.fixture(autouse=True)
def _volta_nova(monkeypatch):
    monkeypatch.setattr(EV, "_wa_segredos_migrados", False)


def _segredos_em_settings(env) -> int:
    return env.conn.execute("SELECT count(*) FROM settings_value WHERE key IN ('servicos.wa_token','servicos.wa_chave')"
                            " AND value IS NOT NULL").fetchone()[0]


def test_primeira_volta_migra_os_tokens_antigos_uma_vez(make_env, monkeypatch):
    monkeypatch.setattr(WA, "modulo_instalado", lambda conn: True)
    with make_env("A") as env:
        _gravar_settings_direto(env, "servicos.wa_token", "TOKEN-ANTIGO-TICK")
        _gravar_settings_direto(env, "servicos.wa_chave", "CHAVE-EVOLUTION-TICK")
        r = EV.migrar_segredos_whatsapp(env.conn)
        assert r["token"] >= 1 and r["evolution"] >= 1
        assert _segredos_em_settings(env) == 0
        assert CR.token(env) == "TOKEN-ANTIGO-TICK"
        # a partir daí, as voltas seguintes não rodam de novo
        _gravar_settings_direto(env, "servicos.wa_token", "OUTRO")
        assert EV.migrar_segredos_whatsapp(env.conn) is None
        assert _segredos_em_settings(env) == 1


def test_sem_o_modulo_instalado_nao_mexe_em_nada(make_env, monkeypatch):
    monkeypatch.setattr(WA, "modulo_instalado", lambda conn: False)
    with make_env("A") as env:
        _gravar_settings_direto(env, "servicos.wa_token", "TOKEN-SEM-MODULO")
        assert EV.migrar_segredos_whatsapp(env.conn) is None
        assert _segredos_em_settings(env) == 1


def test_tick_envio_migra_antes_de_enviar_e_falha_nao_derruba(make_env, monkeypatch):
    """tick_envio chama a migração na conexão da primeira volta; se ela falhar, o envio segue e a próxima volta tenta."""
    from mooduo import db

    monkeypatch.setattr(WA, "modulo_instalado", lambda conn: True)
    with make_env("A") as env:
        _gravar_settings_direto(env, "servicos.wa_token", "TOKEN-DO-TICK")

        class _Pool:
            def connection(self):
                return contextlib.nullcontext(env.conn)

        monkeypatch.setattr(db, "init_pool", lambda: _Pool())
        empresas_vistas = []

        @contextlib.contextmanager
        def _pooled_env(*, user_id, company_id, company_ids):
            empresas_vistas.append(company_id)
            raise RuntimeError("sem envio neste teste")
            yield  # pragma: no cover

        monkeypatch.setattr(db, "pooled_env", _pooled_env)

        original = CR.migrar_segredos_antigos
        monkeypatch.setattr(CR, "migrar_segredos_antigos", lambda conn: (_ for _ in ()).throw(RuntimeError("falhou")))
        EV.tick_envio()                                   # a falha da migração não impede a volta pelas empresas
        assert empresas_vistas and EV._wa_segredos_migrados is False
        assert _segredos_em_settings(env) == 1

        monkeypatch.setattr(CR, "migrar_segredos_antigos", original)
        EV.tick_envio()
        assert EV._wa_segredos_migrados is True
        assert _segredos_em_settings(env) == 0
        assert CR.token(env) == "TOKEN-DO-TICK"
