"""Configurações (mooduo_settings): registro, isolamento por empresa, permissões e relay."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import re
import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_settings import models as S
from mooduo.config import settings
from mooduo.modules.manifest import ManifestError
from mooduo.orm import AccessError, Filter


# --------------------------------------------------------------------------- registro
def test_registro_junta_secoes_de_todos_os_modulos():
    secs = S.load_registry(settings.addons_path, {"mooduo_core", "mooduo_sync", "mooduo_settings"})
    keys = [s.key for s in secs]
    assert keys[:5] == ["geral", "site", "catalogo", "contatos", "sincronizacao"]
    assert {"pdv", "restaurante", "servicos", "fiscal", "financeiro"} <= set(keys)
    by = {s.key: s for s in secs}
    assert by["catalogo"].installed and by["sincronizacao"].installed
    assert not by["fiscal"].installed and not by["pdv"].installed   # registro mantém os módulos não instalados
    defs = S.definitions(secs)
    assert defs["fiscal.ambiente"].options[0][0] == "homologacao"
    assert "acesso" not in by and by["site"].label == "Site"          # Google mora na seção Site
    assert defs["acesso.google_client_secret"].section == "site"      # chave antiga mantida: valor salvo não se perde
    assert defs["sync.lote"].scope == "global" and defs["catalogo.compartilhar_padrao"].scope == "company"
    assert all(len(g.settings) <= S.MAX_PER_GROUP for s in secs for g in s.groups)


def test_registro_valida_tipo_e_limite_por_bloco(tmp_path):
    f = tmp_path / "settings.yaml"
    f.write_text("sections:\n- {key: x, label: X, groups: [{key: g, label: G, settings: [{key: x.a, label: A, type: cor, scope: global}]}]}\n")
    with pytest.raises(ManifestError, match="tipo inválido"):
        S._parse_file(f, "mooduo_x")
    many = ", ".join(f"{{key: x.k{i}, label: K, type: bool, scope: global}}" for i in range(6))
    f.write_text(f"sections:\n- {{key: x, label: X, groups: [{{key: g, label: G, settings: [{many}]}}]}}\n")
    with pytest.raises(ManifestError, match="máximo é 5"):
        S._parse_file(f, "mooduo_x")


def test_conversao_de_valores_com_mensagens_claras():
    assert S.definition("sync.lote").parse("50") == 50
    with pytest.raises(ValueError, match="entre 1 e 500"):
        S.definition("sync.lote").parse("9999")
    with pytest.raises(ValueError, match="número inteiro"):
        S.definition("sync.lote").parse("muitos")
    assert S.definition("financeiro.troco_maximo").parse("1.250,5") == "1250.50"
    assert S.definition("catalogo.compartilhar_padrao").parse(None) is False
    d = S.definition("sync.intervalo")
    assert d.min <= d.default_value() <= d.max      # padrão herdado da instalação cabe na faixa
    with pytest.raises(ValueError, match="opções"):
        S.definition("fiscal.ambiente").parse("teste")


# --------------------------------------------------------------------------- valores e isolamento
def test_valor_por_empresa_nao_vaza_para_outra(make_env):
    with make_env("A", allowed="AB") as env:
        antes = {e.event_id for e in env["sync.outbox"].search(Filter.eq("aggregate_type", "settings.value"))}
        assert S.get_value(env, "catalogo.exigir_ncm") is False          # padrão
        assert S.set_values(env, {"catalogo.exigir_ncm": True, "catalogo.unidade_padrao": "kg"}) == [
            "catalogo.exigir_ncm", "catalogo.unidade_padrao"]
        assert S.get_value(env, "catalogo.exigir_ncm") is True
        assert S.set_values(env, {"catalogo.exigir_ncm": True}) == []   # nada mudou: sem evento novo
        ev = [e for e in env["sync.outbox"].search(Filter.eq("aggregate_type", "settings.value")) if e.event_id not in antes]
        assert len(ev) == 2 and {e.company_id for e in ev} == {env.company_id}
        # Mesmo vendo A e B, a empresa ativa B continua com o padrão
    with make_env("B", allowed="B") as env:
        assert S.get_value(env, "catalogo.exigir_ncm") is False
        assert env["settings.value"].search_count() == 0


def test_rls_esconde_configuracao_de_outra_empresa(make_env, conn):
    with make_env("A", rollback=False) as env:
        S.set_values(env, {"contatos.exigir_documento": True})
    try:
        with make_env("B") as env:
            n = env.conn.execute("SELECT count(*) FROM settings_value WHERE key='contatos.exigir_documento'").fetchone()[0]
            assert n == 0
        with make_env("A") as env:
            n = env.conn.execute("SELECT count(*) FROM settings_value WHERE key='contatos.exigir_documento'").fetchone()[0]
            assert n == 1
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM settings_value WHERE key='contatos.exigir_documento'")


def test_global_vale_para_todas_as_empresas(make_env):
    with make_env("A") as env:
        S.set_values(env, {"sync.lote": 7})
        row = env["settings.value"].search(Filter.eq("key", "sync.lote"))
        assert row.company_id is None and row.shared
        assert S.read_global(env.conn, "sync.lote") == 7


def test_so_administrador_altera(make_env, conn):
    ana = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
    admin = conn.execute("SELECT id, is_admin FROM core_user WHERE login='admin'").fetchone()
    assert admin[1] is True
    with make_env("A") as env:
        env.user_id = ana
        with pytest.raises(AccessError, match="administradores"):
            S.set_values(env, {"catalogo.exigir_ncm": True})
        env.user_id = admin[0]
        assert S.set_values(env, {"catalogo.exigir_ncm": True})


# --------------------------------------------------------------------------- relay usa as configurações
def test_relay_usa_endereco_e_lote_configurados(make_env, monkeypatch):
    from mooduo.addons.mooduo_sync import models as sync
    from mooduo.web import app as webapp

    calls = []

    def fake_post(url, content, headers, timeout):
        import json

        import httpx

        calls.append((url, len(json.loads(content)["events"])))
        return httpx.Response(503, request=httpx.Request("POST", url))

    monkeypatch.setattr(sync.httpx, "post", fake_post)
    with make_env("A", rollback=False) as env:
        S.set_values(env, {"sync.cloud_url": "http://nuvem-configurada:9000", "sync.lote": 1, "sync.intervalo": 30})
        env["core.produto"].create({"sku": "CFG-1", "nome": "Teste config"})
    try:
        cfg = webapp.relay_config()
        assert cfg == {"cloud_url": "http://nuvem-configurada:9000", "lote": 1, "intervalo": 30}
        res = webapp.run_relay()
        assert res["erro"] and calls
        assert calls[0][0] == "http://nuvem-configurada:9000/sync/v1/events:batch" and calls[0][1] == 1
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM settings_value WHERE key LIKE 'sync.%'")
    assert webapp.relay_config()["cloud_url"] == settings.cloud_url  # volta ao endereço da instalação


# --------------------------------------------------------------------------- tela
@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_tela_de_configuracoes_e_permissoes(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    assert "Configurações" in web.get("/").text
    page = web.get("/configuracoes").text
    for label in ["Geral", "Catálogo", "Clientes", "Sincronização", "Fiscal", "Usuários e acesso",
                  "Exigir CPF ou CNPJ", "Série da NFC-e"]:
        assert label in page, label
    assert 'name="fiscal.serie_nfce"' in page   # Fiscal instalado
    from mooduo import db
    from mooduo.web.app import installed_modules
    with db.init_pool().connection() as conn:
        secs = S.load_registry(settings.addons_path, installed_modules(conn))
    assert set(re.findall(r'data-settings-tab="([^"]+)"', page)) == {
        s.key for s in secs if s.installed and s.key != "whatsapp"
    }
    assert "Em breve" not in re.search(r'<nav class="o-settings-tabs".*?</nav>', page, re.S).group(0)
    r = web.post("/configuracoes", data={"__keys": ["sync.lote"], "sync.lote": "0"})
    assert "entre 1 e 500" in r.text and "Não foi salvo" in r.text
    r = web.post("/configuracoes", data={"__keys": ["contatos.compartilhar_padrao", "catalogo.unidade_padrao",
                                                    "fiscal.serie_nfce"],
                                         "contatos.compartilhar_padrao": "1", "catalogo.unidade_padrao": "cx",
                                         "fiscal.serie_nfce": "5"})
    assert "Configurações salvas (3 alterações)" in r.text            # o Fiscal é instalado: a série da NFC-e agora salva
    novo = web.get("/clientes/novo").text
    assert 'name="shared" value="1" checked' in novo
    assert re.search(r'<option value="cx"\s+selected', web.get("/produtos/novo").text)
    # desfaz para não afetar outros testes
    web.post("/configuracoes", data={"__keys": ["contatos.compartilhar_padrao", "catalogo.unidade_padrao",
                                                "fiscal.serie_nfce"],
                                     "catalogo.unidade_padrao": "un", "fiscal.serie_nfce": "1"})

    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    page = web.get("/configuracoes").text
    assert "Somente leitura" in page and 'form="settings-form"' not in page
    r = web.post("/configuracoes", data={"__keys": ["catalogo.exigir_ncm"], "catalogo.exigir_ncm": "1"})
    assert "Só administradores" in r.text


def test_exigencias_configuradas_valem_nos_cadastros(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    web.post("/configuracoes", data={"__keys": ["contatos.exigir_documento", "catalogo.exigir_ncm"],
                                     "contatos.exigir_documento": "1", "catalogo.exigir_ncm": "1"})
    try:
        r = web.post("/clientes", data={"nome": "Sem documento"})
        assert "exige o documento" in r.text
        r = web.post("/produtos", data={"nome": "Sem NCM", "sku": "SEM-NCM"})
        assert "exige NCM" in r.text
        import re

        ncm = re.findall(r"/catalogo/ncm/([0-9a-f-]{36})", web.get("/catalogo/ncm?q=19059090").text)[0]
        r = web.post("/produtos", data={"nome": "Com NCM", "sku": "COM-NCM", "ncm_id": ncm})
        assert "salvo" in r.text
    finally:
        web.post("/configuracoes", data={"__keys": ["contatos.exigir_documento", "catalogo.exigir_ncm"]})


def test_whatsapp_configuracoes_dentro_do_modulo(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    geral = web.get("/configuracoes").text
    assert "servicos.wa_phone_number_id" not in geral          # saiu da tela geral
    r = web.get("/whatsapp/configuracoes")
    assert r.status_code == 200
    assert "servicos.wa_phone_number_id" in r.text and 'action="/whatsapp/configuracoes"' in r.text
    r = web.post("/whatsapp/configuracoes", data={"__keys": ["servicos.wa_phone_number_id"],
                                                  "servicos.wa_phone_number_id": "123456"})
    assert "/whatsapp/configuracoes" in str(r.url) and "123456" in r.text
    web.post("/whatsapp/configuracoes", data={"__keys": ["servicos.wa_phone_number_id"],
                                              "servicos.wa_phone_number_id": ""})   # desfaz
