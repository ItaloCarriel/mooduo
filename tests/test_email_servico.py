"""SM-45: serviço de e-mail (fila, novas tentativas, anexos, modelos, servidor por empresa, LGPD). Só SMTP falso."""

from __future__ import annotations

import datetime as dt
import smtplib
from email import message_from_bytes as _mfb
from email import policy as _pol

import pytest

from mooduo import clock
from mooduo.addons.mooduo_email import cripto
from mooduo.addons.mooduo_email import servico as EM
from mooduo.addons.mooduo_email import transporte as T
from mooduo.orm import Filter
from tests.test_salao_comissao import salao  # noqa: F401
from tests.test_salao_lembrete import _horario


def message_from_bytes(b):
    return _mfb(b, policy=_pol.default)


class SMTPFalso:
    """Imita o smtplib.SMTP: guarda o que seria enviado. ``falhas`` = quantas vezes falha antes de aceitar."""

    enviados: list = []
    conexoes: list = []
    falhas = 0
    erro = smtplib.SMTPServerDisconnected("caiu")

    def __init__(self, host, porta, timeout=None, context=None):
        SMTPFalso.conexoes.append((host, porta))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        pass

    def login(self, usuario, senha):
        self.usuario = usuario

    def noop(self):
        return (250, b"ok")

    def send_message(self, msg, from_addr=None, to_addrs=None):
        if SMTPFalso.falhas > 0:
            SMTPFalso.falhas -= 1
            raise SMTPFalso.erro
        if to_addrs is None:
            from email.utils import getaddresses

            to_addrs = [e for _n, e in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", []))]
        SMTPFalso.enviados.append({"msg": msg, "de": from_addr, "para": list(to_addrs)})
        return {}


@pytest.fixture(autouse=True)
def smtp_padrao(monkeypatch):
    """Servidor padrão da instalação = um SMTP de captura; envio real desligado."""
    monkeypatch.setenv("MOODUO_SMTP_HOST", "captura.local")
    monkeypatch.setenv("MOODUO_SMTP_PORTA", "1025")
    monkeypatch.setenv("MOODUO_SMTP_SEGURANCA", "nenhuma")
    monkeypatch.setenv("MOODUO_SMTP_REMETENTE", "Mooduo <nao-responda@mooduo.local>")
    monkeypatch.delenv("MOODUO_SMTP_USUARIO", raising=False)
    monkeypatch.delenv("MOODUO_EMAIL_ENVIO_REAL", raising=False)
    SMTPFalso.enviados, SMTPFalso.conexoes, SMTPFalso.falhas = [], [], 0
    SMTPFalso.erro = smtplib.SMTPServerDisconnected("caiu")
    yield


def _vencer(env, msg):
    env["email.mensagem"].browse([msg.id]).write({"proxima_tentativa": clock.now() - dt.timedelta(seconds=1)})


def test_modelo_com_anexo_entra_na_fila_e_sai_pelo_smtp(make_env):
    with make_env("A") as env:
        msg = EM.enviar_email(env, "Maria <maria@exemplo.com>", "agenda_lembrete",
                              {"cliente": "Maria", "servico": "Corte", "dia": "terça", "hora": "14:30",
                               "profissional": "Ana", "link": "https://erp.exemplo/x"},
                              anexos=[("comprovante.pdf", b"%PDF-1.4 teste", "application/pdf")],
                              cc="gerente@exemplo.com", bcc=["arquivo@exemplo.com"], origem=("svc.agendamento", None))
        assert msg.estado == "fila" and msg.para == "maria@exemplo.com" and "Lembrete" in msg.assunto
        assert env["email.anexo"].search_count(Filter.eq("mensagem_id", msg.id)) == 1
        res = EM.processar_fila(env, smtp_cls=SMTPFalso)
        assert res == {"enviados": 1, "falhas": 0, "adiados": 0}
        msg = env["email.mensagem"].browse([msg.id])
        assert msg.estado == "enviado" and msg.tentativas == 1 and msg.message_id and "modo de teste" in msg.servidor_usado
        e = SMTPFalso.enviados[0]
        assert SMTPFalso.conexoes == [("captura.local", 1025)]
        assert e["para"] == ["maria@exemplo.com", "gerente@exemplo.com", "arquivo@exemplo.com"]
        m = message_from_bytes(e["msg"].as_bytes())
        assert "arquivo@exemplo.com" not in (m.get("Cc") or "") and m.get("Bcc") is None      # CCO só no envelope
        tipos = [p.get_content_type() for p in m.walk()]
        assert "text/plain" in tipos and "text/html" in tipos and "application/pdf" in tipos
        html = next(p for p in m.walk() if p.get_content_type() == "text/html").get_content()
        assert "Maria" in html and "14:30" in html and "https://erp.exemplo/x" in html
        eventos = [r.evento for r in env["email.log"].search(Filter.eq("mensagem_id", msg.id), order="momento")]
        assert eventos[0] == "Na fila" and eventos[-1] == "Enviado"


def test_falha_temporaria_tenta_de_novo_com_espera_crescente(make_env):
    with make_env("A") as env:
        msg = EM.enviar_email(env, "joao@exemplo.com", assunto="Oi", texto="Olá")
        SMTPFalso.falhas = 99
        esperas = []
        for _ in range(EM.MAX_TENTATIVAS):
            antes = clock.now()
            EM.processar_fila(env, smtp_cls=SMTPFalso)
            m = env["email.mensagem"].browse([msg.id])
            if m.estado == "fila":
                esperas.append(round((m.proxima_tentativa - antes).total_seconds() / 60))
                assert "conexão" in m.ultimo_erro.lower() or "falha" in m.ultimo_erro.lower()
                assert EM.processar_fila(env, smtp_cls=SMTPFalso)["enviados"] == 0     # ainda não venceu
                _vencer(env, msg)
        m = env["email.mensagem"].browse([msg.id])
        assert esperas == [1, 5, 15, 60, 240]
        assert m.estado == "erro" and m.tentativas == EM.MAX_TENTATIVAS and not m.proxima_tentativa
        # reenvio manual: volta para a fila e sai
        SMTPFalso.falhas = 0
        EM.reenviar(env, m)
        assert EM.processar_fila(env, smtp_cls=SMTPFalso)["enviados"] == 1
        assert env["email.mensagem"].browse([msg.id]).estado == "enviado"


def test_destinatario_recusado_nao_insiste(make_env):
    with make_env("A") as env:
        msg = EM.enviar_email(env, "naoexiste@exemplo.com", assunto="Oi", texto="Olá")
        SMTPFalso.falhas = 1
        SMTPFalso.erro = smtplib.SMTPRecipientsRefused({"naoexiste@exemplo.com": (550, b"no such user")})
        EM.processar_fila(env, smtp_cls=SMTPFalso)
        m = env["email.mensagem"].browse([msg.id])
        assert m.estado == "erro" and m.tentativas == 1 and "recusou o destinatário" in m.ultimo_erro


def test_enviado_reenviado_vira_copia_com_anexos(make_env):
    with make_env("A") as env:
        msg = EM.enviar_email(env, "a@exemplo.com", assunto="Recibo", html="<p>ok</p>",
                              anexos=[{"nome": "recibo.pdf", "conteudo": b"%PDF"}], imediato=True, smtp_cls=SMTPFalso)
        assert msg.estado == "enviado"
        novo = EM.reenviar(env, msg)
        assert novo.id != msg.id and novo.estado == "fila"
        assert env["email.anexo"].search_count(Filter.eq("mensagem_id", novo.id)) == 1


def test_validacoes_da_api(make_env):
    with make_env("A") as env:
        with pytest.raises(EM.EmailErro, match="inválido"):
            EM.enviar_email(env, "sem-arroba", assunto="x", texto="y")
        with pytest.raises(EM.EmailErro, match="destinatário"):
            EM.enviar_email(env, "", assunto="x", texto="y")
        with pytest.raises(EM.EmailErro, match="modelo"):
            EM.enviar_email(env, "a@b.com.br")
        with pytest.raises(EM.EmailErro, match="não existe"):
            EM.enviar_email(env, "a@b.com.br", "modelo_que_nao_existe", {})
        with pytest.raises(EM.EmailErro, match="20 MB"):
            EM.enviar_email(env, "a@b.com.br", assunto="x", texto="y", anexos=[("g.bin", b"0" * (21 * 1024 * 1024))])


def test_contexto_e_escapado_no_html(make_env):
    with make_env("A") as env:
        msg = EM.enviar_email(env, "a@b.com.br", "aviso", {"cliente": "<script>x</script>", "mensagem": "<b>oi</b>"})
        assert "<script>" not in msg.corpo_html and "&lt;script&gt;" in msg.corpo_html


def test_servidor_da_empresa_senha_cifrada_e_trava_do_envio_real(make_env, monkeypatch):
    with make_env("A") as env:
        srv = env["email.servidor"].create({"nome": "Gmail da loja", "provedor": "gmail", "host": "",
                                            "usuario": "loja@gmail.com", "senha": "segredo-123",
                                            "remetente_email": "loja@gmail.com", "remetente_nome": "Loja A"})
        srv = env["email.servidor"].browse([srv.id])
        assert srv.host == "smtp.gmail.com" and srv.porta == 587 and srv.tem_senha
        bruto = env.conn.execute("SELECT senha_enc FROM email_servidor WHERE id = %s", (srv.id,)).fetchone()[0]
        assert "segredo-123" not in bruto and cripto.decifrar(bruto) == "segredo-123"
        # em branco ao salvar: mantém a senha
        srv.write({"senha": "", "remetente_nome": "Loja A Centro"})
        assert cripto.decifrar(env["email.servidor"].browse([srv.id])._records[0]["senha_enc"]) == "segredo-123"
        # envio real desligado: o servidor da empresa NÃO é usado (vai para a captura)
        cfg = EM.config_envio(env)
        assert cfg["host"] == "captura.local" and cfg.get("teste")
        monkeypatch.setenv("MOODUO_EMAIL_ENVIO_REAL", "1")
        cfg = EM.config_envio(env)
        assert cfg["host"] == "smtp.gmail.com" and cfg["senha"] == "segredo-123" and not cfg.get("teste")
        assert "Conectou" in EM.testar_servidor(env, srv, smtp_cls=SMTPFalso)
        assert env["email.servidor"].browse([srv.id]).ultimo_teste.startswith("OK")
        assert SMTPFalso.enviados == []                                   # testar conexão não envia nada


def test_erro_do_smtp_nao_mostra_a_senha(make_env, monkeypatch):
    monkeypatch.setenv("MOODUO_SMTP_SENHA", "senha-super-secreta")
    monkeypatch.setenv("MOODUO_SMTP_USUARIO", "u@mooduo.local")
    with make_env("A") as env:
        SMTPFalso.falhas = 1
        SMTPFalso.erro = smtplib.SMTPAuthenticationError(535, b"senha-super-secreta errada")
        msg = EM.enviar_email(env, "a@b.com.br", assunto="x", texto="y", imediato=True, smtp_cls=SMTPFalso)
        assert msg.estado == "fila" and "senha-super-secreta" not in (msg.ultimo_erro or "")
        logs = " ".join((r.detalhe or "") for r in env["email.log"].search(Filter.eq("mensagem_id", msg.id)))
        assert "senha-super-secreta" not in logs


def test_marketing_tem_descadastro_lgpd(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        with pytest.raises(EM.EmailErro, match="LGPD"):
            EM.enviar_email(env, "x@exemplo.com", "marketing", {"mensagem": "Promoção"})
        set_values(env, {"email.url_publica": "https://erp.exemplo"})
        msgs = EM.enviar_email(env, ["x@exemplo.com", "y@exemplo.com"], "marketing", {"mensagem": "Promoção"})
        assert len(msgs) == 2 and all(m.marketing for m in msgs)
        assert "https://erp.exemplo/email/sair/" in msgs[0].corpo_html
        EM.processar_fila(env, smtp_cls=SMTPFalso)
        m = message_from_bytes(SMTPFalso.enviados[0]["msg"].as_bytes())
        assert m["List-Unsubscribe"].startswith("<https://erp.exemplo/email/sair/")
        token = m["List-Unsubscribe"].strip("<>").rsplit("/", 1)[-1]
        cid, email = EM.ler_token(token)
        assert str(env.company_id) == cid and email == "x@exemplo.com"
        EM.descadastrar(env, email)
        assert EM.descadastrado(env, "X@Exemplo.com")
        bloqueado = EM.enviar_email(env, "x@exemplo.com", "marketing", {"mensagem": "Outra"})
        assert bloqueado.estado == "cancelado" and "LGPD" in bloqueado.ultimo_erro
        # aviso de atendimento (não marketing) continua chegando
        assert EM.enviar_email(env, "x@exemplo.com", "aviso", {"mensagem": "Seu pedido saiu"}).estado == "fila"
        assert EM.ler_token("falso") is None


def test_modelos_editaveis_por_empresa(make_env):
    with make_env("A") as env:
        assert EM.garantir_modelos(env) >= 10
        assert EM.garantir_modelos(env) == 0
        mod = env["email.modelo"].search(Filter.eq("codigo", "recibo"), limit=1)
        mod.write({"assunto": "Seu recibo {{ documento }} chegou"})
        msg = EM.enviar_email(env, "a@b.com.br", "recibo", {"documento": "REC-7", "valor": "R$ 10,00"})
        assert msg.assunto == "Seu recibo REC-7 chegou"
    with make_env("B") as env:                                            # a outra empresa segue com o padrão
        msg = EM.enviar_email(env, "a@b.com.br", "recibo", {"documento": "REC-7"})
        assert "recibo REC-7" in msg.assunto and "chegou" not in msg.assunto


def test_limite_por_minuto_adia_o_resto(make_env, monkeypatch):
    monkeypatch.setenv("MOODUO_SMTP_LIMITE_POR_MINUTO", "2")
    with make_env("A") as env:
        for i in range(3):
            EM.enviar_email(env, f"c{i}@exemplo.com", assunto="x", texto="y")
        res = EM.processar_fila(env, smtp_cls=SMTPFalso)
        assert res["enviados"] == 2 and res["adiados"] == 1


def test_sem_servidor_nenhum_fica_na_fila_com_erro(make_env, monkeypatch):
    monkeypatch.delenv("MOODUO_SMTP_HOST")
    with make_env("A") as env:
        msg = EM.enviar_email(env, "a@b.com.br", assunto="x", texto="y", imediato=True)
        assert msg.estado == "fila" and "Nenhum servidor" in msg.ultimo_erro


def test_transporte_monta_html_texto_e_responder_para():
    cfg = {"host": "h", "porta": 25, "seguranca": "nenhuma", "remetente_email": "a@loja.com.br", "remetente_nome": "Loja"}
    m = T.montar(cfg, para=["c@d.com"], assunto="Oi\nlinha", html="<p>Olá <a href=\"https://x\">aqui</a></p>",
                 responder_para="vendas@loja.com.br")
    assert m["Subject"] == "Oi linha" and m["Reply-To"] == "vendas@loja.com.br" and "Loja" in m["From"]
    assert "aqui (https://x)" in m.get_body(("plain",)).get_content()
    assert T.lista_emails("a@b.com; Fulano <c@d.com>, a@b.com") == ["a@b.com", "c@d.com"]


def test_telas_do_email(make_env, monkeypatch):
    from contextlib import contextmanager

    from fastapi.testclient import TestClient

    import mooduo.web.app as W
    from mooduo.seed import ADMIN_PASSWORD

    with make_env("A") as env:
        @contextmanager
        def mesmo(_ctx, *a, **k):
            yield env

        monkeypatch.setattr(W, "env_of", mesmo)
        monkeypatch.setattr(T.smtplib, "SMTP", SMTPFalso)
        with TestClient(W.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            r = c.get("/configuracoes/email")
            assert r.status_code == 200 and "Modo de teste" in r.text and "Enviar e-mail de teste" in r.text
            r = c.post("/configuracoes/email/teste", data={"para": "italo@exemplo.com"}, follow_redirects=False)
            assert r.status_code == 303 and "/configuracoes/email/mensagens/" in r.headers["location"]
            assert SMTPFalso.enviados and SMTPFalso.enviados[-1]["para"] == ["italo@exemplo.com"]
            for url in ("/configuracoes/email/mensagens", "/configuracoes/email/servidores",
                        "/configuracoes/email/modelos", "/configuracoes/email/descadastros",
                        r.headers["location"], "/configuracoes/email/servidores/novo"):
                assert c.get(url).status_code == 200, url


def test_mensagem_de_servicos_por_email_entra_na_fila_unica(salao):  # noqa: F811
    """Salão/OS: canal e-mail sem SMTP próprio em Serviços usa a fila do módulo E-mail (com log e novas tentativas)."""
    from mooduo.addons.mooduo_service import envio as EV
    from mooduo.addons.mooduo_service import lembrete as LB
    from mooduo.addons.mooduo_settings.models import set_values

    env = salao
    ag = _horario(env, telefone=None, email="cliente@exemplo.com")
    n = LB.preparar_mensagem(env, ag, "lembrete")
    assert n.canal == "email" and EV.canais_ligados(env) == set()
    set_values(env, {"servicos.envio_email": True, "servicos.url_publica": "https://erp.exemplo"})
    assert "email" in EV.canais_ligados(env)
    EV.enviar_pendentes(env)
    assert env["svc.notificacao"].browse([n.id]).estado == "enviada"
    msg = env["email.mensagem"].search(Filter.eq("origem_id", n.id), limit=1)
    assert msg and msg.para == "cliente@exemplo.com" and msg.estado == "fila" and "https://erp.exemplo" in msg.corpo_texto
    EM.processar_fila(env, smtp_cls=SMTPFalso)
    assert env["email.mensagem"].browse([msg.id]).estado == "enviado"


def test_recusa_temporaria_de_destinatario_tenta_de_novo():
    """450 (ex.: domínio não encontrado agora) não é definitivo; 550 é."""
    import smtplib
    from mooduo.addons.mooduo_email import transporte as T
    t = T._traduzir(smtplib.SMTPRecipientsRefused({"a@b.com": (450, b"4.1.2 Domain not found")}))
    assert t.definitivo is False and "tentar de novo" in str(t)
    d = T._traduzir(smtplib.SMTPRecipientsRefused({"a@b.com": (550, b"5.1.1 User unknown")}))
    assert d.definitivo is True
