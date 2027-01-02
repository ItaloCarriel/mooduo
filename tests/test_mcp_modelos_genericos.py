"""Ferramentas por metadados: escopo de empresa, contrato e autorização."""
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_mcp import modelos_genericos as G, registro as R
from mooduo.orm.env import Environment
from mooduo.orm.registry import registry
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp


def _admin(env):
    uid = env.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    e = Environment(env.conn, user_id=uid, company_id=env.company_id, company_ids=env.company_ids,
                    node_id=env.node_id, node_tag=env.node_tag)
    e.apply_db_context()
    return e


def _f(env, modelo, op, campos):
    contrato = R.contratos_disponiveis(env)[modelo]
    return {"modelo": modelo, "operacao": op, "contrato": contrato, "nome": R.nome_da(modelo, op),
            "ativa": True, "usuarios": {env.user_id}, "limite_max": 30,
            "campos": {n: (n in campos, False) for n in contrato.campos}}


def test_modelos_instalados_incluem_cadastros_pais_e_globais(make_env):
    garantir_modulo_mcp()
    with make_env("A") as base:
        env = _admin(base)
        c = R.contratos_disponiveis(env)
        assert len(set(c).intersection(registry)) >= 159
        assert all(nome in c for nome in G.PAIS if nome in registry)
        for nome in ("core.produto", "clientes.referencia_comercial", "acesso.grupo", "core.company"):
            assert nome in c and nome in registry
        assert c["core.produto"].generico and c["clientes.referencia_comercial"].generico
        assert c["acesso.grupo"].operacoes == ("search", "read")
        assert "password_hash" not in c["core.user"].campos
        assert "senha" not in c["clientes.pessoa_senha"].campos
        assert "value" not in c["settings.value"].campos
        assert c["fin.movimento"].campos["estado"].somente_leitura


def test_ferramenta_de_linha_respeita_empresa_do_pai(make_env, companies):
    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        env = _admin(base)
        a = env["core.parceiro"].create({"nome": "Pai A"})
        outro = env.with_company(companies["B"])["core.parceiro"].create({"nome": "Pai B"})
        modelo = "clientes.referencia_comercial"
        criar = _f(env, modelo, "create", {"pessoa_id", "nome"})
        resultado = R.executar(env, criar, {"pessoa_id": str(a.id), "nome": "Referência A"})
        ler = _f(env, modelo, "read", {"nome"})
        assert R.executar(env, ler, {"id": resultado["id"]})["registros"][0]["nome"] == "Referência A"
        with pytest.raises(ValueError, match="nesta empresa"):
            R.executar(env, criar, {"pessoa_id": str(outro.id), "nome": "Referência B"})
        linha_b = env.with_company(companies["B"])[modelo].create({"pessoa_id": outro.id, "nome": "Segredo B"})
        assert R.executar(env, ler, {"id": str(linha_b.id)})["quantidade"] == 0
        editar = _f(env, modelo, "write", {"nome"})
        with pytest.raises(ValueError, match="não encontrado"):
            R.executar(env, editar, {"id": str(linha_b.id), "nome": "Alterado"})


def test_contrato_dinamico_exige_consentimento_exato(make_env):
    garantir_modulo_mcp()
    with make_env("A") as base:
        env = _admin(base)
        modelo = "estoque.ponto"
        fid = R.registrar(env, modelo, "create")
        R.salvar(env, fid, True, 30, {"nome": (True, True)}, {env.user_id})
        f = R.obter(env, fid)
        assert not R.autorizada_conexao(env, f, uuid4())
        versao = R.versao_protegida(env, f)
        assert versao == R.versao_protegida(env, f)
        schema = R.definicao(f)
        assert schema["inputSchema"]["required"] == ["nome"]
        assert "company_id" not in schema["inputSchema"]["properties"]


def test_referencia_de_outra_empresa_e_recusada(make_env, companies):
    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        env = _admin(base)
        b = env.with_company(companies["B"])["core.parceiro"].create({"nome": "Cliente B"})
        with pytest.raises(ValueError, match="nesta empresa"):
            G.validar_relacoes(env, "clientes.referencia_comercial", {"pessoa_id": b.id})


def test_lab_produto_generico_respeita_projecao_e_revogacao(make_env, companies, monkeypatch):
    from decimal import Decimal

    from mooduo.orm import operacoes as O
    from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM

    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        uid = base["core.user"].create({"nome": "Consulta MCP QA", "login": "lab.mcp.generico." + uuid4().hex,
                                         "company_id": base.company_id, "company_ids": [companies["A"], companies["B"]],
                                         "nova_senha": "descartavel-qa-27"}).id
        sku = "QA-GEN-" + uuid4().hex
        p = base["core.produto"].create({"sku": sku, "nome": sku, "preco_base": 30,
                                         "valor_compra": 20, "observacao": "Não revisado"})
        outro = base.with_company(companies["B"])["core.produto"].create(
            {"sku": sku + "-B", "nome": sku + "-B", "preco_base": 80, "valor_compra": 40})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(base.conn)
        e = Environment(base.conn, user_id=uid, company_id=companies["A"], company_ids=[companies["A"], companies["B"]],
                        node_id=base.node_id, node_tag=base.node_tag)
        e.apply_db_context()
        campos = {"nome", "preco_base", "valor_compra", "margem_varejo", "observacao"}
        ler = _f(e, "core.produto", "read", campos)
        buscar = _f(e, "core.produto", "search", campos)

        def conferir(custo=False, margem=False):
            linha = R.executar(e, ler, {"id": str(p.id)})["registros"][0]
            assert linha == R.executar(e, buscar, {"busca": sku})["registros"][0]
            assert linha["nome"] == sku and Decimal(linha["preco_base"]) == 30
            assert "observacao" not in linha
            assert ("valor_compra" in linha) == custo
            assert ("margem_varejo" in linha) == margem
            if custo:
                assert Decimal(linha["valor_compra"]) == 20
            if margem:
                assert Decimal(linha["margem_varejo"]) == 50
            assert R.executar(e, ler, {"id": str(outro.id)})["quantidade"] == 0

        conferir()
        for direito in (VER_MARGEM, VER_CUSTO):
            base.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gids[direito]))
            conferir(custo=direito == VER_CUSTO, margem=direito == VER_CUSTO)
        base.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[VER_CUSTO]))
        conferir()


@pytest.mark.parametrize("op", ["read", "search"])
@pytest.mark.parametrize("modelo", sorted(G._PROJECOES_LAB))
def test_generic_serializa_apenas_campos_da_projecao(monkeypatch, op, modelo):
    from types import SimpleNamespace

    from mooduo.orm import Filter

    pid = uuid4()
    atual = {"id": pid, "nome": "Produto QA", "preco_base": None}
    item = SimpleNamespace(id=pid, nome="Produto QA", preco_base=None, valor_compra=20,
                           read=lambda: [dict(atual)])
    registros = SimpleNamespace(search=lambda *args, **kwargs: [item],
                               _fields={n: SimpleNamespace(ttype="char") for n in
                                        ("nome", "preco_base", "valor_compra")})
    env = {modelo: registros}

    class Env(dict):
        conn = object()

    env = Env(env)
    contrato = SimpleNamespace(busca="nome")
    f = {"modelo": modelo, "operacao": op, "contrato": contrato,
         "limite_max": 30}
    args = {"id": str(pid)} if op == "read" else {"busca": "Produto"}
    habilitados = ["nome", "preco_base", "valor_compra"]
    monkeypatch.setattr(G, "filtro", lambda *_: Filter.TRUE)
    monkeypatch.setattr(G.O, "modo_lab", lambda _: True)
    esperado = {"id": str(pid), "nome": "Produto QA", "preco_base": None}
    assert G.executar(env, f, args, habilitados) == {"registros": [esperado], "quantidade": 1}
    atual["valor_compra"] = 20
    assert G.executar(env, f, args, habilitados)["registros"] == [{**esperado, "valor_compra": 20}]
    atual.pop("valor_compra")
    assert G.executar(env, f, args, habilitados)["registros"] == [esperado]
    item.read = lambda: []
    assert G.executar(env, f, args, habilitados) == {"registros": [], "quantidade": 0}
    item.read = lambda: [{"id": uuid4(), "valor_compra": 99}]
    assert G.executar(env, f, args, habilitados) == {"registros": [], "quantidade": 0}
    monkeypatch.setattr(G.O, "modo_lab", lambda _: False)
    assert G.executar(env, f, args, habilitados)["registros"] == [{**esperado, "valor_compra": 20}]


def test_lab_documentos_genericos_projetam_economia_e_revalidam_grupos(make_env, companies, monkeypatch):
    from decimal import Decimal

    from mooduo.orm import operacoes as O, Filter
    from mooduo.orm.custo_estoque_lab import VALORIZACAO
    from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM

    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        uid = base["core.user"].create({"nome": "Documentos QA", "login": "lab.mcp.doc." + uuid4().hex,
                                         "company_id": base.company_id, "company_ids": [companies["A"], companies["B"]],
                                         "nova_senha": "descartavel-qa-doc"}).id
        tag = "DOC-QA-" + uuid4().hex
        dados = {}
        for empresa in (companies["A"], companies["B"]):
            e = base.with_company(empresa)
            prod = e["core.produto"].create({"sku": tag + str(empresa), "nome": tag})
            ponto = e["estoque.ponto"].create({"nome": tag})
            mov = uuid4()
            e.conn.execute("""INSERT INTO estoque_movimento
                (id,company_id,ponto_id,produto_id,tipo,quantidade,origem,custo_unitario,observacao)
                VALUES (%s,%s,%s,%s,'entrada',2,%s,31.125,'nota privada QA')""",
                           (mov, empresa, ponto.id, prod.id, tag))
            pedido = e["compra.pedido"].create({"ref": tag, "item_ids": [("create", {
                "descricao": tag, "quantidade": 2, "preco_unitario": Decimal("432.15"), "company_id": empresa})]})
            compra = e["compra.item"].search(Filter.eq("pedido_id", pedido.id), limit=1)
            nota = e["entrada.nota"].create({"chave": f"{uuid4().int:044d}", "numero": "QA",
                "xml": "<QA>ficticio</QA>", "totais": {}, "duplicatas": [], "pagamentos": [], "transporte": {}})
            entrada = e["entrada.item"].create({"nota_id": nota.id, "n": 1, "descricao": tag,
                "qtd_comprada": 2, "valor_unitario": Decimal("123.45"), "margem_varejo": Decimal("23.45"),
                "varejo_sugerido": Decimal("777.77")})
            dados[empresa] = {"estoque.movimento": mov, "compra.item": compra.id, "entrada.item": entrada.id}
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(base.conn)
        e = Environment(base.conn, user_id=uid, company_id=companies["A"], company_ids=[companies["A"], companies["B"]],
                        node_id=base.node_id, node_tag=base.node_tag)
        e.apply_db_context()
        casos = {
            "estoque.movimento": ("origem", "custo_unitario", Decimal("31.125"), "observacao"),
            "compra.item": ("descricao", "preco_unitario", Decimal("432.15"), None),
            "entrada.item": ("descricao", "valor_unitario", Decimal("123.45"), "varejo_sugerido"),
        }

        def conferir(*, custo=False, valorizacao=False, margem=False):
            for mod, (nome, econ, valor, restrito) in casos.items():
                campos = {nome, econ} | ({restrito} if restrito else set())
                if mod == "entrada.item":
                    campos.add("margem_varejo")
                ler = _f(e, mod, "read", campos)
                buscar = _f(e, mod, "search", campos)
                assert ler["contrato"].generico
                linha = R.executar(e, ler, {"id": str(dados[companies["A"]][mod])})["registros"][0]
                assert linha == R.executar(e, buscar, {"busca": tag})["registros"][0]
                assert linha[nome] == tag
                assert not restrito or restrito not in linha
                autorizado = custo and (mod != "estoque.movimento" or valorizacao)
                assert (econ in linha) == autorizado
                if autorizado:
                    assert Decimal(linha[econ]) == valor
                if mod == "entrada.item":
                    assert ("margem_varejo" in linha) == (custo and margem)
                assert R.executar(e, ler, {"id": str(dados[companies["B"]][mod])})["quantidade"] == 0

        conferir()
        for direito, flags in ((VER_CUSTO, {"custo": True}),
                              (VALORIZACAO, {"custo": True, "valorizacao": True}),
                              (VER_MARGEM, {"custo": True, "valorizacao": True, "margem": True})):
            base.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gids[direito]))
            conferir(**flags)
        base.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[VER_CUSTO]))
        conferir(valorizacao=True, margem=True)


@pytest.mark.parametrize("modelo", sorted(G.custo_entrada_lab.MODELOS | G.custo_compras_lab.MODELOS))
@pytest.mark.parametrize("op", ["create", "write"])
def test_generic_mutacao_documental_bloqueada_antes_de_busca_e_escrita(monkeypatch, modelo, op):
    from types import SimpleNamespace
    from mooduo.orm.env import AccessError

    class Env:
        conn = object()

        def __getitem__(self, _):
            pytest.fail("Não deve consultar nem gravar registro por CRUD genérico")

    env = Env()
    contrato = SimpleNamespace(generico=True, operacoes=R.OPERACOES)
    f = {"modelo": modelo, "operacao": op, "contrato": contrato, "ativa": True}
    monkeypatch.setattr(G.O, "modo_lab", lambda _: True)
    assert not R._disponivel(env, f)
    with pytest.raises(AccessError, match="revisão de permissões"):
        R.executar(env, f, {})
    with pytest.raises(AccessError, match="revisão de permissões"):
        G.executar(env, f, {}, [])
    assert not G.escrita_bloqueada_lab(env, "estoque.ponto", op)
    assert not G.escrita_bloqueada_lab(env, modelo, "read")
    monkeypatch.setattr(G.O, "modo_lab", lambda _: False)
    assert not G.escrita_bloqueada_lab(env, modelo, op)


def test_generic_catalogo_lab_nao_muda_cache_ou_contrato_global(monkeypatch):
    from types import SimpleNamespace

    contrato = R.Contrato("mooduo_entrada", "Entrada QA", "qa", "nome", {}, generico=True)
    cache = {"entrada.item": contrato, "compra.pedido": contrato, "compra.item": contrato,
             "estoque.ponto": contrato}
    env = SimpleNamespace(conn=object(), _mcp_contratos_disponiveis=cache)
    monkeypatch.setattr(G.O, "modo_lab", lambda _: True)
    restrito = R.contratos_disponiveis(env)
    for modelo in ("entrada.item", "compra.pedido", "compra.item"):
        assert restrito[modelo].operacoes == ("search", "read")
    assert restrito["estoque.ponto"] is contrato
    assert cache["entrada.item"] is contrato and contrato.operacoes == R.OPERACOES
    monkeypatch.setattr(G.O, "modo_lab", lambda _: False)
    assert R.contratos_disponiveis(env) is cache


@pytest.mark.parametrize("modelo,campo", [
    ("entrada.item", "descricao"), ("compra.pedido", "ref"), ("compra.item", "descricao"),
])
def test_lab_mutacao_documental_preserva_registro_e_impede_escrita_antiga(make_env, monkeypatch, modelo, campo):
    from mooduo.orm.env import AccessError

    garantir_modulo_mcp()
    with make_env("A") as base:
        env = _admin(base)
        contrato = R.contratos_disponiveis(env)[modelo]
        assert contrato.generico and "write" in contrato.operacoes
        fid = R.registrar(env, modelo, "write")
        R.salvar(env, fid, True, 30, {campo: (True, False)}, {env.user_id})
        antes = R.obter(env, fid)
        assert R._disponivel(env, antes)

        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        assert R.contratos_disponiveis(env)[modelo].operacoes == ("search", "read")
        assert not R._disponivel(env, antes)
        assert R.ferramenta(env, antes["nome"]) is None
        assert all(f["id"] != fid for f in R.disponiveis_do_usuario(env))
        with pytest.raises(AccessError, match="revisão de permissões"):
            R.executar(env, antes, {"id": str(uuid4()), campo: "Não executar"})
        with pytest.raises(R.ErroRegistro, match="revisão de permissões"):
            R.registrar(env, modelo, "create")
        with pytest.raises(R.ErroRegistro, match="revisão de permissões"):
            R.salvar(env, fid, True, 30, {campo: (True, False)}, {env.user_id})
        assert R.obter(env, fid) == antes
        assert R.CONTRATOS[modelo].operacoes == contrato.operacoes
        assert "create" in R.contratos_disponiveis(env)["estoque.ponto"].operacoes
        leitura = R.registrar(env, modelo, "read")
        assert R.obter(env, leitura)["operacao"] == "read"

        # Sem apagar a definição: o operador pode explicitamente desativá-la.
        R.salvar(env, fid, False, 30, {campo: (True, False)}, {env.user_id})
        assert not R.obter(env, fid)["ativa"]
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB")
        assert "write" in R.contratos_disponiveis(env)[modelo].operacoes


@pytest.mark.parametrize("op", ["read", "search"])
@pytest.mark.parametrize("modelo", sorted(G._RELACOES_REVISADAS_LAB))
def test_lab_relacao_exige_leitura_na_empresa_ativa(monkeypatch, op, modelo):
    from types import SimpleNamespace

    from mooduo.orm import AccessError, Filter
    from mooduo.orm.domain import compile_domain

    pid, ref, empresa = uuid4(), uuid4(), uuid4()
    estado = {"permitido": True}
    def buscar_alvo(dominio, **kwargs):
        sql, params = compile_domain(dominio, {"id": "uuid", "company_id": "uuid"})
        assert "company_id" in sql and ref in params and empresa in params
        if estado["permitido"] == "acl":
            raise AccessError("Sem leitura")
        return [object()] if estado["permitido"] else []

    linha = {"id": pid, "descricao": "QA", "produto_id": ref, "conta_id": None}
    item = SimpleNamespace(id=pid, descricao="QA", produto_id=ref, conta_id=None,
                           read=lambda: [dict(linha)])
    registros = SimpleNamespace(search=lambda *a, **k: [item], _fields={
        "descricao": SimpleNamespace(ttype="char"),
        "produto_id": SimpleNamespace(ttype="many2one", comodel="core.produto"),
        "conta_id": SimpleNamespace(ttype="many2one", comodel="fin.conta"),
    })
    class Env(dict):
        conn = object()
        company_id = empresa

    env = Env({modelo: registros, "core.produto": SimpleNamespace(search=buscar_alvo)})
    monkeypatch.setattr(G.O, "modo_lab", lambda _: True)
    monkeypatch.setattr(G, "filtro", lambda e, m: Filter.eq("company_id", e.company_id))
    f = {"modelo": modelo, "operacao": op, "contrato": SimpleNamespace(busca="descricao"),
         "limite_max": 30}
    args = {"id": str(pid)} if op == "read" else {"busca": "QA"}
    campos = list(registros._fields)
    esperado = {"id": str(pid), "descricao": "QA", "conta_id": None}
    assert G.executar(env, f, args, campos)["registros"] == [{**esperado, "produto_id": str(ref)}]
    for acesso in (False, "acl"):
        estado["permitido"] = acesso
        assert G.executar(env, f, args, campos)["registros"] == [esperado]
    del env["core.produto"]
    assert G.executar(env, f, args, campos)["registros"] == [esperado]
    monkeypatch.setattr(G.O, "modo_lab", lambda _: False)
    assert G.executar(env, f, args, campos)["registros"] == [{**esperado, "produto_id": str(ref)}]


def test_lab_compra_relacao_historica_outra_empresa_oculta(make_env, companies, monkeypatch):
    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        b = companies["B"]
        pa = base["compra.pedido"].create({"ref": "QA origem A"})
        pb = base.with_company(b)["compra.pedido"].create({"ref": "QA origem B"})
        base.apply_db_context()
        tag = "QA-relacao-" + uuid4().hex
        item = base["compra.item"].create({"pedido_id": pa.id, "descricao": tag, "quantidade": 1,
                                         "preco_unitario": 1})
        # Simula referência legada entre duas empresas acessíveis à sessão,
        # sem conceder ao MCP da empresa A o identificador da empresa B.
        base.conn.execute("UPDATE compra_item SET pedido_id=%s WHERE id=%s", (pb.id, item.id))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        e = _admin(base)
        campos = {"descricao", "pedido_id"}
        for op, args in (("read", {"id": str(item.id)}), ("search", {"busca": tag})):
            f = _f(e, "compra.item", op, campos)
            assert G.executar(e, f, args, campos)["registros"] == [{"id": str(item.id), "descricao": tag}]
        base.apply_db_context()
        base.conn.execute("UPDATE compra_item SET pedido_id=%s WHERE id=%s", (pa.id, item.id))
        e.apply_db_context()
        f = _f(e, "compra.item", "read", campos)
        assert G.executar(e, f, {"id": str(item.id)}, campos)["registros"] == [
            {"id": str(item.id), "descricao": tag, "pedido_id": str(pa.id)}]


def test_lab_estoque_entrada_relacoes_historicas_outra_empresa_ocultas(make_env, companies, monkeypatch):
    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        a, b = companies["A"], companies["B"]
        tag = "QA-vinculo-" + uuid4().hex
        prod_a = base["core.produto"].create({"sku": tag + "-A", "nome": tag})
        ponto = base["estoque.ponto"].create({"nome": tag})
        prod_b = base.with_company(b)["core.produto"].create({"sku": tag + "-B", "nome": tag})
        base.apply_db_context()
        nota = base["entrada.nota"].create({"chave": f"{uuid4().int:044d}", "numero": "QA",
            "xml": "<QA>ficticio</QA>", "totais": {}, "duplicatas": [], "pagamentos": [], "transporte": {}})
        item = base["entrada.item"].create({"nota_id": nota.id, "n": 1, "descricao": tag,
                                            "qtd_comprada": 1, "produto_id": prod_a.id})
        mov = uuid4()
        # Registros sintéticos com FK simples; a sessão tem A+B, mas o MCP é A.
        base.conn.execute("""INSERT INTO estoque_movimento
            (id,company_id,ponto_id,produto_id,tipo,quantidade,origem)
            VALUES (%s,%s,%s,%s,'entrada',1,%s)""", (mov, a, ponto.id, prod_b.id, tag))
        base.conn.execute("UPDATE entrada_item SET produto_id=%s WHERE id=%s", (prod_b.id, item.id))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        e = _admin(base)

        def conferir(esperado_produto=None):
            for modelo, rid, nome, vinculo, rid_vinculo in (
                ("estoque.movimento", mov, "origem", "ponto_id", ponto.id),
                ("entrada.item", item.id, "descricao", "nota_id", nota.id),
            ):
                campos = {nome, "produto_id", vinculo}
                esperado = {"id": str(rid), nome: tag, vinculo: str(rid_vinculo)}
                if esperado_produto:
                    esperado["produto_id"] = str(esperado_produto)
                for op, args in (("read", {"id": str(rid)}), ("search", {"busca": tag})):
                    f = _f(e, modelo, op, campos)
                    assert G.executar(e, f, args, campos)["registros"] == [esperado]

        conferir()
        base.apply_db_context()
        base.conn.execute("UPDATE estoque_movimento SET produto_id=%s WHERE id=%s", (prod_a.id, mov))
        base.conn.execute("UPDATE entrada_item SET produto_id=%s WHERE id=%s", (prod_a.id, item.id))
        e.apply_db_context()
        conferir(prod_a.id)


@pytest.mark.parametrize("op", ["read", "search"])
@pytest.mark.parametrize("modelo,nome,alvo", [
    ("compra.pedido", "nota_entrada_id", "entrada.nota"),
    ("compra.item", "entrada_item_id", "entrada.item"),
    ("estoque.movimento", "estornado_de", "estoque.movimento"),
])
def test_lab_relacao_uuid_revisada(monkeypatch, op, modelo, nome, alvo):
    from types import SimpleNamespace

    from mooduo.orm import AccessError, Filter
    from mooduo.orm.domain import compile_domain

    pid, ref, empresa, opaco = uuid4(), uuid4(), uuid4(), uuid4()
    estado = {"permitido": True, "valor": ref}
    def buscar_alvo(dominio, **kwargs):
        sql, params = compile_domain(dominio, {"id": "uuid", "company_id": "uuid"})
        assert "company_id" in sql and ref in params and empresa in params
        if estado["permitido"] == "acl":
            raise AccessError("Sem leitura")
        return [object()] if estado["permitido"] else []

    item = SimpleNamespace(id=pid, descricao="QA", origem_id=opaco)
    setattr(item, nome, ref)
    item.read = lambda: [{"id": pid, "descricao": "QA", "origem_id": opaco, nome: estado["valor"]}]
    def buscar(*args, **kwargs):
        if kwargs.get("order") == "id" or modelo != alvo:
            return [item]
        # Para read, distinguir busca do próprio registro da do estorno.
        _, params = compile_domain(args[0], {"id": "uuid", "company_id": "uuid"})
        return buscar_alvo(*args, **kwargs) if ref in params else [item]

    registros = SimpleNamespace(search=buscar, _fields={
        "descricao": SimpleNamespace(ttype="char"),
        "origem_id": SimpleNamespace(ttype="uuid"),
        nome: SimpleNamespace(ttype="uuid"),
    })
    class Env(dict):
        conn = object()
        company_id = empresa

    env = Env({modelo: registros})
    if modelo != alvo:
        env[alvo] = SimpleNamespace(search=buscar_alvo)
    monkeypatch.setattr(G.O, "modo_lab", lambda _: True)
    monkeypatch.setattr(G, "filtro", lambda e, m: Filter.eq("company_id", e.company_id))
    f = {"modelo": modelo, "operacao": op, "contrato": SimpleNamespace(busca="descricao"),
         "limite_max": 30}
    args = {"id": str(pid)} if op == "read" else {"busca": "QA"}
    campos = list(registros._fields)
    base = {"id": str(pid), "descricao": "QA", "origem_id": str(opaco)}
    assert G.executar(env, f, args, campos)["registros"] == [{**base, nome: str(ref)}]
    for acesso in (False, "acl"):
        estado["permitido"] = acesso
        assert G.executar(env, f, args, campos)["registros"] == [base]
    estado["valor"] = None
    assert G.executar(env, f, args, campos)["registros"] == [{**base, nome: None}]
    monkeypatch.setattr(G.O, "modo_lab", lambda _: False)
    assert G.executar(env, f, args, campos)["registros"] == [{**base, nome: str(ref)}]


def test_lab_uuid_compra_estorno_outra_empresa_ocultos(make_env, companies, monkeypatch):
    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        a, b = companies["A"], companies["B"]
        tag = "QA-uuid-" + uuid4().hex

        def criar_alvos(env):
            prod = env["core.produto"].create({"sku": tag + str(env.company_id), "nome": tag})
            ponto = env["estoque.ponto"].create({"nome": tag})
            nota = env["entrada.nota"].create({"chave": f"{uuid4().int:044d}", "numero": tag,
                "xml": "<QA>ficticio</QA>", "totais": {}, "duplicatas": [], "pagamentos": [], "transporte": {}})
            item = env["entrada.item"].create({"nota_id": nota.id, "n": 1, "descricao": tag,
                                               "qtd_comprada": 1, "produto_id": prod.id})
            mov = uuid4()
            env.conn.execute("""INSERT INTO estoque_movimento
                (id,company_id,ponto_id,produto_id,tipo,quantidade,origem)
                VALUES (%s,%s,%s,%s,'entrada',1,%s)""", (mov, env.company_id, ponto.id, prod.id, tag))
            return prod.id, ponto.id, nota.id, item.id, mov

        prod, ponto, nota_a, item_a, mov_a = criar_alvos(base)
        _, _, nota_b, item_b, mov_b = criar_alvos(base.with_company(b))
        base.apply_db_context()
        ped = base["compra.pedido"].create({"ref": tag})
        item = base["compra.item"].create({"pedido_id": ped.id, "descricao": tag,
                                          "quantidade": 1, "preco_unitario": 1})
        estorno = uuid4()
        base.conn.execute("""INSERT INTO estoque_movimento
            (id,company_id,ponto_id,produto_id,tipo,quantidade,origem,estornado_de)
            VALUES (%s,%s,%s,%s,'estorno',-1,%s,%s)""", (estorno, a, ponto, prod, tag, mov_b))
        base.conn.execute("UPDATE compra_pedido SET nota_entrada_id=%s WHERE id=%s", (nota_b, ped.id))
        base.conn.execute("UPDATE compra_item SET entrada_item_id=%s WHERE id=%s", (item_b, item.id))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        e = _admin(base)

        def conferir(esperados):
            for (modelo, rid, nome), destino in zip((
                ("compra.pedido", ped.id, "nota_entrada_id"),
                ("compra.item", item.id, "entrada_item_id"),
                ("estoque.movimento", estorno, "estornado_de"),
            ), esperados):
                campos = {nome}
                f = _f(e, modelo, "read", campos)
                esperado = {"id": str(rid)}
                if destino is not None:
                    esperado[nome] = str(destino)
                assert G.executar(e, f, {"id": str(rid)}, campos)["registros"] == [esperado]

        conferir((None, None, None))
        base.apply_db_context()
        base.conn.execute("UPDATE compra_pedido SET nota_entrada_id=%s WHERE id=%s", (nota_a, ped.id))
        base.conn.execute("UPDATE compra_item SET entrada_item_id=%s WHERE id=%s", (item_a, item.id))
        base.conn.execute("UPDATE estoque_movimento SET estornado_de=%s WHERE id=%s", (mov_a, estorno))
        e.apply_db_context()
        conferir((nota_a, item_a, mov_a))
