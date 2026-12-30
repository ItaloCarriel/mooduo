"""Registro pelo painel e autorização OAuth de ferramenta dinâmica."""
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_mcp import chat_mcp as T, conexoes as C, registro as R
from mooduo.web import app as W, mcp_oauth as O, mcp_web as M
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401
from tests.test_mcp_chat_http import _autenticar, _call, _csrf, _nomes
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp


def test_registrar_modelo_e_autorizar_sem_ampliar_token_antigo(empresa_isolada, monkeypatch):  # noqa: F811
    garantir_modulo_mcp()
    qa = empresa_isolada
    with _admin() as conn:
        conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (qa.user_id,))
    with env_commit(qa.id) as env:
        for modulo in (C.MODULO, T.MODULO):
            env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
                ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (qa.id, modulo))
    monkeypatch.setattr(M, "_JANELAS", {})
    opts = {"base_url": O.ISSUER, "follow_redirects": False}
    with TestClient(W.app, **opts) as browser, TestClient(W.app, **opts) as api:
        assert browser.post("/login", data={"login": qa.login, "senha": qa.senha}).status_code == 303
        browser.post("/empresa", data={"company_id": str(qa.id)})
        pagina_servidor = browser.get("/integracoes/mcp/servidor")
        assert browser.post("/integracoes/mcp/servidor/gerar-ferramentas", data={
            "modulo": T.MODULO, "modo": "leitura", "mcp_csrf": _csrf(pagina_servidor.text)}).status_code == 303
        cliente = api.post(O.PREFIXO + "/register", json={"redirect_uris": [O.RETORNO_CHATGPT]}).json()["client_id"]
        antigo = _autenticar(browser, api, cliente, False)["access_token"]
        pagina = browser.get("/integracoes/mcp/ferramentas")
        assert pagina.status_code == 200
        assert 'value="estoque.ponto|create"' in pagina.text
        assert 'value="clientes.referencia_comercial|create"' in pagina.text
        response = browser.post("/integracoes/mcp/ferramentas/registrar", data={
            "modelo": "estoque.ponto", "operacao": "create", "mcp_csrf": _csrf(pagina.text)})
        assert response.status_code == 303
        detalhe = browser.get(response.headers["location"])
        assert detalhe.status_code == 200
        assert browser.post(response.headers["location"] + "/salvar", data={
            "mcp_csrf": _csrf(detalhe.text), "ativa": "1", "limite_max": "30",
            "usuario": str(qa.user_id), "campo_nome": "1", "obrig_nome": "1"}).status_code == 303
        nome = R.nome_da("estoque.ponto", "create")
        assert nome not in _nomes(api, antigo)
        novo = _autenticar(browser, api, cliente, True)["access_token"]
        assert nome in _nomes(api, novo)
        assert _call(api, novo, nome, {"nome": "Ponto teste MCP"})["estado"] == "criado"

