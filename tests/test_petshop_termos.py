"""Pet shop: termos e documentos dentro do pet e do atendimento, envio por WhatsApp e e-mail, link curto /t/<código>."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from mooduo.addons.mooduo_petshop import documentos as DC
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD

from tests.test_petshop import CPF_TESTE, _cpf_novo, _pet, _termo  # noqa: F401


@pytest.fixture(scope="module", autouse=True)
def _app_iniciado(database):
    """Liga o app uma vez antes dos testes: o arranque grava dados (contas) e esperaria a transação aberta de um teste."""
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app):
        pass


def _tutor(env, telefone="(92) 99123-4567", email="maria@exemplo.com.br", nome="Maria da Silva Teste"):
    return env["core.parceiro"].create({"nome": nome, "cpf_cnpj": _cpf_novo(), "tipo_pessoa": "fisica", "eh_cliente": True,
                                        "telefone": telefone, "email": email})


def _atendimento(env, tipo="banho", **tutor):
    """Pet com tutor e a OS de banho e tosa (ou consulta) dele."""
    from mooduo.addons.mooduo_petshop import atendimentos as AT

    pet = _pet(env, "Thor")
    pet.write({"cliente_id": _tutor(env, **tutor).id})
    ordem = AT.registrar(env, env["svc.ativo"].browse([pet.id]), tipo)
    return env["svc.ativo"].browse([pet.id]), env["svc.ordem"].browse([ordem.id])


def _web_com_ambiente(monkeypatch, env):
    """As telas usam o ambiente do teste (a transação dele é desfeita no fim)."""
    import mooduo.web.app as W
    import mooduo.web.petshop_web as PW

    @contextmanager
    def mesmo(_ctx, *a, **k):
        yield env

    @contextmanager
    def mesmo_cid(_cid):
        yield env

    monkeypatch.setattr(W, "env_of", mesmo)
    monkeypatch.setattr(PW, "_publica_empresa", mesmo_cid)
    monkeypatch.setattr(PW, "_resolver_curto", lambda codigo: DC.achar_por_codigo_curto(env.conn, codigo))


# ------------------------------------------------------------------ dados
def test_documento_emitido_no_atendimento_guarda_a_os_o_pet_e_o_tutor(make_env):
    with make_env("A") as env:
        pet, ordem = _atendimento(env)
        doc = DC.emitir(env, _termo(env, "Autorizo {pet} no atendimento {atendimento}, tutor {cliente}."), None, None, ordem)
        d = env["petshop.documento"].browse([doc.id])
        assert d.ordem_id == ordem.id and d.ativo_id == pet.id and d.parceiro_id == pet.cliente_id
        assert "Thor" in d.texto and ordem.nome in d.texto and "{atendimento}" not in d.texto
        # a ficha do pet e a OS listam o documento
        assert list(env["svc.ordem"].browse([ordem.id]).documento_ids) == [doc.id]
        assert list(env["svc.ativo"].browse([pet.id]).documento_ids) == [doc.id]


def test_documento_antigo_sem_atendimento_continua_valendo(make_env):
    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), _pet(env, "Rex"))
        d = env["petshop.documento"].browse([doc.id])
        assert d.ordem_id is None and d.estado == "pendente" and DC.conferir(d)
        assert len(d.codigo) >= 20                                          # o código longo antigo segue existindo


def test_migracao_cria_coluna_e_tabela_do_link_curto_sem_rls(conn):
    assert conn.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'petshop_documento' "
                        "AND column_name = 'ordem_id'").fetchone()
    rls = conn.execute("SELECT relrowsecurity FROM pg_class WHERE relname = 'petshop_link_curto'").fetchone()
    assert rls is not None and rls[0] is False                              # sem RLS de propósito (achar a empresa pelo código)


# ------------------------------------------------------------------ link curto
def test_link_curto_e_curto_estavel_e_nao_enumeravel(make_env):
    with make_env("A") as env:
        a = DC.emitir(env, _termo(env), _tutor(env), None)
        b = DC.emitir(env, _termo(env), _tutor(env), None)
        ca, cb = DC.codigo_curto(env, a), DC.codigo_curto(env, b)
        assert ca != cb and DC.codigo_curto(env, a) == ca                   # estável por documento
        assert len(ca) == DC.TAMANHO_CURTO == 10 and set(ca) <= set(DC.ALFABETO_CURTO)
        assert DC.achar_por_codigo_curto(env.conn, ca) == (env.company_id, a.id)
        assert DC.achar_por_codigo_curto(env.conn, ca.upper()) == (env.company_id, a.id)   # maiúsculas ao digitar
        for ruim in ("", "abc", "x" * 40, "0o1l1i0o1l", "' or 1=1 --", ca[:-1] + ("a" if ca[-1] != "a" else "b")):
            assert DC.achar_por_codigo_curto(env.conn, ruim) is None


def test_link_usa_o_endereco_publico_configurado_ou_o_da_tela(make_env, monkeypatch):
    from mooduo.addons.mooduo_service import envio as EV

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), None)
        monkeypatch.setattr(EV, "_cfg", lambda e, chave, padrao=None: padrao)
        sem = DC.link_do_tutor(env, doc, "http://192.168.0.5:8180/")
        assert sem["publico"] is False and sem["url"].startswith("http://192.168.0.5:8180/t/")
        monkeypatch.setattr(EV, "_cfg", lambda e, chave, padrao=None: "finofaro.exemplo.com.br/" if chave == "url_publica" else padrao)
        com = DC.link_do_tutor(env, doc, "http://192.168.0.5:8180/")
        assert com["publico"] is True and com["url"] == "https://finofaro.exemplo.com.br" + com["caminho"]
        assert com["caminho"].startswith("/t/") and "/petshop/assinar/" not in com["url"]


# ------------------------------------------------------------------ WhatsApp e e-mail
@pytest.mark.parametrize("bruto, esperado, aviso", [
    ("(92) 99123-4567", "5592991234567", ""),
    ("92991234567", "5592991234567", ""),
    ("+55 92 99123-4567", "5592991234567", ""),
    ("0 92 99123 4567", "5592991234567", ""),
    ("(92) 3234-5678", "559232345678", "fixo"),
    ("", "", "não tem telefone"),
    ("1234", "", "incompleto"),
])
def test_telefone_para_o_whatsapp(bruto, esperado, aviso):
    class P:
        telefone = bruto

    tel, av = DC.telefone_whatsapp(P())
    assert tel == esperado and aviso in av
    assert DC.telefone_whatsapp(None)[0] == ""


def test_mensagem_pronta_em_portugues_com_tutor_pet_termo_e_link(make_env):
    with make_env("A") as env:
        pet, ordem = _atendimento(env)
        doc = DC.emitir(env, _termo(env), None, None, ordem)
        msg = DC.mensagem_tutor(env, doc, "https://x.exemplo/t/abc234defg")
        assert "Olá, Maria!" in msg["whatsapp"] and "Thor" in msg["whatsapp"] and "Termo do banho" in msg["whatsapp"]
        assert "https://x.exemplo/t/abc234defg" in msg["whatsapp"] and "https://x.exemplo/t/abc234defg" in msg["corpo"]
        assert msg["assunto"] == "Termo do banho - Thor: para assinar" and msg["email"] == "maria@exemplo.com.br"
        wa = DC.url_whatsapp("5592991234567", msg["whatsapp"])
        assert wa.startswith("https://wa.me/5592991234567?text=") and "%0A" in wa and " " not in wa
        mt = DC.url_mailto(msg["email"], msg["assunto"], msg["corpo"])
        assert mt.startswith("mailto:maria%40exemplo.com.br?subject=") and "&body=" in mt
        assert DC.url_mailto("", "a", "b") == "" and DC.url_whatsapp("", "x") == ""


def test_email_direto_so_com_smtp_ligado_e_endereco_publico(make_env, monkeypatch):
    from mooduo.addons.mooduo_service import envio as EV

    enviados = []

    class FakeSMTP:
        def __init__(self, host, porta, timeout=0, **_):
            self.host = host

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **_):
            pass

        def login(self, *_):
            pass

        def send_message(self, msg):
            enviados.append(msg)

    cfg = {}
    monkeypatch.setattr(EV, "_cfg", lambda e, chave, padrao=None: cfg.get(chave, padrao))
    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), _pet(env, "Mel"))
        with pytest.raises(ValueError, match="não está configurado"):
            DC.enviar_por_email(env, doc, "http://loja", smtp_cls=FakeSMTP)
        assert not DC.email_direto_ligado(env)
        cfg.update({"envio_email": True, "smtp_host": "smtp.exemplo.com", "smtp_remetente": "loja@exemplo.com.br"})
        assert DC.email_direto_ligado(env)
        with pytest.raises(ValueError, match="endereço público"):
            DC.enviar_por_email(env, doc, "http://loja", smtp_cls=FakeSMTP)
        cfg["url_publica"] = "https://finofaro.exemplo.com.br"
        assert DC.enviar_por_email(env, doc, "http://loja", smtp_cls=FakeSMTP) == "maria@exemplo.com.br"
        assert len(enviados) == 1 and enviados[0]["To"] == "maria@exemplo.com.br"
        corpo = enviados[0].get_content()
        assert "https://finofaro.exemplo.com.br/t/" in corpo and "Mel" in corpo
        # tutor sem e-mail e documento já assinado
        sem_email = DC.emitir(env, _termo(env), _tutor(env, email=""), None)
        with pytest.raises(ValueError, match="e-mail cadastrado"):
            DC.enviar_por_email(env, sem_email, "http://loja", smtp_cls=FakeSMTP)
        DC.assinar_simples(env, doc, nome="Maria da Silva Teste", cpf=CPF_TESTE, aceito=True)
        with pytest.raises(ValueError, match="aguardando assinatura"):
            DC.enviar_por_email(env, env["petshop.documento"].browse([doc.id]), "http://loja", smtp_cls=FakeSMTP)


# ------------------------------------------------------------------ telas
def test_link_curto_abre_e_assina_e_o_link_antigo_continua(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), None)
        longo = env["petshop.documento"].browse([doc.id]).codigo
        curto = DC.codigo_curto(env, doc)
        cid = env.company_id
        _web_com_ambiente(monkeypatch, env)
        with TestClient(app) as c:                                          # sem login: é a página do tutor
            h = c.get(f"/t/{curto}")
            assert h.status_code == 200 and "concordo" in h.text and f'action="/t/{curto}"' in h.text
            assert longo not in h.text                                      # o código longo não vaza na página curta
            assert c.get(f"/t/{curto.upper()}").status_code == 200
            assert c.get("/t/codigoerrado").status_code == 404
            assert c.get("/t/x").status_code == 404
            assert c.get(f"/petshop/assinar/{cid}/{longo}").status_code == 200         # link antigo segue valendo
            ruim = c.post(f"/t/{curto}", data={"nome": "Ma", "cpf": "1", "aceito": "on"})
            assert ruim.status_code == 200 and "nome completo" in ruim.text
            ok = c.post(f"/t/{curto}", data={"nome": "Maria da Silva Teste", "cpf": CPF_TESTE, "aceito": "on"})
            assert ok.status_code == 200 and "Documento assinado" in ok.text
        assert env["petshop.documento"].browse([doc.id]).estado == "assinado"


def test_emitir_pelo_atendimento_e_ficha_com_botoes(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with make_env("A") as env:
        pet, ordem = _atendimento(env)
        termo = _termo(env)
        _web_com_ambiente(monkeypatch, env)
        with TestClient(app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            tela = c.get(f"/petshop/termos/emitir?ordem={ordem.id}")
            assert tela.status_code == 200 and "Maria da Silva Teste" in tela.text and "Thor" in tela.text
            assert str(termo.id) in tela.text and f'name="ordem_id" value="{ordem.id}"' in tela.text
            r = c.post("/petshop/documentos/emitir", data={"termo_id": str(termo.id), "ordem_id": str(ordem.id)},
                       follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"].startswith("/petshop/documentos/")
            doc = env["petshop.documento"].search(Filter.eq("ordem_id", ordem.id), limit=1)
            assert doc and doc.ativo_id == pet.id and doc.parceiro_id == pet.cliente_id
            ficha = c.get(r.headers["location"])
            assert ficha.status_code == 200
            t = ficha.text
            assert "Enviar por WhatsApp" in t and "https://wa.me/5592991234567?text=" in t
            assert "Enviar por e-mail" in t and "mailto:maria%40exemplo.com.br" in t
            assert "Copiar link" in t and "data-copiar=" in t and "/t/" in t
            assert "/petshop/assinar/" not in t                              # a tela mostra botões, não o link longo
            assert f"/servicos/{ordem.id}?app=petshop&amp;tab=termos" in t   # volta para o atendimento


def test_ficha_avisa_quando_o_tutor_nao_tem_celular_nem_email(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with make_env("A") as env:
        pet, ordem = _atendimento(env, telefone="", email="")
        doc = DC.emitir(env, _termo(env), None, None, ordem)
        _web_com_ambiente(monkeypatch, env)
        with TestClient(app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            t = c.get(f"/petshop/documentos/{doc.id}").text
            assert "não tem telefone cadastrado" in t and "não tem e-mail cadastrado" in t
            assert "https://wa.me/" not in t and "mailto:" not in t
            assert "Copiar link" in t                                         # o link continua disponível para copiar


def test_email_pela_tela_sem_smtp_avisa_sem_enviar(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), None)
        _web_com_ambiente(monkeypatch, env)
        with TestClient(app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            r = c.post(f"/petshop/documentos/{doc.id}/enviar-email", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/petshop/documentos/{doc.id}"


def test_abas_e_botoes_no_pet_e_no_atendimento(make_env):
    from mooduo import db
    from mooduo.views import resolve
    from mooduo.web import petshop_web as PW  # noqa: F401  (liga os botões)
    from mooduo.web.records import CONFIG

    with db.init_pool().connection() as conn:
        raiz_pet, _p, _e = resolve(conn, "svc.ativo", "form")
        raiz_os, _p, _e = resolve(conn, "svc.ordem", "form")
    pet_pag = {p.get("name"): p for p in raiz_pet.iter("page")}
    os_pag = {p.get("name"): p for p in raiz_os.iter("page")}
    assert "pet_termos" in pet_pag and "termos" in os_pag
    for pag in (pet_pag["pet_termos"], os_pag["termos"]):
        campo = next(f for f in pag.iter("field") if f.get("name") == "documento_ids")
        assert campo.get("row_href") == "/petshop/documentos"
        assert [x.get("name") for x in campo.iter("field") if x is not campo] == ["nome", "estado", "criado_em", "assinado_em"]
    with make_env("A") as env:
        pet, ordem = _atendimento(env)
        rotulos_pet = [b["label"] for b in CONFIG["svc.ativo"]["flow_buttons"](pet)]
        assert "Emitir termo" in rotulos_pet
        botoes_os = CONFIG["svc.ordem"]["flow_buttons"](ordem)
        emitir = [b for b in botoes_os if b["label"] == "Emitir termo"]
        assert emitir and emitir[0]["url"] == f"/petshop/termos/emitir?ordem={ordem.id}" and emitir[0]["method"] == "get"
        assert any(b["label"] == "Receber" for b in botoes_os)               # os botões da OS seguem lá


def test_menu_do_pet_shop_sem_a_tela_avulsa_de_documentos():
    from mooduo.web.app import APPS

    petshop = next(a for a in APPS if a["key"] == "petshop")
    destinos = [m[1] for m in petshop["menus"]]
    assert "/petshop/documentos" not in destinos and "/petshop/termos" in destinos


def test_consulta_geral_de_documentos_continua_e_nao_emite(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), _pet(env, "Bidu"))
        _web_com_ambiente(monkeypatch, env)
        with TestClient(app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            t = c.get("/petshop/documentos").text
            assert f"/petshop/documentos/{doc.id}" in t and "Bidu" in t
            assert "Emitir para assinatura" not in t and "/petshop/assinar/" not in t
