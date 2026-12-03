"""QA de usabilidade, fase 2: conta bancária só na grade, parte contábil pelo grupo Contabilidade e CIOT numa aba."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import mooduo.addons.mooduo_core.models  # noqa: F401  (registra core.parceiro antes do módulo de clientes)
from mooduo import views as V
from mooduo.addons.mooduo_clientes import models as C
from mooduo.addons.mooduo_settings.acesso_padrao import GRUPO_CONTABILIDADE, _contabilidade
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from mooduo.web.renderer import podar_grupos, tem_grupos

ADDONS = Path(__file__).resolve().parents[1] / "mooduo" / "addons"
MIGRACAO = ADDONS / "mooduo_clientes" / "migrations" / "0010_conta_bancaria_na_grade.sql"
SOLTOS = ("banco", "agencia", "conta", "digitos", "documento_favorecido", "favorecido_proprio")


def _arquitetura(model: str, vtype: str, xml_id=None):
    raiz, _p, _e = V.resolve(None, model, vtype, views=V.file_views(ADDONS), xml_id=xml_id)
    return raiz


def _fora_das_grades(raiz) -> list[str]:
    dentro = {id(c) for g in raiz.iter("list") for c in g.iter("field")}
    return [f.get("name") for f in raiz.iter("field") if id(f) not in dentro]


# --------------------------------------------------------------------------- conta bancária
def test_migracao_copia_a_conta_solta_para_a_grade_sem_repetir(make_env):
    with make_env("A") as env:
        so_solta = env["core.parceiro"].create({"nome": "Conta solta QA", "tipo_pessoa": "fisica", "banco": "Sicoob",
                                                "agencia": "3333", "conta": "12345", "digitos": "6",
                                                "documento_favorecido": "123.456.789-09", "favorecido_proprio": True})
        ja_na_grade = env["core.parceiro"].create({
            "nome": "Já na grade QA", "tipo_pessoa": "fisica", "banco": "Itaú", "agencia": "0001", "conta": "999",
            "contas_bancarias_ids": [("create", {"banco": "itaú ", "agencia": "0001", "conta": "999"})]})
        sem_conta = env["core.parceiro"].create({"nome": "Sem conta QA", "tipo_pessoa": "fisica", "favorecido_proprio": True})
        sql = MIGRACAO.read_text(encoding="utf-8")
        env.conn.execute(sql)
        env.conn.execute(sql)                                       # idempotente: a segunda vez não cria nada
        env.apply_db_context()                                      # volta o contexto de empresas do teste

        def linhas(p):
            return env["clientes.conta_bancaria"].search(Filter.eq("pessoa_id", p.id))

        copiada = linhas(so_solta)
        assert len(copiada) == 1
        assert (copiada.banco, copiada.agencia, copiada.conta, copiada.digitos) == ("Sicoob", "3333", "12345", "6")
        assert copiada.documento_favorecido == "12345678909" and copiada.favorecido_proprio is True
        assert len(linhas(ja_na_grade)) == 1                        # a mesma conta já estava na grade
        assert len(linhas(sem_conta)) == 0                          # só a marca, sem conta: nada a copiar
        assert so_solta.banco == "Sicoob"                           # a coluna antiga fica (depreciada), sem apagar


def test_grade_normaliza_o_documento_do_favorecido(make_env):
    with make_env("A") as env:
        vals = C.preparar_pessoa(env, {"nome": "x", "contas_bancarias_ids": [
            ("create", {"banco": "Sicoob", "documento_favorecido": "12.345.678/0001-95"})]})
        assert vals["contas_bancarias_ids"][0][1]["documento_favorecido"] == "12345678000195"
        with pytest.raises(ValueError):
            C.preparar_pessoa(env, {"nome": "x", "contas_bancarias_ids": [
                ("create", {"banco": "Sicoob", "documento_favorecido": "123"})]})


@pytest.mark.parametrize("xml_id", [None, "mooduo_clientes.pessoa_juridica_form"])
def test_ficha_tem_so_a_grade_de_conta_bancaria(xml_id):
    raiz = _arquitetura("core.parceiro", "form", xml_id)
    assert not set(SOLTOS) & set(_fora_das_grades(raiz))
    grades = [f for f in raiz.iter("field") if f.get("name") == "contas_bancarias_ids"]
    assert len(grades) == 1
    assert [c.get("name") for c in grades[0].find("list")] == list(SOLTOS)


# --------------------------------------------------------------------------- frete
def test_viagem_tem_uma_aba_so_de_ciot():
    raiz = _arquitetura("frete.viagem", "form", "mooduo_frete.viagem_form")
    paginas = [p.get("name") for p in raiz.iter("page")]
    assert "ciotapi" not in paginas
    contrato = raiz.find(".//page[@name='contrato']")
    nomes = [f.get("name") for f in contrato.iter("field")]
    assert {"ciot", "ciot_estado", "ciot_destinatario", "ciot_fim_viagem", "vale_valor", "valor_frete"} <= set(nomes)
    todos = _fora_das_grades(raiz)
    assert all(todos.count(n) == 1 for n in nomes)


# --------------------------------------------------------------------------- contabilidade
@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_grupo_contabil_no_renderer():
    sem = {"admin": False, "dev": False, "contabil": False}
    com = {"admin": False, "dev": False, "contabil": True}
    assert not tem_grupos("mooduo_financeiro.group_contabilidade", sem) and tem_grupos("contabil", com)
    assert tem_grupos("mooduo_financeiro.group_contabilidade", com)
    form = _arquitetura("fin.movimento", "form")
    assert form.find(".//page[@name='partidas']") is not None
    podado = podar_grupos(ET.fromstring(ET.tostring(form)), sem)
    assert podado.find(".//page[@name='partidas']") is None
    assert "diario_id" not in [f.get("name") for f in podado.iter("field")]
    cliente = podar_grupos(_arquitetura("core.parceiro", "form"), sem)
    assert "conta_recebimento_id" not in [f.get("name") for f in cliente.iter("field")]


def test_menu_contabil_some_para_quem_nao_e_do_grupo():
    from mooduo.web.app import MENUS_CONTABEIS, _filtrar_menus_admin

    menus = [("Operação", [("Faturas", "/financeiro/movimentos?f=vendas"), ("Lançamentos", "/financeiro/movimentos?f=lancamentos"),
                           ("Comissões a faturar", "/financeiro/lancamentos?f=comissao")]),
             ("Configurações", [("Plano de Contas", "/financeiro/contas")])]
    assert _filtrar_menus_admin(menus, lambda h: h in MENUS_CONTABEIS) == [
        ("Operação", [("Faturas", "/financeiro/movimentos?f=vendas"), ("Comissões a faturar", "/financeiro/lancamentos?f=comissao")])]


def test_grupo_contabilidade_criado_com_quem_ja_usava_o_financeiro(web, conn):     # web: a subida cria os grupos
    categoria, nome = GRUPO_CONTABILIDADE
    gid = conn.execute("SELECT id FROM acesso_grupo WHERE categoria=%s AND nome=%s", (categoria, nome)).fetchone()[0]
    admin_fin = conn.execute("SELECT id FROM acesso_grupo WHERE categoria=%s AND nome='Administrador'", (categoria,)).fetchone()[0]
    assert conn.execute("SELECT 1 FROM acesso_grupo_implica WHERE grupo_id=%s AND implica_id=%s", (admin_fin, gid)).fetchone()
    membros = {r[0] for r in conn.execute(
        "SELECT u.login FROM acesso_usuario_grupo ug JOIN core_user u ON u.id=ug.user_id WHERE ug.grupo_id=%s", (gid,))}
    assert {"ana", "bruno", "carla"} <= membros and "admin" not in membros       # o admin já vê tudo
    assert _contabilidade(conn, admin_fin) == []                                  # já existe: não refaz nem inclui ninguém


def test_tela_contabil_por_grupo(web, conn):
    categoria, nome = GRUPO_CONTABILIDADE
    gid = conn.execute("SELECT id FROM acesso_grupo WHERE categoria=%s AND nome=%s", (categoria, nome)).fetchone()[0]
    uid = conn.execute("SELECT id FROM core_user WHERE login='carla'").fetchone()[0]
    conn.execute("DELETE FROM acesso_usuario_grupo WHERE grupo_id=%s AND user_id=%s", (gid, uid))
    try:
        web.post("/login", data={"login": "carla", "senha": "mooduo"})
        painel = web.get("/financeiro/painel").text
        assert 'href="/financeiro/contas"' not in painel and 'href="/financeiro/movimentos?f=lancamentos"' not in painel
        assert "/financeiro/lancamentos?f=comissao" in painel and "/financeiro/movimentos?f=vendas" in painel
        assert "Contabilizações" not in web.get("/financeiro/movimentos/novo").text
        conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (gid, uid))
        assert 'href="/financeiro/contas"' in web.get("/financeiro/painel").text
        assert "Contabilizações" in web.get("/financeiro/movimentos/novo").text
    finally:
        conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (gid, uid))
    web.post("/logout")
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    assert "Contabilizações" in web.get("/financeiro/movimentos/novo").text
