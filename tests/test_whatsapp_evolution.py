"""Evolution independente da Meta, com HTTP capturado e banco isolado."""
import json
import urllib.error

import pytest

from mooduo.addons.mooduo_service import envio as EV
from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_whatsapp import credenciais as CR
from mooduo.addons.mooduo_whatsapp_evolution import envio as EVO
from tests.test_whatsapp_cloud import Resposta, _mensagem


def configurar(env):
    S.set_values(env, {"servicos.usar_evolution": True, "servicos.wa_url": "http://evolution:8080",
                       "servicos.wa_instancia": "empresa A", "servicos.wa_chave": "CHAVE-TESTE"})


def test_instalacao_independente_e_envio(make_env, monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    monkeypatch.delenv("MOODUO_WA_CENTRAL", raising=False)
    with make_env("A") as env:
        env.conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = 'mooduo_whatsapp'")
        env.conn.execute("DROP TABLE wa_credencial")
        configurar(env)
        n = _mensagem(env)
        chamadas = []

        def abrir(req, timeout):
            chamadas.append(req)
            assert timeout == 20
            assert req.full_url == "http://evolution:8080/message/sendText/empresa%20A"
            assert req.get_header("Apikey") == "CHAVE-TESTE"
            assert json.loads(req.data)["number"] == "5569988887777"
            return Resposta({"key": {"id": "EVO-1"}})

        assert EV.whatsapp_automatico_disponivel(env)
        assert EV.enviar_uma(env, n, "", abrir=abrir)
        assert len(chamadas) == 1
        assert n.estado == "enviada"


def test_chave_cifrada_troca_limpeza_e_empresa(make_env):
    with make_env("A", allowed="AB") as env:
        configurar(env)
        assert EVO.chave(env) == "CHAVE-TESTE"
        assert S.get_values_info(env, [CR.CHAVE_EVOLUTION])[CR.CHAVE_EVOLUTION]["value"] == "definido"
        assert env.conn.execute("SELECT count(*) FROM settings_value WHERE key = %s AND value IS NOT NULL",
                                (CR.CHAVE_EVOLUTION,)).fetchone()[0] == 0
        with S.for_company(env, env.conn.execute("SELECT id FROM core_company WHERE id <> %s LIMIT 1",
                                                (env.company_id,)).fetchone()[0]) as other:
            assert EVO.chave(other) is None
        S.set_values(env, {CR.CHAVE_EVOLUTION: "NOVA"})
        assert EVO.chave(env) == "NOVA"
        S.set_values(env, {CR.CHAVE_EVOLUTION: S.MANTER})
        assert EVO.chave(env) == "NOVA"
        S.set_values(env, {CR.CHAVE_EVOLUTION: None})
        assert EVO.chave(env) is None
        assert not EVO.configurado(env)


def test_sem_modulo_ou_configuracao_nao_cai_na_meta(make_env, monkeypatch):
    with make_env("A") as env:
        configurar(env)
        monkeypatch.setattr(EVO, "modulo_instalado", lambda conn: False)
        assert not EV.whatsapp_automatico_disponivel(env)
        n = _mensagem(env)
        assert not EV.enviar_uma(env, n, "")
        assert n.tentativas == 0


def test_trava_mantem_pendente(make_env, monkeypatch):
    monkeypatch.delenv("MOODUO_WHATSAPP_ENVIO_REAL", raising=False)
    with make_env("A") as env:
        configurar(env)
        n = _mensagem(env)
        assert not EV.enviar_uma(env, n, "")
        assert n.estado == "pendente" and n.tentativas == 0


@pytest.mark.parametrize("status, tentativas", [(401, 3), (429, 1), (500, 1)])
def test_erros_nao_expoem_resposta(make_env, monkeypatch, status, tentativas):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    with make_env("A") as env:
        configurar(env)
        n = _mensagem(env)

        def abrir(req, timeout):
            raise urllib.error.HTTPError(req.full_url, status, "segredo", {}, None)

        assert not EV.enviar_uma(env, n, "", abrir=abrir)
        assert n.estado == "pendente" and n.tentativas == tentativas
        assert "segredo" not in n.erro and "CHAVE-TESTE" not in n.erro


def test_sem_id_nao_marca_enviada(make_env, monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    with make_env("A") as env:
        configurar(env)
        n = _mensagem(env)
        assert not EV.enviar_uma(env, n, "", abrir=lambda *a, **kw: Resposta({}))
        assert n.estado == "pendente"


def test_chave_legada_reaproveitada_sem_meta(make_env):
    from tests.test_whatsapp_revisao import _gravar_settings_direto

    with make_env("A") as env:
        env.conn.execute("DROP TABLE wa_credencial")
        _gravar_settings_direto(env, CR.CHAVE_EVOLUTION, "LEGADA")
        assert EVO.chave(env) == "LEGADA"
        assert EVO.chave(env) == "LEGADA"
        assert env.conn.execute("SELECT value FROM settings_value WHERE key = %s AND company_id = %s",
                                (CR.CHAVE_EVOLUTION, env.company_id)).fetchone()[0] is None


def test_desligado_por_padrao(make_env):
    with make_env("A") as env:
        assert not S.get_value(env, "servicos.usar_evolution")
        assert not EVO.configurado(env)
