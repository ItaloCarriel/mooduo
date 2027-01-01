"""Fronteiras de importação e MCP dos registros de caixa em revisão."""
from uuid import UUID

from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_mcp import conexoes as C, registro as R
from mooduo.addons.mooduo_pos_base import caixa as CX
from mooduo.orm import AccessError
from mooduo.orm.caixa_registro_lab import MENSAGEM, MODELOS
from mooduo.web import app as W, io_dados as IO, mcp_oauth as O, mcp_web as M, records
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_caixa_controle import _caixa, _forma
from tests.test_mcp_chat_http import _autenticar, _call, _csrf, _nomes
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp


def _semente(qa):
    with env_commit(qa.id) as env:
        forma = _forma(env, "dinheiro", "Dinheiro")
        novo = _caixa(env, "outros")
        sessao = CX.abrir(env, _caixa(env, "outros").id, "100")
        fechada = CX.abrir(env, _caixa(env, "outros").id, "0")
        CX.fechar_sessao(env, fechada.id, {forma.id: "0"})
        dados = dict(forma=forma.id, novo=novo.id, sessao=sessao.id, fechada=fechada.id)
    with _admin() as adm:
        dados["movimento"] = adm.execute("SELECT id FROM fin_movimento_caixa WHERE sessao_id=%s",
                                        (dados["sessao"],)).fetchone()[0]
        dados["conferencia"] = adm.execute("SELECT id FROM fin_sessao_forma WHERE sessao_id=%s",
                                          (dados["fechada"],)).fetchone()[0]
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Usuário'
            ON CONFLICT DO NOTHING""", (qa.user_id,))
    return dados


def _snapshot(cid):
    with _admin() as adm:
        return tuple(adm.execute(f"SELECT * FROM {t} WHERE company_id=%s ORDER BY id", (cid,)).fetchall()
                     for t in ("fin_sessao_caixa", "fin_movimento_caixa", "fin_sessao_forma",
                               "fin_movimento"))


def _linhas(d):
    return {
        "fin.sessao_caixa": (d["sessao"], {"caixa_id": str(d["novo"]), "fundo_troco": "20"},
                            "fundo_troco", "33"),
        "fin.movimento_caixa": (d["movimento"], {"sessao_id": str(d["sessao"]), "tipo": "suprimento",
                                                "forma_id": str(d["forma"]), "valor": "30",
                                                "motivo": "Reforço sintético"}, "valor", "1"),
        "fin.sessao_forma": (d["conferencia"], {"sessao_id": str(d["sessao"]),
                                               "forma_id": str(d["forma"]), "valor_sistema": "0",
                                               "valor_contado": "50"}, "valor_contado", "5"),
    }


def test_importador_servico_caixa_recusa_linhas_e_nao_expoe_rota(web_qa, monkeypatch):
    qa = web_qa.empresa
    d = _semente(qa)
    antes = _snapshot(qa.id)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    rejeicoes = []
    mensagem_original = IO._mensagem

    def registrar_rejeicao(exc, cls):
        rejeicoes.append((cls._name, type(exc), str(exc)))
        return mensagem_original(exc, cls)

    monkeypatch.setattr(IO, "_mensagem", registrar_rejeicao)
    with db.pooled_env(user_id=qa.user_id, company_id=qa.id, company_ids=[qa.id]) as env:
        for modelo, (rid, vals, campo, valor) in _linhas(d).items():
            assert modelo not in records.CONFIG
            assert web_qa.get("/x/" + modelo + "/importar", follow_redirects=False).status_code == 404
            campos = ["id", *vals]
            linha_nova = ["", *vals.values()]
            # A atualização usa apenas o campo de valor; não muda os vínculos.
            res = IO.importar_linhas(env, modelo, campos, [linha_nova], campos)
            assert res["criados"] == res["atualizados"] == 0 and len(res["erros"]) == 1, res
            assert rejeicoes[-1] == (modelo, AccessError, MENSAGEM), rejeicoes
            res = IO.importar_linhas(env, modelo, ["id", campo], [[str(rid), valor]], ["id", campo])
            assert res["criados"] == res["atualizados"] == 0 and len(res["erros"]) == 1, res
            assert rejeicoes[-1] == (modelo, AccessError, MENSAGEM), rejeicoes
            assert env[modelo].browse([UUID(str(rid))])
    assert len(rejeicoes) == 6
    assert _snapshot(qa.id) == antes


def test_mcp_caixa_somente_leitura_no_lab_com_token_anterior(empresa_isolada, monkeypatch):  # noqa: F811
    garantir_modulo_mcp()
    qa = empresa_isolada
    d = _semente(qa)
    with _admin() as adm:
        adm.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (qa.user_id,))
    with env_commit(qa.id) as env:
        for modulo in (C.MODULO, "mooduo_pos_base"):
            env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
                ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (qa.id, modulo))
    monkeypatch.setattr(M, "_JANELAS", {})
    opts = {"base_url": O.ISSUER, "follow_redirects": False}
    base = "/integracoes/mcp/ferramentas"
    with TestClient(W.app, **opts) as browser, TestClient(W.app, **opts) as api:
        assert browser.post("/login", data={"login": qa.login, "senha": qa.senha}).status_code == 303
        browser.post("/empresa", data={"company_id": str(qa.id)})
        pagina = browser.get(base)
        assert pagina.status_code == 200
        antigos, leituras, detalhes = set(), set(), {}
        for modelo, (rid, vals, campo, valor) in _linhas(d).items():
            for op in ("read", "write"):
                assert f'value="{modelo}|{op}"' in pagina.text
                r = browser.post(base + "/registrar", data={
                    "modelo": modelo, "operacao": op, "mcp_csrf": _csrf(pagina.text)})
                assert r.status_code == 303, r.text
                url = r.headers["location"]
                detalhe = browser.get(url)
                assert detalhe.status_code == 200
                r = browser.post(url + "/salvar", data={
                    "mcp_csrf": _csrf(detalhe.text), "ativa": "1", "limite_max": "30",
                    "usuario": str(qa.user_id), "campo_" + campo: "1"})
                assert r.status_code == 303, r.text
                nome = R.nome_da(modelo, op)
                if op == "read":
                    leituras.add(nome)
                else:
                    antigos.add(nome)
                    detalhes[modelo] = url
        cliente = api.post(O.PREFIXO + "/register", json={"redirect_uris": [O.RETORNO_CHATGPT]}).json()["client_id"]
        token = _autenticar(browser, api, cliente, True)["access_token"]
        assert antigos | leituras <= _nomes(api, token)
        antes = _snapshot(qa.id)
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        pag_lab = browser.get(base)
        for modelo in MODELOS:
            assert f'value="{modelo}|create"' not in pag_lab.text
        assert not antigos & _nomes(api, token)
        assert leituras <= _nomes(api, token)
        for modelo, (rid, vals, campo, valor) in _linhas(d).items():
            # Ferramenta previamente concedida continua registrada, mas não executável.
            _call(api, token, R.nome_da(modelo, "write"), {"id": str(rid), campo: valor}, erro=True)
            rec = _call(api, token, R.nome_da(modelo, "read"), {"id": str(rid)})["registros"]
            assert len(rec) == 1 and rec[0]["id"] == str(rid) and campo in rec[0]
            reg = browser.post(base + "/registrar", data={
                "modelo": modelo, "operacao": "create", "mcp_csrf": _csrf(pag_lab.text)})
            assert reg.status_code == 400 and "revisão de permissões" in reg.text
            detalhe = browser.get(detalhes[modelo])
            r = browser.post(detalhes[modelo] + "/salvar", data={
                "mcp_csrf": _csrf(detalhe.text), "ativa": "1", "limite_max": "30",
                "usuario": str(qa.user_id), "campo_" + campo: "1"})
            assert r.status_code == 400 and "revisão de permissões" in r.text
        novo = _autenticar(browser, api, cliente, False)["access_token"]
        assert leituras <= _nomes(api, novo) and not antigos & _nomes(api, novo)
        assert _snapshot(qa.id) == antes
