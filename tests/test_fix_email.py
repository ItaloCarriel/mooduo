"""Correções da auditoria (SM-47) em Configurações › Comunicação: cadastros conferidos ao salvar, reenvio em lote e texto do painel.

Nada aqui envia e-mail de verdade: só grava registros de teste (o envio real segue desligado)."""

from __future__ import annotations

import pathlib

import pytest

from mooduo.addons.mooduo_email import servico as EM

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _servidor(env, **extra):
    base = {"nome": "Servidor de teste", "host": "smtp.invalid", "porta": 587, "remetente_email": "loja@exemplo.test"}
    return env["email.servidor"].create({**base, **extra})


def test_servidor_bom_salva(make_env):
    with make_env("A") as env:
        assert _servidor(env).porta == 587


@pytest.mark.parametrize("extra,msg", [
    ({"porta": 0}, "porta"), ({"porta": 70000}, "porta"), ({"limite_por_minuto": -5}, "limite"),
    ({"limite_por_minuto": 0}, "limite"), ({"host": "smtp invalido com espaco"}, "host"),
    ({"remetente_email": "naoemail"}, "remetente"), ({"responder_para": "xx"}, "Responder"),
])
def test_servidor_recusa_dado_sem_sentido(make_env, extra, msg):
    with make_env("A") as env:
        with pytest.raises(ValueError, match=msg):
            _servidor(env, **extra)


def test_mensagem_recusa_destinatario_sem_formato(make_env):
    with make_env("A") as env:
        M = env["email.mensagem"]
        with pytest.raises(ValueError, match="Para"):
            M.create({"para": "abc", "assunto": "x"})
        with pytest.raises(ValueError, match="Cópia"):
            M.create({"para": "a@exemplo.test", "cc": "b@", "assunto": "x"})
        ok = M.create({"para": "a@exemplo.test, Fulano <b@exemplo.test>", "assunto": "x"})
        assert ok.estado == "rascunho"


def test_descadastro_normaliza_recusa_invalido_e_repetido(make_env):
    with make_env("A") as env:
        D = env["email.descadastro"]
        with pytest.raises(ValueError, match="inválido"):
            D.create({"email": "abc"})
        d = D.create({"email": "  SM47@Exemplo.test "})
        assert d.email == "sm47@exemplo.test"
        with pytest.raises(ValueError, match="já está"):
            D.create({"email": "sm47@EXEMPLO.test"})
        assert EM.descadastrar(env, "sm47@exemplo.test") is None          # o caminho do link continua sem erro


def test_modelo_conferido_ao_salvar(make_env):
    with make_env("A") as env:
        Mo = env["email.modelo"]
        base = {"nome": "Modelo", "assunto": "Oi {{ cliente }}"}
        with pytest.raises(ValueError, match="código"):
            Mo.create({**base, "codigo": "tem espaço!"})
        with pytest.raises(ValueError, match="variáveis"):
            Mo.create({**base, "codigo": "sm47_a", "assunto": "Oi {{ x"})
        with pytest.raises(ValueError, match="variáveis"):
            Mo.create({**base, "codigo": "sm47_b", "corpo_html": "<p>{% if %}</p>"})
        m = Mo.create({**base, "codigo": " SM47_Ok ", "corpo_html": "<p>{{ cliente }}</p>"})
        assert m.codigo == "sm47_ok"


def test_modelos_que_vem_com_o_sistema_passam_na_conferencia(make_env):
    with make_env("A") as env:
        from mooduo.addons.mooduo_email.modelos_padrao import MODELOS
        from mooduo.orm import Filter

        EM.garantir_modelos(env)          # cria as cópias editáveis sem tropeçar nas conferências novas
        codigos = {r.codigo for r in env["email.modelo"].search(Filter.TRUE, limit=1000)}
        assert set(MODELOS) <= codigos


def test_reenvio_em_lote_e_acoes_mais_seguras():
    web = (RAIZ / "mooduo/web/email_web.py").read_text("utf-8")
    assert "e-mail(s)" not in web
    assert "plural(n, 'e-mail voltou', 'e-mails voltaram')" in web and "Marque os e-mails que quer reenviar." in web
    assert 'if msg.estado != "rascunho":' in web and "não é mais um rascunho" in web
    assert "não pode mais ser cancelado" in web
    painel = (RAIZ / "mooduo/web/templates/email_painel.html").read_text("utf-8")
    assert "tudo fica retido no servidor de teste ({{ sit.via }})" in painel
