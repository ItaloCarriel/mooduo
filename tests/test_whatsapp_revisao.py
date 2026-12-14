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
        assert CR.decifrar(arq[0]) == ("CHAVE-EVOLUTION-ANTIGA", False)
        assert CR.migrar_segredos_antigos(env.conn) == {"token": 0, "evolution": 0, "globais": 0,
                                                        "recifrados": 0}   # idempotente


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



# ------------------------------------------------------------------ revisão rev 1.8: R-b, R-e, R-d, R-v
def test_rb_migracao_no_agendador_sem_abrir_a_tela(make_env):
    from mooduo.addons.mooduo_service import envio as EV

    with make_env("A") as env:
        _gravar_settings_direto(env, "servicos.wa_token", "TOKEN-DO-AGENDADOR")
        _gravar_settings_direto(env, "servicos.wa_chave", "CHAVE-EVOLUTION-AGENDADOR")
        r = EV.migrar_segredos_whatsapp(env.conn)
        assert r and r["token"] >= 1 and r["evolution"] >= 1
        vals = dict(env.conn.execute("SELECT key, value FROM settings_value WHERE company_id = %s AND key IN"
                                     " ('servicos.wa_token', 'servicos.wa_chave')", (env.company_id,)).fetchall())
        assert vals == {"servicos.wa_token": None, "servicos.wa_chave": None}      # a linha fica, o valor vira NULL
        assert CR.token(env) == "TOKEN-DO-AGENDADOR"
        arq = env.conn.execute("SELECT valor_enc, kid FROM wa_credencial_arquivo WHERE company_id = %s AND origem = %s",
                               (env.company_id, "servicos.wa_chave")).fetchone()
        assert CR.decifrar(arq[0])[0] == "CHAVE-EVOLUTION-AGENDADOR" and arq[1] == CR.KID
        again = EV.migrar_segredos_whatsapp(env.conn)                               # idempotente
        assert again["token"] == 0 and again["evolution"] == 0
        assert CR.token(env) == "TOKEN-DO-AGENDADOR"


def test_rb_tick_envio_chama_a_migracao_uma_vez(monkeypatch):
    from mooduo.addons.mooduo_service import envio as EV

    chamadas = []
    monkeypatch.setattr(EV, "_wa_segredos_migrados", [False])
    monkeypatch.setattr(EV, "migrar_segredos_whatsapp", lambda conn: chamadas.append(1) or {})
    monkeypatch.setattr(EV, "canais_ligados", lambda env: [])                       # nada é enviado
    EV.tick_envio()
    EV.tick_envio()
    assert chamadas == [1]


def test_re_rotulo_proprio_e_leitura_do_rotulo_antigo(make_env):
    from mooduo.addons.mooduo_email import cripto

    with make_env("A") as env:
        antigo = cripto.cifrar("TOKEN-ROTULO-SMTP")                                # como o commit 4762636 gravava
        env.conn.execute("INSERT INTO wa_credencial (id, company_id, token_enc, kid) VALUES (gen_random_uuid(), %s, %s, %s)"
                         " ON CONFLICT (company_id) DO UPDATE SET token_enc = EXCLUDED.token_enc, kid = EXCLUDED.kid",
                         (env.company_id, antigo, CR.KID_ANTIGO))
        with pytest.raises(cripto.SenhaIlegivel):
            cripto.decifrar(antigo, CR.ROTULO)                                     # rótulos diferentes, chaves diferentes
        assert CR.token(env) == "TOKEN-ROTULO-SMTP"                                # cai no antigo…
        enc, kid = env.conn.execute("SELECT token_enc, kid FROM wa_credencial WHERE company_id = %s",
                                    (env.company_id,)).fetchone()
        assert kid == CR.KID and enc != antigo                                     # …e regrava com o novo
        assert cripto.decifrar(enc, CR.ROTULO) == "TOKEN-ROTULO-SMTP"
        # arquivo da Evolution cifrado com o rótulo antigo: o agendador regrava
        env.conn.execute("INSERT INTO wa_credencial_arquivo (id, company_id, origem, valor_enc, kid)"
                         " VALUES (gen_random_uuid(), %s, 'servicos.wa_chave', %s, %s)"
                         " ON CONFLICT (company_id, origem) DO UPDATE SET valor_enc = EXCLUDED.valor_enc, kid = EXCLUDED.kid",
                         (env.company_id, cripto.cifrar("EVO-SMTP"), CR.KID_ANTIGO))
        assert CR.migrar_segredos_antigos(env.conn)["recifrados"] >= 1
        enc, kid = env.conn.execute("SELECT valor_enc, kid FROM wa_credencial_arquivo WHERE company_id = %s",
                                    (env.company_id,)).fetchone()
        assert kid == CR.KID and CR.decifrar(enc) == ("EVO-SMTP", False)
    assert cripto.decifrar(cripto.cifrar("senha-smtp")) == "senha-smtp"            # o e-mail segue igual


def test_rd_ponto_de_extensao_sem_trocar_funcoes():
    assert S.set_values.__qualname__ == "set_values" and S.set_values.__module__ == S.__name__
    assert S.get_values_info.__qualname__ == "get_values_info" and S.get_values_info.__module__ == S.__name__
    assert S.guarda_segredo("servicos.wa_token").gravar is CR.gravar_token
    assert S.guarda_segredo("servicos.wa_chave").gravar is CR.gravar_evolution
    assert S.guarda_segredo("servicos.smtp_senha") is None                         # outros segredos: nada muda


def test_rv_versao_do_modulo():
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    assert load_manifests(settings.addons_path)["mooduo_whatsapp"].version == "0.2.0"
