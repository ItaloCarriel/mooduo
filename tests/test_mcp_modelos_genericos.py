"""Ferramentas por metadados: escopo de empresa, contrato e autorização."""
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_mcp import modelos_genericos as G, registro as R
from mooduo.orm import Filter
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
