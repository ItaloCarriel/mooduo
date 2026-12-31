"""OAuth e RPC com banco descartável; provedor WhatsApp simulado."""
from uuid import uuid4

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_mcp import conexoes as C, registro as R, whatsapp_mcp as WA
from mooduo.web import app as W, mcp_oauth as O, mcp_web as M
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401
from tests.test_mcp_chat_http import _autenticar, _call, _csrf, _nomes
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp


def test_whatsapp_exige_conexao_atualizada_e_escrita(empresa_isolada, monkeypatch):  # noqa: F811
    garantir_modulo_mcp()
    qa = empresa_isolada
    with _admin() as conn:
        conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (qa.user_id,))
    monkeypatch.setattr(M, "_JANELAS", {})
    monkeypatch.setattr(WA, "disponivel", lambda env, op: True)
    enviados = []
    def transporte_simulado(factory, conversa, nonce, corpo, *, consentimento):
        with factory():
            enviados.append({"id": str(conversa), "nonce": str(nonce), "corpo": corpo, "consentimento": consentimento})
        return "aceito"
    monkeypatch.setattr(WA.EVO, "_enviar", transporte_simulado)
    monkeypatch.setattr(WA, "executar", lambda env, op, args: {"id": str(uuid4()), "estado": "aberta"})
    with env_commit(qa.id) as env:
        env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (qa.id, C.MODULO))
    opts = {"base_url": O.ISSUER, "follow_redirects": False}
    with TestClient(W.app, **opts) as browser, TestClient(W.app, **opts) as api:
        assert browser.post("/login", data={"login": qa.login, "senha": qa.senha}).status_code == 303
        browser.post("/empresa", data={"company_id": str(qa.id)})
        pag = browser.get("/integracoes/mcp/servidor")
        assert browser.post("/integracoes/mcp/servidor/gerar-ferramentas", data={
            "modulo": WA.MODULO, "modo": "todas", "mcp_csrf": _csrf(pag.text)}).status_code == 303
        cliente = api.post(O.PREFIXO + "/register", json={"redirect_uris": [O.RETORNO_CHATGPT]}).json()["client_id"]
        enviar = R.nome_da(WA.MODELO, "write")
        abrir = R.nome_da(WA.MODELO, "create")
        apenas_leitura = _autenticar(browser, api, cliente, False)["access_token"]
        assert enviar not in _nomes(api, apenas_leitura)
        cred = _autenticar(browser, api, cliente, True)["access_token"]
        assert {enviar, abrir} <= _nomes(api, cred)
        assert _call(api, cred, abrir, {"numero": "+5511999999999"})["estado"] == "aberta"
        args = {"id": str(uuid4()), "nonce": str(uuid4()), "corpo": "QA", "consentimento": True}
        _call(api, apenas_leitura, enviar, args, erro=True)
        assert not enviados
        assert _call(api, cred, enviar, args)["estado"] == "aceito"
        assert enviados == [args]


def test_whatsapp_nova_mensagem_apos_tentativa_legada(empresa_isolada, monkeypatch):  # noqa: F811
    from mooduo import db
    from mooduo.addons.mooduo_core import segmentos
    from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
    from tests.test_evolution_chat_cancelamento import config, set_config
    from tests.test_evolution_chat_transport import DEST

    garantir_modulo_mcp()
    qa = empresa_isolada
    config(monkeypatch, qa.id)
    monkeypatch.setattr(M, "_JANELAS", {})
    sends = []
    def send(_identity, _key, number, body):
        sends.append((number, body))
        return "mock-independent-mcp"
    monkeypatch.setattr(T, "enviar", send)
    with _admin() as conn:
        conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (qa.user_id,))
    with env_commit(qa.id) as env:
        segmentos._gravar(env.conn, qa.id, WA.MODULO, True, "manual")
        segmentos.limpar_cache()
        set_config(env)
        env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (qa.id, C.MODULO))
    old_nonce = uuid4()
    with db.pooled_env(user_id=qa.user_id, company_id=qa.id, company_ids=[qa.id]) as env:
        WA.EVO.vincular(env, confirmar=True)
        cv = WA.EVO.iniciar_numero(env, DEST)
        old, _ = WA.EVO.reservar(env, cv, old_nonce, "teste legado", consentimento=True)
        env.conn.execute("UPDATE wa_evo_item SET disparada_em=now()-interval '2 days' WHERE id=%s", (old,))
    opts = {"base_url": O.ISSUER, "follow_redirects": False}
    with TestClient(W.app, **opts) as browser, TestClient(W.app, **opts) as api:
        assert browser.post("/login", data={"login": qa.login, "senha": qa.senha}).status_code == 303
        browser.post("/empresa", data={"company_id": str(qa.id)})
        pag = browser.get("/integracoes/mcp/servidor")
        assert browser.post("/integracoes/mcp/servidor/gerar-ferramentas", data={
            "modulo": WA.MODULO, "modo": "todas", "mcp_csrf": _csrf(pag.text)}).status_code == 303
        cliente = api.post(O.PREFIXO + "/register", json={"redirect_uris": [O.RETORNO_CHATGPT]}).json()["client_id"]
        token = _autenticar(browser, api, cliente, True)["access_token"]
        enviar = R.nome_da(WA.MODELO, "write")
        ler = R.nome_da(WA.MODELO, "read")
        assert {enviar, ler} <= _nomes(api, token)
        state = _call(api, token, ler, {"id": str(cv)})
        assert not state["bloqueado"] and state["mensagens"][0]["estado"] == "incerto"
        args = {"id": str(cv), "nonce": str(old_nonce), "corpo": "teste legado", "consentimento": True}
        assert _call(api, token, enviar, args)["estado"] == "incerto"
        _call(api, token, enviar, {**args, "nonce": str(uuid4())}, erro=True)
        assert sends == []
        novo = {**args, "nonce": str(uuid4()), "corpo": "novo teste independente"}
        assert _call(api, token, enviar, novo)["estado"] == "aceito"
        assert _call(api, token, enviar, novo)["estado"] == "aceito"
        assert sends == [(DEST, "novo teste independente")]
        state = _call(api, token, ler, {"id": str(cv)})
        assert not state["bloqueado"]
        messages = {m["corpo"]: m for m in state["mensagens"]}
        assert messages["teste legado"]["estado"] == "incerto"
        assert messages["novo teste independente"]["estado"] == "aceito"
    with db.pooled_env(user_id=qa.user_id, company_id=qa.id, company_ids=[qa.id]) as env:
        assert env.conn.execute("SELECT envio_estado,id_externo,dispatch_token FROM wa_evo_item WHERE id=%s",
                                (old,)).fetchone() == ("incerto", None, None)
