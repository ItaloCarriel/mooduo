"""Revisão do PR #222: B1 (token fora de settings_value/sincronização) e B2 (quarentena sem acesso das empresas)."""

from __future__ import annotations

import json

import pytest
from psycopg import errors

from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_whatsapp import credenciais as CR
from mooduo.addons.mooduo_whatsapp import envio_wa as WA
from tests.test_whatsapp_cloud import _payload_status, _processar_com_env


def _outbox_settings(env, key):
    return env.conn.execute(
        "SELECT count(*) FROM sync_outbox o JOIN settings_value s ON s.id = o.aggregate_id"
        " WHERE o.aggregate_type = 'settings.value' AND s.key = %s", (key,)).fetchone()[0]


def _gravar_settings_direto(env, key, valor):
    """Grava em settings_value pelo ORM, como um valor antigo (sem passar pela tela)."""
    rec = env["settings.value"].search(S.Filter.and_(S.Filter.eq("key", key), S.Filter.eq("company_id", env.company_id)))
    if rec:
        rec.write({"value": valor})
    else:
        env["settings.value"].create({"key": key, "value": valor, "company_id": env.company_id})


# ------------------------------------------------------------------ B1
def test_tela_grava_o_token_cifrado_em_wa_credencial_e_nao_em_settings(make_env):
    with make_env("A") as env:
        S.set_values(env, {"servicos.wa_token": "TOKEN-SECRETO-123"})
        assert env.conn.execute("SELECT count(*) FROM settings_value WHERE key = 'servicos.wa_token'"
                                " AND value IS NOT NULL").fetchone()[0] == 0
        enc = env.conn.execute("SELECT token_enc, kid FROM wa_credencial WHERE company_id = %s",
                               (env.company_id,)).fetchone()
        assert enc and enc[0] and "TOKEN-SECRETO-123" not in enc[0]
        assert enc[1] == CR.KID
        assert CR.token(env) == "TOKEN-SECRETO-123"
        assert WA._token(env) == "TOKEN-SECRETO-123"


def test_tela_mostra_so_definido_e_nunca_o_token(make_env):
    with make_env("A") as env:
        assert S.get_values_info(env, ["servicos.wa_token"])["servicos.wa_token"]["value"] in (None, "")
        S.set_values(env, {"servicos.wa_token": "TOKEN-SECRETO-123"})
        info = S.get_values_info(env, ["servicos.wa_token"])["servicos.wa_token"]
        assert info["value"] == "definido"
        assert "TOKEN-SECRETO-123" not in json.dumps(info, default=str)
        # em branco = mantém
        S.set_values(env, {"servicos.wa_token": S.MANTER})
        assert CR.token(env) == "TOKEN-SECRETO-123"
        # limpar
        S.set_values(env, {"servicos.wa_token": None})
        assert CR.token(env) is None
        assert S.get_values_info(env, ["servicos.wa_token"])["servicos.wa_token"]["value"] in (None, "")


def test_valor_antigo_em_settings_e_migrado_cifrado(make_env):
    with make_env("A") as env:
        _gravar_settings_direto(env, "servicos.wa_token", "TOKEN-ANTIGO")
        _gravar_settings_direto(env, "servicos.wa_chave", "CHAVE-EVOLUTION-ANTIGA")
        r = CR.migrar_segredos_antigos(env.conn)
        assert r["token"] >= 1 and r["evolution"] >= 1
        assert env.conn.execute("SELECT count(*) FROM settings_value WHERE key IN ('servicos.wa_token','servicos.wa_chave')"
                                " AND value IS NOT NULL").fetchone()[0] == 0
        assert CR.token(env) == "TOKEN-ANTIGO"
        arq = env.conn.execute("SELECT valor_enc FROM wa_credencial_arquivo WHERE company_id = %s AND origem = %s",
                               (env.company_id, "servicos.wa_chave")).fetchone()
        assert arq and "CHAVE-EVOLUTION-ANTIGA" not in arq[0]
        assert CR.decifrar(arq[0]) == "CHAVE-EVOLUTION-ANTIGA"
        assert CR.migrar_segredos_antigos(env.conn) == {"token": 0, "evolution": 0, "globais": 0}   # idempotente


def test_segredos_do_whatsapp_nao_entram_na_sync_outbox(make_env):
    with make_env("A") as env:
        antes_token = _outbox_settings(env, "servicos.wa_token")
        antes_chave = _outbox_settings(env, "servicos.wa_chave")
        antes_outra = _outbox_settings(env, "servicos.wa_instancia")
        _gravar_settings_direto(env, "servicos.wa_token", "TOKEN-ORM")
        _gravar_settings_direto(env, "servicos.wa_chave", "CHAVE-ORM")
        _gravar_settings_direto(env, "servicos.wa_instancia", "instancia-normal")
        assert _outbox_settings(env, "servicos.wa_token") == antes_token
        assert _outbox_settings(env, "servicos.wa_chave") == antes_chave
        assert _outbox_settings(env, "servicos.wa_instancia") > antes_outra      # as outras seguem publicando


def test_tabelas_novas_ficam_fora_da_sincronizacao(make_env):
    from mooduo.orm.registry import registry

    with make_env("A") as env:
        antes = env.conn.execute("SELECT count(*) FROM sync_outbox").fetchone()[0]
        CR.gravar_token(env, "TOKEN-NOVO")
        CR._arquivar_evolution(env.conn, env.company_id, "EVO")
        assert env.conn.execute("SELECT count(*) FROM sync_outbox").fetchone()[0] == antes
    publicados = [m for m in registry.values() if getattr(m, "_table", None) in
                  ("wa_credencial", "wa_credencial_arquivo", "wa_evento_quarentena") and getattr(m, "_sync_publish", False)]
    assert publicados == []


def test_credencial_de_outra_empresa_nao_aparece(make_env, companies):
    with make_env("A", allowed="A") as env:
        CR.gravar_token(env, "TOKEN-A")
    with make_env("B", allowed="B") as env:
        assert env.conn.execute("SELECT count(*) FROM wa_credencial").fetchone()[0] == 0
        with pytest.raises(errors.InsufficientPrivilege):
            with env.conn.transaction():
                env.conn.execute("INSERT INTO wa_credencial (id, company_id) VALUES (gen_random_uuid(), %s)",
                                 (companies["A"],))


# ------------------------------------------------------------------ B2
def test_evento_com_empresa_nula_falha(make_env):
    with make_env("A") as env:
        # barrado pela política de RLS (linha sem empresa) ou pela restrição NOT NULL
        with pytest.raises((errors.NotNullViolation, errors.InsufficientPrivilege)):
            with env.conn.transaction():
                env.conn.execute("INSERT INTO wa_evento_entrada (id, company_id, tipo, bruto)"
                                 " VALUES (gen_random_uuid(), NULL, 'outro', '{}'::jsonb)")


def test_numero_desconhecido_vai_para_a_quarentena_e_empresa_nao_ve(make_env):
    with make_env("A") as env:
        S.set_values(env, {"servicos.wa_phone_number_id": "111222333"})
        r = _processar_com_env(env, _payload_status("999999", "wamid.Q1", "sent"), lambda pnid: [])
        assert r["sem_empresa"] == 1
        assert env.conn.execute("SELECT count(*) FROM wa_evento_entrada WHERE phone_number_id = '999999'"
                                ).fetchone()[0] == 0
        # a sessão da empresa, sem a marca de sistema, não vê a quarentena
        env.conn.execute("SELECT set_config('mooduo.wa_sistema', '', true)")
        assert env.conn.execute("SELECT count(*) FROM wa_evento_quarentena WHERE phone_number_id = '999999'"
                                ).fetchone()[0] == 0
        env.conn.execute("SELECT set_config('mooduo.wa_sistema', '1', true)")
        row = env.conn.execute("SELECT motivo FROM wa_evento_quarentena WHERE phone_number_id = '999999'").fetchone()
        assert row and "desconhecido" in row[0]
        # repetição: idempotente
        r = _processar_com_env(env, _payload_status("999999", "wamid.Q1", "sent"), lambda pnid: [])
        assert r["repetidos"] == 1


def test_empresa_nao_grava_na_quarentena(make_env):
    with make_env("A") as env:
        env.conn.execute("SELECT set_config('mooduo.wa_sistema', '', true)")
        with pytest.raises(errors.InsufficientPrivilege):
            with env.conn.transaction():
                env.conn.execute("INSERT INTO wa_evento_quarentena (id, tipo, motivo, bruto)"
                                 " VALUES (gen_random_uuid(), 'outro', 'x', '{}'::jsonb)")
