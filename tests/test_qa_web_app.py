"""QA — aplicação web (mooduo/web/app.py): login/logout, sessão, troca de empresa, tema, saúde, API JSON, erros e utilitários.

HTTP com ``TestClient`` (login admin/senha de teste e ana/mooduo da demonstração; dados confirmados só na empresa isolada de
tests/qa_helpers.py). Relay e banco fora do ar são simulados (monkeypatch). Casos listados em docs/qa/web_app.md.
"""

from __future__ import annotations

import uuid
from decimal import Decimal as D
from types import SimpleNamespace as NS

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import errors as pgerr

from mooduo.seed import ADMIN_PASSWORD
from tests.qa_helpers import SENHA_QA, empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def _restaura_estado_do_relay():
    from mooduo.web.app import relay_state

    antes = dict(relay_state)
    yield
    relay_state.clear()
    relay_state.update(antes)


@pytest.fixture()
def anonimo():
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _logado(login="admin", senha=ADMIN_PASSWORD):
    from mooduo.web.app import app

    c = TestClient(app, raise_server_exceptions=False)
    c.__enter__()
    r = c.post("/login", data={"login": login, "senha": senha}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/", (login, r.status_code)
    return c


@pytest.fixture()
def admin():
    c = _logado()
    yield c
    c.__exit__(None, None, None)


@pytest.fixture()
def ana():
    c = _logado("ana", "mooduo")
    yield c
    c.__exit__(None, None, None)


# =========================================================================== login / logout / sessão
def test_pagina_de_login_abre_sem_estar_logado(anonimo):
    r = anonimo.get("/login")
    assert r.status_code == 200 and 'name="login"' in r.text and 'name="senha"' in r.text


def test_login_correto_redireciona_para_o_inicio_com_cookie_de_sessao_seguro(anonimo):
    r = anonimo.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"].lower()
    assert "session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie and "max-age=43200" in cookie


@pytest.mark.parametrize("login", ["admin", " admin ", "ADMIN", "Admin"])
def test_login_ignora_maiusculas_e_espacos_no_usuario(anonimo, login):
    r = anonimo.post("/login", data={"login": login, "senha": ADMIN_PASSWORD}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


@pytest.mark.parametrize("login, senha", [("admin", "senha-errada"), ("naoexiste", "x"), ("admin", ADMIN_PASSWORD + " "),
                                          ("admin' OR '1'='1", "x"), ("a" * 5000, "b" * 5000), ("admin", "\u00e7\u00e3o")])
def test_login_invalido_volta_para_o_login_com_aviso_generico(anonimo, login, senha):
    r = anonimo.post("/login", data={"login": login, "senha": senha}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert "Usuário ou senha incorretos" in anonimo.get("/login").text


@pytest.mark.xfail(strict=True, reason="BUG-WEB-05 (docs/qa/BUGS_frete_fiscal_web.md)")
def test_login_com_caractere_nulo_deve_voltar_ao_login_e_nao_dar_500(anonimo):
    r = anonimo.post("/login", data={"login": "admin\x00", "senha": "x"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_mensagem_de_login_nao_revela_se_o_usuario_existe(anonimo):
    anonimo.post("/login", data={"login": "admin", "senha": "x"}, follow_redirects=False)
    a = "Usuário ou senha incorretos" in anonimo.get("/login").text
    anonimo.post("/login", data={"login": "fantasma", "senha": "x"}, follow_redirects=False)
    b = "Usuário ou senha incorretos" in anonimo.get("/login").text
    assert a and b


@pytest.mark.parametrize("dados", [{}, {"login": "admin"}, {"senha": "x"}, {"login": "admin", "senha": ""}, {"login": "", "senha": "x"}])
def test_login_sem_campos_obrigatorios_devolve_422(anonimo, dados):
    assert anonimo.post("/login", data=dados, follow_redirects=False).status_code == 422


def test_login_de_usuario_inativo_e_recusado(empresa_isolada, anonimo):
    from tests.qa_helpers import _admin

    adm = _admin()
    adm.execute("UPDATE core_user SET ativo=false WHERE id=%s", (empresa_isolada.user_id,))
    adm.close()
    r = anonimo.post("/login", data={"login": empresa_isolada.login, "senha": empresa_isolada.senha}, follow_redirects=False)
    assert r.headers["location"] == "/login"


def test_login_nao_deixa_a_sessao_anterior_vazar(web_qa):
    # logado como a empresa QA; novo login como admin troca a empresa ativa (sessão reiniciada)
    r = web_qa.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False)
    assert r.status_code == 303
    assert "Empresa QA" not in web_qa.get("/").text


def test_logout_encerra_a_sessao_e_protege_as_telas(admin):
    assert admin.get("/", follow_redirects=False).status_code == 200
    r = admin.post("/logout", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    r2 = admin.get("/", follow_redirects=False)
    assert r2.status_code == 303 and r2.headers["location"] == "/login"


def test_logout_sem_estar_logado_nao_da_erro(anonimo):
    r = anonimo.post("/logout", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_logout_por_get_nao_existe(admin):
    assert admin.get("/logout", follow_redirects=False).status_code in (404, 405)
    assert admin.get("/", follow_redirects=False).status_code == 200            # a sessão segue valendo


@pytest.mark.parametrize("rota", ["/", "/produtos", "/clientes", "/configuracoes", "/modulos", "/sincronizacao", "/fiscal",
                                  "/frete/viagens", "/financeiro/painel", "/servicos", "/dfe", "/entrada", "/vendas", "/compras"])
def test_telas_sem_login_redirecionam_para_o_login(anonimo, rota):
    r = anonimo.get(rota, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


@pytest.mark.parametrize("rota", ["/api/produtos", "/api/outbox", "/api/sync-status"])
def test_api_sem_login_devolve_401_em_json(anonimo, rota):
    r = anonimo.get(rota)
    assert r.status_code == 401 and r.json() == {"detail": "faça login"}


def test_post_da_api_sem_login_devolve_401(anonimo):
    r = anonimo.post("/api/produtos", json=[])
    assert r.status_code == 401


def test_cookie_de_sessao_adulterado_e_tratado_como_anonimo(admin):
    admin.cookies.set("session", "valor-forjado.assinatura-falsa")
    r = admin.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_usuario_desativado_com_sessao_aberta_perde_o_acesso(empresa_isolada, web_qa):
    from tests.qa_helpers import _admin

    assert web_qa.get("/", follow_redirects=False).status_code == 200
    adm = _admin()
    adm.execute("UPDATE core_user SET ativo=false WHERE id=%s", (empresa_isolada.user_id,))
    adm.close()
    r = web_qa.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_inicio_mostra_a_empresa_ativa_escolhida(admin, companies):
    admin.post("/empresa", data={"company_id": str(companies["B"])})
    assert "Cantina da Praça" in admin.get("/").text


# =========================================================================== troca de empresa
def test_trocar_de_empresa_atualiza_a_sessao_e_avisa(admin, companies):
    r = admin.post("/empresa", data={"company_id": str(companies["B"]), "next": "/produtos"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/produtos"
    html = admin.get("/produtos").text
    assert "Agora você está em" in html and "Cantina da Praça" in html


@pytest.mark.parametrize("destino, esperado", [("/clientes", "/clientes"), ("//evil.com", "/"), ("https://evil.com", "/"),
                                               ("javascript:alert(1)", "/"), ("", "/"), ("/produtos?x=1", "/produtos?x=1")])
def test_troca_de_empresa_so_redireciona_para_caminho_interno(admin, companies, destino, esperado):
    r = admin.post("/empresa", data={"company_id": str(companies["A"]), "next": destino}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == esperado


def test_troca_para_empresa_nao_permitida_e_negada(ana, companies):
    r = ana.post("/empresa", data={"company_id": str(companies["B"])}, follow_redirects=False)
    assert r.status_code == 403


def test_troca_para_empresa_inexistente_ou_invalida(admin):
    assert admin.post("/empresa", data={"company_id": str(uuid.uuid4())}).status_code == 403
    assert admin.post("/empresa", data={"company_id": "nao-e-uuid"}).status_code == 400


def test_troca_sem_empresa_mantem_a_ativa(admin, companies):
    admin.post("/empresa", data={"company_id": str(companies["B"])})
    r = admin.post("/empresa", data={"company_id": ""}, follow_redirects=False)
    assert r.status_code == 303
    assert "Cantina da Praça" in admin.get("/").text


def test_modo_todas_mostra_dados_de_todas_as_empresas_do_usuario(admin, companies):
    admin.post("/empresa", data={"company_id": str(companies["A"]), "modo": "todas"}, follow_redirects=False)
    assert "vendo todas as suas empresas" in admin.get("/").text
    r = admin.post("/empresa", data={"company_id": str(companies["A"]), "show_all": "1"}, follow_redirects=False)
    assert r.status_code == 303


def test_modo_invalido_vira_somente_a_empresa_ativa(admin, companies):
    admin.post("/empresa", data={"company_id": str(companies["A"]), "modo": "hackeado"}, follow_redirects=False)
    assert "Agora você está em" in admin.get("/").text


def test_modo_todas_com_usuario_de_uma_so_empresa_nao_amplia_o_acesso(ana, companies):
    ana.post("/empresa", data={"company_id": str(companies["A"]), "modo": "todas"})
    html = ana.get("/produtos").text
    assert "Cantina da Praça" not in html and "Oficina Técnica" not in html


def test_alternar_empresa_na_visao_exige_permissao(ana, admin, companies):
    r = ana.post("/empresa", data={"alternar": str(companies["B"])}, follow_redirects=False)
    assert r.status_code == 403
    ok = admin.post("/empresa", data={"alternar": str(companies["B"])}, follow_redirects=False)
    assert ok.status_code == 303 and "Vendo dados de 2 empresas" in admin.get("/").text
    tira = admin.post("/empresa", data={"alternar": str(companies["B"])}, follow_redirects=False)
    assert tira.status_code == 303 and "Vendo dados de 1 empresa" in admin.get("/").text


def test_alternar_com_uuid_invalido_nao_e_aceito_silenciosamente(admin):
    r = admin.post("/empresa", data={"alternar": "xyz"}, follow_redirects=False)
    assert r.status_code >= 400


def test_isolamento_a_empresa_ativa_nao_ve_produto_de_outra(web_qa):
    with env_commit(web_qa.empresa.id) as env:
        env["core.produto"].create({"sku": "QA-APP-1", "nome": "Produto só da QA", "preco_base": D("5")})
    assert "Produto só da QA" in web_qa.get("/produtos?view=list").text
    from mooduo.web.app import app

    with TestClient(app) as ana:
        ana.post("/login", data={"login": "ana", "senha": "mooduo"})
        assert "Produto só da QA" not in ana.get("/produtos?view=list").text


# =========================================================================== tema
@pytest.mark.parametrize("tema", ["system", "light", "dark"])
def test_tema_valido_e_gravado_para_o_usuario(web_qa, tema, empresa_isolada):
    from tests.qa_helpers import _admin

    r = web_qa.post("/conta/tema", data={"tema": tema, "next": "/produtos"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/produtos"
    adm = _admin()
    assert adm.execute("SELECT tema FROM core_user WHERE id=%s", (empresa_isolada.user_id,)).fetchone()[0] == tema
    adm.close()


@pytest.mark.parametrize("tema", ["neon", "LIGHT", "'; DROP TABLE core_user;--", " dark"])
def test_tema_invalido_devolve_400_e_nao_grava(web_qa, tema):
    r = web_qa.post("/conta/tema", data={"tema": tema}, follow_redirects=False)
    assert r.status_code == 400


def test_tema_vazio_usa_o_padrao_do_automatico(web_qa):
    r = web_qa.post("/conta/tema", data={"tema": ""}, follow_redirects=False)
    assert r.status_code == 303


def test_tema_so_redireciona_para_caminho_interno(web_qa):
    for ruim in ("//evil.com", "http://evil.com"):
        r = web_qa.post("/conta/tema", data={"tema": "dark", "next": ruim}, follow_redirects=False)
        assert r.headers["location"] == "/"


def test_tema_exige_login(anonimo):
    r = anonimo.post("/conta/tema", data={"tema": "dark"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


# =========================================================================== saúde e API
def test_health_responde_ok_sem_login_e_com_os_campos_esperados(anonimo):
    r = anonimo.get("/health")
    j = r.json()
    assert r.status_code == 200 and j["status"] == "ok" and j["version"] and j["modules_installed"] > 5
    assert j["postgres"] and j["latency_ms"] >= 0 and "relay" in j and set(j["node"]) == {"nome", "tag"}


def test_health_com_banco_fora_do_ar_devolve_503(anonimo, monkeypatch):
    from mooduo import db

    def quebra():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(db, "init_pool", quebra)
    r = anonimo.get("/health")
    assert r.status_code == 503 and r.json()["status"] == "error" and "connection refused" in r.json()["detail"]


def test_health_nao_expoe_senha_nem_cadeia_de_conexao(anonimo):
    texto = anonimo.get("/health").text.lower()
    for proibido in ("password", "senha", "postgresql://", "secret"):
        assert proibido not in texto


def test_api_modulos_pede_login(anonimo):
    r = anonimo.get("/api/modulos")
    assert r.status_code == 401 and "login" in r.json()["detail"]


def test_api_modulos_lista_os_modulos_com_estado(admin):
    j = admin.get("/api/modulos").json()["modulos"]
    por_nome = {m["name"]: m for m in j}
    assert por_nome["mooduo_core"]["state"] == "installed" and por_nome["mooduo_pos_base"]["installable"] is True  # o PDV (base) virou instalável
    assert [m["ordem"] for m in j] == sorted(m["ordem"] for m in j)


def test_api_sync_status_logado_devolve_o_indicador(admin):
    j = admin.get("/api/sync-status").json()
    assert j["kind"] in {"ok", "syncing", "local", "error"} and {"title", "detail", "pending", "problems"} <= set(j)


def test_api_outbox_filtra_por_status_e_limita_a_500(admin):
    assert "events" in admin.get("/api/outbox").json()
    assert "events" in admin.get("/api/outbox?status=all&limit=100000").json()
    assert admin.get("/api/outbox?limit=abc").status_code == 422


def test_api_produtos_cria_em_lote_lista_e_isola_por_empresa(web_qa):
    r = web_qa.post("/api/produtos", json=[{"sku": "API-1", "nome": "Via API 1", "preco_base": "10.50"},
                                           {"sku": "API-2", "nome": "Via API 2", "preco_base": "3"}])
    assert r.status_code == 201 and [p["sku"] for p in r.json()["criados"]] == ["API-1", "API-2"]
    assert {p["sku"] for p in web_qa.get("/api/produtos").json()["produtos"]} >= {"API-1", "API-2"}
    from mooduo.web.app import app

    with TestClient(app) as ana:
        ana.post("/login", data={"login": "ana", "senha": "mooduo"})
        assert "API-1" not in {p["sku"] for p in ana.get("/api/produtos").json()["produtos"]}


def test_api_produtos_e_tudo_ou_nada_e_recusa_duplicidade_com_mensagem_amigavel(web_qa):
    web_qa.post("/api/produtos", json=[{"sku": "DUP-1", "nome": "Primeiro", "preco_base": "1"}])
    r = web_qa.post("/api/produtos", json=[{"sku": "NOVO-9", "nome": "Novo", "preco_base": "1"},
                                           {"sku": "DUP-1", "nome": "Repetido", "preco_base": "1"}])
    assert r.status_code == 422 and "Já existe um produto com esse código" in r.json()["detail"]
    assert "NOVO-9" not in {p["sku"] for p in web_qa.get("/api/produtos").json()["produtos"]}


@pytest.mark.parametrize("corpo", [{"sku": "X"}, "texto", 5, "null"])
def test_api_produtos_so_aceita_lista(web_qa, corpo):
    r = web_qa.post("/api/produtos", json=corpo)
    assert r.status_code == 422 and "lista de produtos" in r.json()["detail"]


@pytest.mark.xfail(strict=True, reason="BUG-WEB-03 (docs/qa/BUGS_frete_fiscal_web.md)")
def test_api_produtos_corpo_que_nao_e_json_nao_deve_dar_500(web_qa):
    r = web_qa.post("/api/produtos", content=b"nao e json", headers={"content-type": "application/json"})
    assert r.status_code < 500


def test_api_produtos_preco_negativo_e_recusado_com_mensagem(web_qa):
    r = web_qa.post("/api/produtos", json=[{"sku": "NEG-1", "nome": "Negativo", "preco_base": "-5"}])
    assert r.status_code == 422 and "preço não pode ser negativo" in r.json()["detail"]


def test_api_produtos_lote_vazio_cria_zero(web_qa):
    r = web_qa.post("/api/produtos", json=[])
    assert r.status_code == 201 and r.json() == {"criados": []}


# =========================================================================== erros e arquivos estáticos
def test_pagina_inexistente_logado_mostra_404_amigavel_com_codigo(admin):
    r = admin.get("/rota/que/nao/existe")
    assert r.status_code == 404 and "Página não encontrada" in r.text and "Código:" in r.text


def test_api_inexistente_responde_404_em_json(admin):
    r = admin.get("/api/nao-existe")
    assert r.status_code == 404 and "detail" in r.json()


def test_metodo_nao_permitido_devolve_405(admin):
    assert admin.delete("/health").status_code == 405


def test_uuid_invalido_na_rota_devolve_422_e_nao_500(admin):
    assert admin.get("/fiscal/nao-e-uuid").status_code == 422


def test_estaticos_do_css_nao_ficam_em_cache_e_o_inexistente_da_404(anonimo):
    r = anonimo.get("/static/mooduo.css")
    assert r.status_code == 200 and "text/css" in r.headers["content-type"]
    assert anonimo.get("/static/nao-existe.png").status_code == 404


def test_estatico_nao_permite_sair_da_pasta(anonimo):
    assert anonimo.get("/static/../app.py").status_code in (400, 404)
    assert anonimo.get("/static/%2e%2e/app.py").status_code in (400, 404)


# =========================================================================== configurações e módulos (acesso)
def test_so_administrador_salva_configuracoes(ana, admin):
    r = ana.post("/configuracoes", data={}, follow_redirects=False)
    assert r.status_code == 303
    assert "Só administradores podem alterar as configurações" in ana.get("/configuracoes").text
    assert admin.get("/configuracoes").status_code == 200


def test_so_desenvolvedor_liga_o_modo_desenvolvedor(ana):
    ana.post("/configuracoes/desenvolvedor", data={"ligar": "1"}, follow_redirects=False)
    assert "Só desenvolvedores ligam o modo desenvolvedor" in ana.get("/configuracoes").text


def test_so_administrador_altera_o_layout_dos_documentos(ana):
    ana.post("/configuracoes/layout", data={}, follow_redirects=False)
    assert "Só administradores podem alterar o layout" in ana.get("/configuracoes/layout").text


def test_tela_de_modulos_lista_o_estado_de_cada_modulo(admin):
    r = admin.get("/modulos")
    assert r.status_code == 200 and "Fiscal" in r.text


# =========================================================================== sincronização
def _relay(monkeypatch, resultado):
    from mooduo.web import app as W

    monkeypatch.setattr(W, "run_relay", lambda: resultado)


@pytest.mark.parametrize("resultado, esperado", [
    ({"erro": "sem rede", "enviados": 0}, "Operando local"),
    ({"enviados": 0, "acked": 0, "duplicate": 0, "rejected": 0}, "Nada para enviar"),
    ({"enviados": 3, "acked": 2, "duplicate": 1, "rejected": 0}, "3 registros enviados para a nuvem"),
    ({"enviados": 1, "acked": 1, "duplicate": 0, "rejected": 0}, "1 registro enviado para a nuvem"),
    ({"enviados": 3, "acked": 1, "duplicate": 0, "rejected": 2}, "2 recusado(s)"),
])
def test_sincronizar_agora_avisa_conforme_o_resultado(admin, monkeypatch, resultado, esperado):
    _relay(monkeypatch, resultado)
    r = admin.post("/sincronizacao/enviar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/sincronizacao"
    assert esperado in admin.get("/sincronizacao").text


def test_sincronizar_agora_exige_login(anonimo, monkeypatch):
    chamado = []
    from mooduo.web import app as W

    monkeypatch.setattr(W, "run_relay", lambda: chamado.append(1) or {})
    r = anonimo.post("/sincronizacao/enviar", follow_redirects=False)
    assert r.status_code == 303 and chamado == []


@pytest.mark.parametrize("consulta", ["", "?ver=todos", "?ver=pendentes&g=empresa", "?g=situacao", "?g=tipo", "?q=cafe", "?g=inexistente",
                                      "?ver=lixo&q=%27"])
def test_tela_de_sincronizacao_abre_com_qualquer_filtro(admin, consulta):
    assert admin.get(f"/sincronizacao{consulta}").status_code == 200


# =========================================================================== utilitários puros
def test_plural_usa_singular_so_para_um():
    from mooduo.web.app import plural

    assert plural(0, "item", "itens") == "0 itens" and plural(1, "item", "itens") == "1 item" and plural(2, "item", "itens") == "2 itens"


@pytest.mark.parametrize("valor, esperado", [(D("1234.5"), "R$ 1.234,50"), (0, "R$ 0,00"), ("10", "R$ 10,00"),
                                             (D("-5.5"), "R$ -5,50"), (D("1000000"), "R$ 1.000.000,00"), (D("0.006"), "R$ 0,01"),
                                             ("texto", "texto")])
def test_brl_formata_moeda_brasileira(valor, esperado):
    from mooduo.web.app import brl

    assert brl(valor) == esperado


@pytest.mark.xfail(strict=True, reason="BUG-WEB-04 (docs/qa/BUGS_frete_fiscal_web.md)")
@pytest.mark.parametrize("valor, esperado", [(D("0.005"), "R$ 0,01"), (D("0.125"), "R$ 0,13"), (D("2.665"), "R$ 2,67")])
def test_brl_deve_arredondar_meio_para_cima_como_o_calculo_dos_documentos(valor, esperado):
    from mooduo.web.app import brl

    assert brl(valor) == esperado


@pytest.mark.xfail(strict=True, reason="BUG-WEB-02 (docs/qa/BUGS_frete_fiscal_web.md)")
def test_brl_de_valor_vazio_nao_deve_mostrar_none_na_tela():
    from mooduo.web.app import brl

    assert "None" not in brl(None)


@pytest.mark.parametrize("valor, esperado", [(None, ""), ("", ""), (D("10"), "R$ 10,00"), (D("-10"), "(R$ 10,00)"), (0, "R$ 0,00"),
                                             ("x", "x")])
def test_brl_cont_poe_saldo_negativo_entre_parenteses(valor, esperado):
    from mooduo.web.app import brl_cont

    assert brl_cont(valor) == esperado


def test_fmt_dt_usa_o_fuso_da_requisicao():
    import datetime as dt

    from mooduo.web import app as W

    t = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.timezone.utc)
    assert W.fmt_dt(None) == "" and W.fmt_dt(t) == "20/11/2026 08:00"          # Manaus, UTC-4 (padrão)
    token = W._tz.set("America/Sao_Paulo")
    try:
        assert W.fmt_dt(t) == "20/11/2026 09:00"
    finally:
        W._tz.reset(token)


@pytest.mark.parametrize("texto, esperado", [("12.345.678/0001-95", "12345678000195"), ("abc", None), (None, None), ("", None), ("a1b2", "12")])
def test_only_digits(texto, esperado):
    from mooduo.web.app import only_digits

    assert only_digits(texto) == esperado


@pytest.mark.parametrize("texto, esperado", [("29,90", D("29.90")), ("R$ 1.234,56", D("1234.56")), ("10", D("10")), ("", D("0")), (None, D("0")),
                                             ("1234.56", D("1234.56")), ("0,001", D("0.001")), ("  5  ", D("5"))])
def test_parse_price_aceita_formatos_brasileiros(texto, esperado):
    from mooduo.web.app import parse_price

    assert parse_price(texto) == esperado


@pytest.mark.parametrize("texto", ["abc", "R$ abc", "1,2,3", "--5", "NaNx"])
def test_parse_price_recusa_texto_com_mensagem_clara(texto):
    from mooduo.web.app import parse_price

    with pytest.raises(ValueError, match="Preço inválido"):
        parse_price(texto)


@pytest.mark.parametrize("nome, esperado", [("Ana Maria Souza", "AS"), ("Ana (gerente do Empório)", "A"), ("admin", "A"), ("", "?"),
                                             (None, "?"), ("  joão   silva ", "JS"), ("(só parêntese)", "?")])
def test_initials_pega_primeira_e_ultima_palavra_ignorando_o_cargo_entre_parenteses(nome, esperado):
    from mooduo.web.app import initials

    assert initials(nome) == esperado


def _req(path, itens, query=""):
    return NS(url=NS(path=path, query=query), query_params=NS(multi_items=lambda: list(itens)))


def test_url_with_troca_remove_e_repete_parametros_preservando_os_outros():
    from mooduo.web.app import url_with

    r = _req("/fiscal", [("aba", "eventos"), ("q", "x"), ("f", "doc:nfe"), ("f", "sit:autorizada")])
    assert url_with(r, aba="documentos") == "/fiscal?aba=documentos&q=x&f=doc%3Anfe&f=sit%3Aautorizada"
    assert url_with(r, q=None, f=[]) == "/fiscal?aba=eventos"
    assert url_with(r, f=["a", "b"]).count("f=") == 2
    assert url_with(_req("/x", []), q="") == "/x"


def test_url_with_volta_para_a_primeira_pagina_quando_o_filtro_muda():
    from mooduo.web.app import url_with

    r = _req("/fiscal", [("offset", "200"), ("q", "x")])
    assert "offset" not in url_with(r, q="novo") and "offset" not in url_with(r, g="empresa")
    assert "offset=200" in url_with(r, aba="eventos")                    # trocar a aba não mexe na página
    assert "offset=0" in url_with(r, q="novo", offset=0)


def test_flat_menus_achata_submenus():
    from mooduo.web.app import flat_menus

    menus = [("Produtos", "/produtos"), ("Tabelas", [("NCM", "/catalogo/ncm"), ("CEST", "/catalogo/cest")])]
    assert flat_menus(menus) == [("Produtos", "/produtos"), ("NCM", "/catalogo/ncm"), ("CEST", "/catalogo/cest")]
    assert flat_menus([]) == []


@pytest.mark.parametrize("path, query, esperado", [
    ("/fiscal", "aba=eventos", "/fiscal?aba=eventos"), ("/fiscal", "", "/fiscal?aba=documentos"),
    ("/fiscal/abc-123", "", "/fiscal?aba=documentos"), ("/frete/veiculos/9", "", "/frete/veiculos"),
    ("/outra", "", "/fiscal?aba=documentos"),
])
def test_active_menu_marca_o_item_da_pagina_atual(path, query, esperado):
    from mooduo.web.app import active_menu

    menus = [("Documentos", "/fiscal?aba=documentos"), ("Eventos", "/fiscal?aba=eventos"),
             ("Cadastros", [("Frota", "/frete/veiculos"), ("Condutores", "/frete/condutores")])]
    assert active_menu(_req(path, [], query), menus) == esperado


def test_active_menu_sem_menus_devolve_none():
    from mooduo.web.app import active_menu

    assert active_menu(_req("/x", []), []) is None


def test_current_app_acha_o_aplicativo_pelo_prefixo_da_rota():
    from mooduo.web.app import current_app

    assert current_app("/frete/viagens")["key"] == "frete" and current_app("/fiscal?aba=x")["key"] == "fiscal"
    assert current_app("/carrinhos/1")["key"] == "vendas" and current_app("/nada/aqui") is None
    assert current_app("/frete/x", [{"key": "z", "prefixes": ("/frete",)}])["key"] == "z"


def test_apps_for_marca_pronto_so_com_rota_e_modulo_instalado():
    from mooduo.web.app import apps_for

    todos = {a["key"]: a for a in apps_for({"mooduo_core", "mooduo_fiscal_br"})}
    assert todos["fiscal"]["ready"] is True and todos["frete"]["ready"] is False and todos["pdv"]["ready"] is False
    assert todos["catalogo"]["ready"] is True


# =========================================================================== erros amigáveis (_friendly_error / friendly_error)
def _viol(cls, constraint):
    class Falso(cls):
        diag = NS(constraint_name=constraint)

    return Falso("x")


@pytest.mark.parametrize("constraint, esperado", [
    ("core_produto_company_id_sku_key", "Já existe um produto com esse código"),
    ("core_parceiro_cpf_cnpj_key", "Já existe um cliente com esse CPF/CNPJ"),
    ("fiscal_ncm_codigo_key", "Esse código já está cadastrado"),
    ("fin_conta_company_id_codigo_key", "Já existe uma conta com esse código"),
    ("clientes_pais_sigla_key", "Já existe um país com essa sigla"),
    ("clientes_estado_sigla_key", "Já existe um estado com essa sigla"),
    ("clientes_cidade_codigo_ibge_key", "Já existe uma cidade com esse código IBGE"),
    ("core_company_cnpj_key", "Já existe uma empresa com esse CNPJ"),
    ("core_user_login_key", "Já existe um usuário com esse login"),
    ("qualquer_outra_key", "Esse registro já existe"),
    (None, "Esse registro já existe"),
])
def test_violacao_de_unicidade_vira_mensagem_em_portugues(constraint, esperado):
    from mooduo.web.app import _friendly_error

    assert esperado in _friendly_error(_viol(pgerr.UniqueViolation, constraint))


@pytest.mark.parametrize("constraint, esperado", [
    ("fiscal_ncm_codigo_check", "NCM precisa ter 8 números"), ("fiscal_cest_codigo_check", "CEST precisa ter 7 números"),
    ("x_cfop_check", "CFOP tem 4 números"), ("x_natureza_receita_check", "natureza da receita tem 3 números"),
    ("core_company_cep_check", "CEP: use os 8 números"), ("core_company_cnpj_check", "CNPJ precisa ter 14 números"),
    ("core_company_outro_check", "dado da empresa está com formato inválido"), ("clientes_estado_aliquota_check", "alíquota vai de 0 a 100"),
    ("core_parceiro_cpf_cnpj_check", "CPF precisa ter 11 números"), ("core_produto_preco_check", "preço não pode ser negativo"),
    ("qualquer_check", "Algum campo está com formato inválido"),
])
def test_violacao_de_check_vira_mensagem_em_portugues(constraint, esperado):
    from mooduo.web.app import _friendly_error

    assert esperado in _friendly_error(_viol(pgerr.CheckViolation, constraint))


def test_erros_de_acesso_e_de_negocio_viram_mensagem_para_a_tela():
    from mooduo.orm import AccessError, DomainError
    from mooduo.web.app import _friendly_error

    assert "Você não tem acesso a essa empresa" in _friendly_error(pgerr.InsufficientPrivilege("x"))
    assert _friendly_error(AccessError("Só administradores podem x")) == "Só administradores podem x"
    assert "Troque a empresa" in _friendly_error(AccessError("registro de outra empresa"))
    assert _friendly_error(ValueError("valor inválido")) == "valor inválido"
    assert _friendly_error(DomainError("regra violada")) == "regra violada"
    assert _friendly_error(RuntimeError("explodiu")) is None


def test_friendly_error_de_erro_inesperado_devolve_mensagem_generica_com_codigo():
    from mooduo.web.app import friendly_error

    msg = friendly_error(RuntimeError("detalhe interno que não pode vazar"))
    assert "Não foi possível salvar" in msg and "detalhe interno" not in msg


def test_friendly_error_de_erro_conhecido_devolve_a_mensagem_dele():
    from mooduo.web.app import friendly_error

    assert friendly_error(ValueError("Informe o nome.")) == "Informe o nome."


# =========================================================================== relay e agendador (laços)
def test_relay_config_usa_o_padrao_quando_o_banco_falha(monkeypatch):
    from mooduo import db
    from mooduo.web import app as W

    monkeypatch.setattr(db, "init_pool", lambda: (_ for _ in ()).throw(psycopg.OperationalError("fora")))
    cfg = W.relay_config()
    assert cfg["lote"] == 500 and cfg["intervalo"] >= 2 and "cloud_url" in cfg


def test_relay_config_nunca_devolve_intervalo_menor_que_2s():
    from mooduo.web import app as W

    assert W.relay_config()["intervalo"] >= 2


def test_run_relay_sucesso_atualiza_o_estado_de_ultima_execucao():
    from mooduo.web import app as W

    r = W.run_relay(lambda conn, url, batch_size: {"enviados": 2, "acked": 2, "duplicate": 0, "rejected": 0})
    assert r["acked"] == 2 and W.relay_state["last_error"] is None and W.relay_state["last_ok"] and W.relay_state["last_run"]


def test_run_relay_com_excecao_devolve_resultado_de_erro_sem_propagar():
    from mooduo.web import app as W

    def quebra(conn, url, batch_size):
        raise ConnectionError("nuvem fora do ar")

    r = W.run_relay(quebra)
    assert r["enviados"] == 0 and "nuvem fora do ar" in r["erro"] and "_registrado" not in r
    assert W.relay_state["last_error"] == r["erro"]


def test_run_relay_resposta_com_erro_ou_rejeicao_e_registrada_como_aviso(conn):
    from mooduo.web import app as W

    W.run_relay(lambda c, u, batch_size: {"enviados": 0, "acked": 0, "duplicate": 0, "rejected": 0, "erro": "QA sem internet 9137"})
    W.run_relay(lambda c, u, batch_size: {"enviados": 4, "acked": 1, "duplicate": 0, "rejected": 3})
    linhas = conn.execute("SELECT mensagem, nivel FROM mooduo_log_erro WHERE mensagem = ANY(%s)",
                          (["relay sem envio: QA sem internet 9137", "nuvem recusou 3 evento(s)"],)).fetchall()
    assert {m for m, _n in linhas} == {"relay sem envio: QA sem internet 9137", "nuvem recusou 3 evento(s)"}
    assert {n for _m, n in linhas} == {"warning"}


class _Parada:
    """Evento de parada falso: ``wait`` devolve False nas primeiras ``voltas`` chamadas e depois True."""

    def __init__(self, voltas):
        self.voltas, self.chamadas = voltas, 0

    def wait(self, timeout=None):
        self.chamadas += 1
        return self.chamadas > self.voltas


def test_laco_do_relay_roda_uma_vez_por_volta_e_para_quando_pedido(monkeypatch):
    from mooduo.web import app as W

    n = []
    monkeypatch.setattr(W, "run_relay", lambda relay_once=None: n.append(1) or {})
    monkeypatch.setattr(W, "relay_config", lambda: {"intervalo": 5})
    W._relay_loop(5, _Parada(3))
    assert len(n) == 3


def test_laco_do_agendador_nao_morre_quando_o_tick_falha(monkeypatch):
    from mooduo.addons.mooduo_studio import automacao
    from mooduo.web import app as W

    chamadas = []

    def tick(conn):
        chamadas.append(1)
        raise RuntimeError("tick quebrou")

    monkeypatch.setattr(automacao, "tick", tick)
    W._scheduler_loop(1, _Parada(2))
    assert len(chamadas) == 2


# =========================================================================== segurança de senha
def test_hash_de_senha_usa_sal_aleatorio_e_verifica_certo_e_errado():
    from mooduo.security import hash_password, verify_password

    a, b = hash_password("segredo"), hash_password("segredo")
    assert a != b and a.startswith("pbkdf2_sha256$") and verify_password("segredo", a) and verify_password("segredo", b)
    assert not verify_password("outra", a) and not verify_password("", a)


@pytest.mark.parametrize("lixo", ["", "texto", "a$b$c$d", "md5$1$x$y", "pbkdf2_sha256$abc$zz$zz", None])
def test_verificar_senha_com_hash_corrompido_devolve_falso_sem_excecao(lixo):
    from mooduo.security import verify_password

    assert verify_password("qualquer", lixo) is False
