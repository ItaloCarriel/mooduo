"""Exercita Gerar ferramentas, OAuth e /mcp em banco PostgreSQL descartável."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_mcp import cadastros_mcp as CAD, catalogo as K, conexoes as C, registro as R
from mooduo.config import settings
from mooduo.modules.installer import instalar_modulo
from mooduo.orm import AccessError, Filter
from mooduo.web import app as W
from mooduo.web import mcp_oauth as O, mcp_web as M
from tests.msg_helpers import como
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401
from tests.test_mcp_chat_http import _autenticar, _call, _csrf, _nomes, _rpc
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp


def _instalar():
    garantir_modulo_mcp()
    with db.init_pool().connection() as conn:
        for m in sorted(CAD.MODULOS):
            instalar_modulo(conn, settings.addons_path, m)


def _estado(env):
    for m in {C.MODULO, *CAD.MODULOS}:
        env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (env.company_id, m))


def test_gerador_oauth_e_operacoes_cadastros(empresa_isolada, monkeypatch):  # noqa: F811
    _instalar()
    monkeypatch.setattr(M, "_JANELAS", {})
    qa = empresa_isolada
    with _admin() as conn:
        conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (qa.user_id,))
    with env_commit(qa.id) as sys:
        _estado(sys)
        env = como(sys, qa.user_id)
        antiga = C.emitir(env, "QA manual", qa.user_id, 7, registro=True)
    ops = {"base_url": O.ISSUER, "follow_redirects": False}
    with TestClient(W.app, **ops) as navegador, TestClient(W.app, **ops) as api:
        assert navegador.post("/login", data={"login": qa.login, "senha": qa.senha}).status_code == 303
        navegador.post("/empresa", data={"company_id": str(qa.id)})
        pg = navegador.get("/integracoes/mcp/servidor")
        assert pg.status_code == 200
        for m in sorted(CAD.MODULOS):
            assert 'value="' + m + '"' in pg.text
            assert navegador.post("/integracoes/mcp/servidor/gerar-ferramentas",
                                  data={"modulo":m, "modo":"leitura", "mcp_csrf":_csrf(pg.text)}).status_code == 303
        cliente = api.post(O.PREFIXO + "/register", json={"redirect_uris": [O.RETORNO_CHATGPT]}).json()["client_id"]
        leitura = _autenticar(navegador, api, cliente, False)["access_token"]
        nomes = {R.nome_da(m, op) for m in CAD.MODELOS for op in ("search", "read")}
        escritas = {R.nome_da(m, op) for m in CAD.MODELOS for op in ("create", "write")}
        assert nomes <= _nomes(api, leitura)
        assert not (escritas & _nomes(api, leitura))
        assert not ((nomes | escritas) & _nomes(api, antiga))
        for m in sorted(CAD.MODULOS):
            assert navegador.post("/integracoes/mcp/servidor/gerar-ferramentas",
                                  data={"modulo":m, "modo":"todas", "mcp_csrf":_csrf(pg.text)}).status_code == 303
        assert not (escritas & _nomes(api, leitura))
        token = _autenticar(navegador, api, cliente, True)["access_token"]
        assert nomes | escritas <= _nomes(api, token)
        ids = {}
        for m in CAD.MODELOS:
            criar, buscar, ler, editar = [R.nome_da(m, o) for o in ("create", "search", "read", "write")]
            vals = {"nome": "Cadastro QA " + uuid4().hex}
            if m in ("catalogo.categoria", "rest.area"):
                vals["sequencia"] = 7
            if m == "msg.atividade_tipo":
                vals.update(prazo_qtd=2, prazo_unidade="dias_uteis")
            novo = _call(api, token, criar, vals)
            ids[m] = novo["id"]
            assert _call(api, token, ler, {"id": novo["id"]})["registros"][0]["nome"] == vals["nome"]
            assert _call(api, token, buscar, {"busca": vals["nome"]})["quantidade"] == 1
            _call(api, token, criar, vals, erro=True)  # reenvio não duplica cadastro
            _call(api, token, criar, {**vals, "company_id": str(uuid4())}, erro=True)
            _call(api, token, editar, {"id": novo["id"], "preco": 99}, erro=True)
            _call(api, token, editar, {"id": str(uuid4()), "nome": "Outro"}, erro=True)
            _call(api, token, editar, {"id": novo["id"], "nome": vals["nome"] + " alterado"})
            assert _call(api, token, ler, {"id": novo["id"]})["registros"][0]["nome"].endswith(" alterado")
            assert _call(api, token, ler, {"id": str(uuid4())})["quantidade"] == 0
        # Revogar campos e retirar o módulo invalidam imediatamente o consentimento anterior.
        with env_commit(qa.id) as sys:
            env = como(sys, qa.user_id)
            modelo = "catalogo.marca"
            f = R.ferramenta(env, R.nome_da(modelo, "search"))
            R.salvar(env, f["id"], True, 30, {}, {qa.user_id})
            K.gerar(env, "mooduo_pos_restaurant", "leitura")
        assert R.nome_da("catalogo.marca", "search") not in _nomes(api, token)
        assert R.nome_da("rest.area", "create") not in _nomes(api, token)
        _call(api, token, R.nome_da("rest.area", "write"),
              {"id": ids["rest.area"], "nome":"Não pode"}, erro=True)
        assert api.post(O.PREFIXO+"/revoke", data={"client_id":cliente, "token":token}).status_code == 200
        assert _rpc(api, token, "tools/list").status_code == 401


def test_cadastros_nao_alteram_compartilhados_nem_outras_empresas(make_env):
    _instalar()
    with make_env("A", allowed="AB") as base:
        _estado(base)
        uid = base.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        env = como(base, uid)
        outra = next(cid for cid in env.company_ids if cid != env.company_id)
        modelo = "catalogo.marca"
        fora = env[modelo].create({"company_id": outra, "nome": "Marca externa QA " + uuid4().hex})
        global_ = env[modelo].create({"company_id": None, "nome": "Marca padrão QA " + uuid4().hex})
        K.gerar(env, CAD.MODELOS[modelo], "todas")
        R.gerar_modulo(env, CAD.MODELOS[modelo])
        ler = R.ferramenta(env, R.nome_da(modelo, "read"))
        editar = R.ferramenta(env, R.nome_da(modelo, "write"))
        assert ler and editar
        for cid in (fora.id, global_.id):
            assert R.executar(env, ler, {"id": str(cid)})["quantidade"] == 0
            with pytest.raises(R.ErroRegistro):
                R.executar(env, editar, {"id": str(cid), "nome": "Alteração proibida"})
        assert env[modelo].search(Filter.eq("id", fora.id)).nome == fora.nome
        R.salvar(env, editar["id"], True, 30, {"nome":(True,False)}, set())
        with pytest.raises(AccessError):
            R.executar(env, R.obter(env, editar["id"]), {"id":str(fora.id), "nome":"Sem permissão"})
