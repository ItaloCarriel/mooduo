"""Registro de ferramentas MCP: contrato revisado, campos, permissão por usuário e escrita direta."""
import json
import re
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_mcp import catalogo as K, conexoes as C, consultas as Q, escrita as E
from mooduo.addons.mooduo_mcp import fotos as F, propostas_lote as P, registro as R
from mooduo.orm.env import AccessError
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W, mcp_web as M
from tests.test_mooduo_mcp import _rpc
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp


def _admin(env):
    return env.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]


def _como_admin(base):
    """O ambiente de teste não tem usuário; a conexão MCP age como o usuário responsável."""
    from mooduo.orm.env import Environment

    env = Environment(base.conn, user_id=_admin(base), company_id=base.company_id, company_ids=[base.company_id],
                      node_id=base.node_id, node_tag=base.node_tag)
    env.apply_db_context()
    return env


def _habilitar(f_id, env, **campos):
    """Marca campos e o usuário admin na ferramenta, como a tela faz."""
    R.salvar(env, f_id, True, 30, {c: (True, o) for c, o in campos.items()}, {_admin(env)})


def test_nomes_do_registro_nao_colidem_com_outras_ferramentas():
    outros = set(Q.TOOLS) | set(E.TOOLS) | set(P.TOOLS) | set(K.NOMES.values()) | {F.NOME}
    assert not outros & set(R.NOMES)
    assert len(R.NOMES) == sum(len(c.operacoes) for c in R.CONTRATOS.values())


def test_sem_permissao_ninguem_usa_e_busca_so_devolve_campos_liberados(make_env):
    with make_env("A") as base:
        env = _como_admin(base)
        assert R.disponiveis_do_usuario(env) == []
        id_ = R.registrar(env, "core.parceiro", "search")
        assert R.ferramenta(env, "mooduo_buscar_parceiros") is None  # nenhum usuário marcado
        nome = "cliente reg " + uuid4().hex
        env["core.parceiro"].create({"company_id": env.company_id, "nome": nome,
                                     "email": "x@exemplo.test", "telefone": "6900000000"})
        f = R.obter(env, id_)
        assert [c for c, (h, _) in f["campos"].items() if h] == ["nome"]  # dados pessoais nascem desligados
        R.salvar(env, id_, True, 30, {"nome": (True, False)}, {_admin(env)})
        f = R.ferramenta(env, "mooduo_buscar_parceiros")
        assert f is not None
        r = R.executar(env, f, {"busca": nome})
        assert r["quantidade"] == 1 and set(r["registros"][0]) == {"id", "nome"}
        with pytest.raises(R.ErroRegistro):
            R.executar(env, f, {"busca": nome, "company_id": "x"})
        with pytest.raises(R.ErroRegistro):
            R.executar(env, f, {"busca": "a%"})
        with pytest.raises(R.ErroRegistro):
            R.executar(env, f, {"limite": 31})
        R.salvar(env, id_, False, 30, {"nome": (True, False)}, {_admin(env)})
        assert R.ferramenta(env, "mooduo_buscar_parceiros") is None  # desativada
        with pytest.raises(AccessError):
            R.executar(env, R.obter(env, id_), {"busca": nome})


def test_criar_e_atualizar_gravam_direto_so_os_campos_liberados(make_env):
    with make_env("A") as base:
        env = _como_admin(base)
        criar = R.registrar(env, "etiqueta.gerencial", "create")
        assert R.disponiveis_do_usuario(env) == []
        _habilitar(criar, env, nome=True)  # cor e ativo seguem desligados
        f = R.ferramenta(env, "mooduo_criar_etiquetas_gerenciais")
        d = R.definicao(f)
        assert d["inputSchema"]["required"] == ["nome"] and set(d["inputSchema"]["properties"]) == {"nome"}
        assert d["inputSchema"]["additionalProperties"] is False and d["annotations"]["readOnlyHint"] is False
        nome = "etq mcp " + uuid4().hex[:8]
        novo = R.executar(env, f, {"nome": "  " + nome + "  "})
        assert novo["criado"] == {"nome": nome}
        assert env["etiqueta.gerencial"].browse([novo["id"]]).nome == nome
        for ruim in ({}, {"nome": ""}, {"nome": "x" * 81}, {"nome": nome, "cor": 3}, {"nome": 5}, {"nome": "a\x00b"}):
            with pytest.raises(R.ErroRegistro):
                R.executar(env, f, ruim)
        with pytest.raises(R.ErroRegistro):
            R.executar(env, f, {"nome": nome})  # etiqueta com o mesmo nome: o banco recusa, a sessão continua usável
        assert env["etiqueta.gerencial"].browse([novo["id"]]).nome == nome
        atualizar = R.registrar(env, "etiqueta.gerencial", "write")
        _habilitar(atualizar, env, cor=False)
        g = R.ferramenta(env, "mooduo_atualizar_etiquetas_gerenciais")
        assert R.executar(env, g, {"id": novo["id"], "cor": 7})["atualizado"] == {"cor": 7}
        assert env["etiqueta.gerencial"].browse([novo["id"]]).cor == 7
        for ruim in ({"id": novo["id"]}, {"id": novo["id"], "cor": 12}, {"id": novo["id"], "cor": True},
                     {"id": novo["id"], "nome": "novo"}, {"id": str(uuid4()), "cor": 1}, {"id": "x", "cor": 1}):
            with pytest.raises(R.ErroRegistro):
                R.executar(env, g, ruim)
        assert [d["name"] for d in map(R.definicao, R.disponiveis_do_usuario(env))] == [
            "mooduo_atualizar_etiquetas_gerenciais", "mooduo_criar_etiquetas_gerenciais"]


def test_campo_obrigatorio_na_criacao_e_registro_duplicado(make_env):
    with make_env("A") as base:
        env = _como_admin(base)
        id_ = R.registrar(env, "etiqueta.gerencial", "create")
        R.salvar(env, id_, True, 30, {"nome": (True, True), "cor": (True, True)}, {_admin(env)})
        f = R.ferramenta(env, "mooduo_criar_etiquetas_gerenciais")
        assert sorted(R.definicao(f)["inputSchema"]["required"]) == ["cor", "nome"]
        with pytest.raises(R.ErroRegistro):
            R.executar(env, f, {"nome": "so nome " + uuid4().hex[:6]})
        with pytest.raises(R.ErroRegistro):
            R.registrar(env, "etiqueta.gerencial", "create")
        assert R.registrar(env, "fin.movimento", "create")  # modelo instalado também pode ser registrado
        with pytest.raises(R.ErroRegistro):
            R.registrar(env, "modelo.inexistente", "create")
        with pytest.raises(R.ErroRegistro):
            R.salvar(env, id_, True, 30, {}, {uuid4()})  # usuário que não é da empresa
        with pytest.raises(R.ErroRegistro):
            R.salvar(env, id_, True, 0, {}, set())
        assert R.remover(env, id_) and not R.remover(env, id_)


def test_mcp_http_lista_e_executa_ferramenta_registrada(make_env, monkeypatch):
    garantir_modulo_mcp()
    monkeypatch.setattr(M, "_JANELAS", {})
    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    nome = "etq http " + uuid4().hex[:8]
    with make_env("A", rollback=False) as a:
        cid = a.company_id
        antes = a.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                               (cid, C.MODULO)).fetchone()
        a.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=EXCLUDED.ativo""", (cid, C.MODULO))
        token = C.emitir(a, "Registro sintético", _admin(a), 7, registro=True)
        token_sem = C.emitir(a, "Registro sem opção", _admin(a), 7)
        chaves = [r[0] for r in a.conn.execute(
            "SELECT id FROM mcp_conexao WHERE company_id=%s AND nome LIKE 'Registro s%%'", (cid,)).fetchall()]
    segmentos.limpar_cache()
    try:
        with TestClient(W.app) as cliente:
            assert "mooduo_criar_etiquetas_gerenciais" not in {
                t["name"] for t in _rpc(cliente, token, "tools/list").json()["result"]["tools"]}
            painel = TestClient(W.app)
            painel.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            painel.post("/empresa", data={"company_id": str(cid)})
            pagina = painel.get("/integracoes/mcp/ferramentas")
            assert pagina.status_code == 200 and "Registrar ferramenta" in pagina.text
            csrf = re.search(r'name="mcp_csrf" value="([^"]+)"', pagina.text)[1]
            assert painel.post("/integracoes/mcp/ferramentas/registrar",
                               data={"modelo": "etiqueta.gerencial", "operacao": "create"}).status_code == 403
            r = painel.post("/integracoes/mcp/ferramentas/registrar", follow_redirects=False,
                            data={"modelo": "etiqueta.gerencial", "operacao": "create", "mcp_csrf": csrf})
            assert r.status_code == 303
            detalhe_url = r.headers["location"]
            detalhe = painel.get(detalhe_url)
            assert detalhe.status_code == 200 and "grava direto" in detalhe.text
            uid = _admin_id(make_env)
            # ainda sem campos nem usuários: a ferramenta não aparece
            assert "mooduo_criar_etiquetas_gerenciais" not in {
                t["name"] for t in _rpc(cliente, token, "tools/list").json()["result"]["tools"]}
            salvo = painel.post(detalhe_url + "/salvar", follow_redirects=False,
                                data={"mcp_csrf": csrf, "ativa": "1", "limite_max": "30",
                                      "campo_nome": "1", "obrig_nome": "1", "usuario": str(uid)})
            assert salvo.status_code == 303
            tools = {t["name"]: t for t in _rpc(cliente, token, "tools/list").json()["result"]["tools"]}
            assert tools["mooduo_criar_etiquetas_gerenciais"]["inputSchema"]["required"] == ["nome"]
            resposta = _rpc(cliente, token, "tools/call", {"name": "mooduo_criar_etiquetas_gerenciais",
                                                           "arguments": {"nome": nome}}).json()
            criado = json.loads(resposta["result"]["content"][0]["text"])
            assert criado["criado"] == {"nome": nome}
            invalida = _rpc(cliente, token, "tools/call", {"name": "mooduo_criar_etiquetas_gerenciais",
                                                           "arguments": {"nome": nome, "cor": 1}}).json()
            assert invalida["error"]["code"] == -32602 and "não liberado" in invalida["error"]["message"]
            # chave emitida sem a opção de ferramentas registradas não enxerga nem executa a ferramenta
            assert "mooduo_criar_etiquetas_gerenciais" not in {
                t["name"] for t in _rpc(cliente, token_sem, "tools/list").json()["result"]["tools"]}
            assert _rpc(cliente, token_sem, "tools/call", {"name": "mooduo_criar_etiquetas_gerenciais",
                        "arguments": {"nome": nome + "3"}}).json()["error"]["code"] == -32602
            assert painel.get("/integracoes/mcp/conhecimento").status_code == 200
            auditoria = painel.get("/integracoes/mcp/requisicoes")
            assert "mooduo_criar_etiquetas_gerenciais" in auditoria.text
            painel.post(detalhe_url + "/salvar", follow_redirects=False,
                        data={"mcp_csrf": csrf, "ativa": "1", "limite_max": "30", "campo_nome": "1"})
            sem_usuario = _rpc(cliente, token, "tools/call", {"name": "mooduo_criar_etiquetas_gerenciais",
                                                              "arguments": {"nome": nome + "2"}}).json()
            assert sem_usuario["error"]["code"] == -32602
            assert "mooduo_criar_etiquetas_gerenciais" not in {
                t["name"] for t in _rpc(cliente, token, "tools/list").json()["result"]["tools"]}
    finally:
        with make_env("A", rollback=False) as a:
            a.conn.execute("DELETE FROM mcp_ferramenta WHERE company_id=%s", (cid,))
            a.conn.execute("DELETE FROM etiqueta_gerencial WHERE company_id=%s AND nome LIKE 'etq http %%'", (cid,))
            a.conn.execute("DELETE FROM mcp_conexao WHERE company_id=%s AND id = ANY(%s)", (cid, chaves))
            if antes is None:
                a.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s", (cid, C.MODULO))
            else:
                a.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                               (antes[0], cid, C.MODULO))


def _admin_id(make_env):
    with make_env("A") as a:
        return _admin(a)


def test_conhecimento_compartilhado_busca_grava_e_isola_empresas(make_env):
    from mooduo.orm.env import Environment

    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        outra = next(c for c in base.company_ids if c != base.company_id)
        env = Environment(base.conn, user_id=_admin(base), company_id=base.company_id,
                          company_ids=[base.company_id, outra], node_id=base.node_id, node_tag=base.node_tag)
        env.apply_db_context()
        base.conn.execute("""INSERT INTO mcp_conhecimento(id,company_id,categoria,titulo,conteudo)
            VALUES (%s,%s,'other','segredo da outra empresa','vazamento-xyz')""", (uuid4(), outra))
        buscar = R.registrar(env, "mcp.conhecimento", "search")
        criar = R.registrar(env, "mcp.conhecimento", "create")
        atualizar = R.registrar(env, "mcp.conhecimento", "write")
        R.salvar(env, buscar, True, 20, {c: (True, False) for c in ("titulo", "conteudo", "categoria")}, {_admin(env)})
        R.salvar(env, criar, True, 30, {"titulo": (True, True), "conteudo": (True, True)}, {_admin(env)})
        R.salvar(env, atualizar, True, 30, {"conteudo": (True, False), "categoria": (True, False)}, {_admin(env)})
        nomes = {f["nome"]: f for f in R.disponiveis_do_usuario(env)}
        assert set(nomes) == {"mooduo_buscar_conhecimento", "mooduo_criar_conhecimento",
                              "mooduo_atualizar_conhecimento"}
        esquema = R.definicao(nomes["mooduo_buscar_conhecimento"])["inputSchema"]["properties"]
        assert esquema["categoria"]["enum"] == list(R.CONH.CATEGORIAS)
        assert "credenciais" in R.definicao(nomes["mooduo_criar_conhecimento"])["description"]
        marca = "regra-" + uuid4().hex[:8]
        novo = R.executar(env, nomes["mooduo_criar_conhecimento"],
                          {"titulo": "Prazo de entrega " + marca, "conteudo": "Linha 1\n\n  Linha 2  \tfim"})
        assert novo["criado"]["categoria"] == "other" and novo["criado"]["conteudo"] == "Linha 1\n\n  Linha 2  \tfim"
        achados = R.executar(env, nomes["mooduo_buscar_conhecimento"], {"busca": marca.upper()})
        assert achados["quantidade"] == 1 and "dado de referência" in achados["aviso"]
        assert achados["registros"][0]["id"] == novo["id"] and achados["registros"][0]["categoria"] == "other"
        assert R.executar(env, nomes["mooduo_buscar_conhecimento"], {"busca": "vazamento-xyz"})["quantidade"] == 0
        tudo = R.executar(env, nomes["mooduo_buscar_conhecimento"], {})
        assert all(r["titulo"] != "segredo da outra empresa" for r in tudo["registros"])
        R.executar(env, nomes["mooduo_atualizar_conhecimento"],
                   {"id": novo["id"], "categoria": "procedure", "conteudo": "Nova versão"})
        por_categoria = R.executar(env, nomes["mooduo_buscar_conhecimento"], {"categoria": "procedure", "busca": marca})
        assert por_categoria["registros"][0]["conteudo"] == "Nova versão"
        for ruim in ({}, {"titulo": "ab", "conteudo": "x"}, {"titulo": "Título ok", "conteudo": ""},
                     {"titulo": "Título ok", "conteudo": "x", "categoria": "other"},
                     {"titulo": "Título ok", "conteudo": "x" * 4001}, {"titulo": "Título ok", "conteudo": "a\x00b"}):
            with pytest.raises(R.ErroRegistro):
                R.executar(env, nomes["mooduo_criar_conhecimento"], ruim)
        for ruim in ({"id": novo["id"]}, {"id": novo["id"], "categoria": "nada"}, {"id": str(uuid4()), "conteudo": "x"},
                     {"id": novo["id"], "titulo": "fora do liberado"}):
            with pytest.raises(R.ErroRegistro):
                R.executar(env, nomes["mooduo_atualizar_conhecimento"], ruim)
        with pytest.raises(R.ErroRegistro):
            R.executar(env, nomes["mooduo_buscar_conhecimento"], {"categoria": "nada"})
        assert any(str(linha[0]) == novo["id"] for linha in R.CONH.listar(env))
        assert R.CONH.arquivar(env, UUID(novo["id"])) and not R.CONH.arquivar(env, UUID(novo["id"]))
        assert R.executar(env, nomes["mooduo_buscar_conhecimento"], {"busca": marca})["quantidade"] == 0


def test_gerar_todas_em_clientes_registra_ferramentas_de_escrita_direta(make_env, monkeypatch):
    garantir_modulo_mcp()
    monkeypatch.setattr(M, "_JANELAS", {})
    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    nome = "cliente gerado " + uuid4().hex[:8]
    with make_env("A", rollback=False) as a:
        cid = a.company_id
        antes = a.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                               (cid, C.MODULO)).fetchone()
        a.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=EXCLUDED.ativo""", (cid, C.MODULO))
        token = C.emitir(a, "Gerar clientes sintético", _admin(a), 7, registro=True)
        chaves = [r[0] for r in a.conn.execute(
            "SELECT id FROM mcp_conexao WHERE company_id=%s AND nome LIKE 'Gerar clientes%%'", (cid,)).fetchall()]
    segmentos.limpar_cache()
    esperadas = {"mooduo_buscar_parceiros", "mooduo_ler_parceiros", "mooduo_criar_parceiros",
                 "mooduo_atualizar_parceiros"}
    try:
        with TestClient(W.app) as cliente:
            painel = TestClient(W.app)
            painel.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            painel.post("/empresa", data={"company_id": str(cid)})
            pagina = painel.get("/integracoes/mcp/servidor")
            csrf = re.search(r'name="mcp_csrf" value="([^"]+)"', pagina.text)[1]
            dados = {"modulo": "mooduo_clientes", "modo": "todas", "mcp_csrf": csrf}
            assert painel.post("/integracoes/mcp/servidor/gerar-ferramentas", data=dados,
                               follow_redirects=False).status_code == 303
            tools = {t["name"]: t for t in _rpc(cliente, token, "tools/list").json()["result"]["tools"]}
            assert esperadas <= set(tools)
            props = tools["mooduo_criar_parceiros"]["inputSchema"]
            assert props["required"] == ["nome"] and set(props["properties"]) == {"nome"}  # e-mail e telefone ficam fora
            resposta = _rpc(cliente, token, "tools/call", {"name": "mooduo_criar_parceiros",
                                                           "arguments": {"nome": nome}}).json()
            criado = json.loads(resposta["result"]["content"][0]["text"])
            achado = _rpc(cliente, token, "tools/call", {"name": "mooduo_buscar_parceiros",
                                                         "arguments": {"busca": nome}}).json()
            assert json.loads(achado["result"]["content"][0]["text"])["registros"][0]["id"] == criado["id"]
            fora = _rpc(cliente, token, "tools/call", {"name": "mooduo_criar_parceiros",
                                                       "arguments": {"nome": nome, "email": "x@y.test"}}).json()
            assert fora["error"]["code"] == -32602
            # repetir não duplica nem desfaz o que o administrador ajustou
            assert painel.post("/integracoes/mcp/servidor/gerar-ferramentas", data=dados,
                               follow_redirects=False).status_code == 303
            with make_env("A") as a:
                total = a.conn.execute("SELECT count(*) FROM mcp_ferramenta WHERE company_id=%s AND modelo='core.parceiro'",
                                       (cid,)).fetchone()[0]
            assert total == 4
    finally:
        with make_env("A", rollback=False) as a:
            a.conn.execute("DELETE FROM mcp_ferramenta WHERE company_id=%s", (cid,))
            a.conn.execute("DELETE FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo='mooduo_clientes'", (cid,))
            a.conn.execute("DELETE FROM core_parceiro WHERE company_id=%s AND nome=%s", (cid, nome))
            a.conn.execute("DELETE FROM mcp_conexao WHERE company_id=%s AND id = ANY(%s)", (cid, chaves))
            if antes is None:
                a.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s", (cid, C.MODULO))
            else:
                a.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                               (antes[0], cid, C.MODULO))


def test_conexao_oauth_com_todos_os_escopos_recebe_ferramentas_registradas(make_env):
    from mooduo.web import mcp_oauth as O

    with make_env("A") as base:
        env = _como_admin(base)
        leitura = R.registrar(env, "core.parceiro", "search")
        criar = R.registrar(env, "core.parceiro", "create")
        _habilitar(leitura, env, nome=True)
        _habilitar(criar, env, nome=True)
        todos = O._snapshot(env, set(O.ESCOPOS_PUBLICOS), True)
        assert "mooduo_buscar_parceiros" in todos["reg_leitura"] and "mooduo_criar_parceiros" in todos["reg_escrita"]
        _, _, nomes, concedidas = O._concessao(todos, set(O.ESCOPOS_PUBLICOS), True)
        assert {"mooduo_buscar_parceiros", "mooduo_criar_parceiros", "buscar_produtos"} <= set(nomes)
        assert O.LEITURA in concedidas and O.ESCRITA in concedidas
        so_leitura = O._concessao(todos, set(O.ESCOPOS_PUBLICOS), False)[2]
        assert "mooduo_buscar_parceiros" in so_leitura and "mooduo_criar_parceiros" not in so_leitura
        antigo = O._snapshot(env, {O.ESCOPO}, True)  # cliente que só pede produtos.ler continua sem as novas
        assert antigo["reg_leitura"] == [] and antigo["reg_escrita"] == []
