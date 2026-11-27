"""Campos de base editáveis pela tela: rótulo, ajuda, obrigatório, somente leitura e lista de opções (select)."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import pytest

from mooduo.addons.mooduo_studio import models as S
from mooduo.addons.mooduo_studio import tecnico as T
from mooduo.orm import fields as F
from mooduo.orm import registry


@pytest.fixture(autouse=True)
def _reload_registry(conn):
    S.load(conn)
    yield
    conn.rollback()
    S.load(conn)


def campo(env, model, name):
    return T.get_field(env.conn, model, name)


def test_unidade_do_produto_e_uma_lista_de_opcoes(make_env):
    with make_env("A") as env:
        f = campo(env, "core.produto", "uom")
        assert f["ttype"] == "selection" and ("kg", "Quilograma (kg)") in f["selection"]
        env["core.produto"].create({"sku": "UOM-1", "nome": "x", "uom": "kg"})
        with pytest.raises(ValueError, match="escolha uma das opções"):
            env["core.produto"].create({"sku": "UOM-2", "nome": "y", "uom": "caixa-grande"})


def test_campo_de_texto_vira_select_e_volta_ao_codigo(make_env):
    with make_env("A") as env:
        original = registry.get("core.parceiro")._fields["apelido"]
        assert type(original) is F.Char
        T.set_field_override(env, "core.parceiro", "apelido", selection="vip;Cliente VIP\ncomum;Comum")
        f = campo(env, "core.parceiro", "apelido")
        assert f["ttype"] == "selection" and f["selection"] == [("vip", "Cliente VIP"), ("comum", "Comum")]
        assert isinstance(registry.get("core.parceiro")._fields["apelido"], F.Selection)
        p = env["core.parceiro"].create({"nome": "Maria", "apelido": "vip"})
        with pytest.raises(ValueError, match="escolha uma das opções"):
            p.write({"apelido": "outro"})
        T.set_field_override(env, "core.parceiro", "apelido", selection="")          # volta ao código
        assert registry.get("core.parceiro")._fields["apelido"] is original
        assert campo(env, "core.parceiro", "apelido")["ttype"] == "char"
        p.write({"apelido": "qualquer coisa"})


def test_valores_ja_gravados_precisam_estar_na_lista(make_env):
    with make_env("A") as env:
        env["core.parceiro"].create({"nome": "Pedro", "apelido": "Pedrinho"})
        with pytest.raises(S.StudioError, match="não estão na lista: Pedrinho"):
            T.set_field_override(env, "core.parceiro", "apelido", selection="vip;VIP")
        T.set_field_override(env, "core.parceiro", "apelido", selection="Pedrinho;Pedrinho\nvip;VIP")   # inclui o existente
        assert campo(env, "core.parceiro", "apelido")["ttype"] == "selection"


def test_obrigatorio_e_somente_leitura_de_campo_de_base(make_env):
    with make_env("A") as env:
        env["core.parceiro"].create({"nome": "Sem telefone"})
        with pytest.raises(S.StudioError, match="sem valor em"):
            T.set_field_override(env, "core.parceiro", "telefone", required=True)       # há registros vazios
        env.conn.execute("UPDATE core_parceiro SET telefone = '92 99999-0000' WHERE telefone IS NULL OR telefone = ''")
        T.set_field_override(env, "core.parceiro", "telefone", required=True)
        assert campo(env, "core.parceiro", "telefone")["required"] is True
        with pytest.raises(ValueError, match="telefone|obrigatório"):
            env["core.parceiro"].create({"nome": "Outro"})
        T.set_field_override(env, "core.parceiro", "telefone", required=False)          # volta ao do código
        assert campo(env, "core.parceiro", "telefone")["required"] is False
        assert env.conn.execute("SELECT count(*) FROM studio_field_override WHERE model='core.parceiro' AND name='telefone'").fetchone()[0] == 0
        T.set_field_override(env, "core.parceiro", "email", readonly=True)
        assert campo(env, "core.parceiro", "email")["readonly"] is True
        with pytest.raises(ValueError, match="somente leitura"):
            env["core.parceiro"].create({"nome": "Z", "email": "z@x"})


def test_so_texto_curto_aceita_opcoes_e_rotulo_continua_funcionando(make_env):
    with make_env("A") as env:
        with pytest.raises(S.StudioError, match="texto curto"):
            T.set_field_override(env, "core.produto", "preco_base", selection="a;A")
        T.set_field_override(env, "core.produto", "nome", label="Descrição")
        assert campo(env, "core.produto", "nome")["label"] == "Descrição"
        T.set_field_override(env, "core.produto", "nome", label="")                     # vazio volta ao código
        assert campo(env, "core.produto", "nome")["label"] == "Nome"


def test_editar_pela_tela_e_campos_novos_no_modulo_padrao(conn, companies):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as web:
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        t = web.get("/configuracoes/tecnico/modelos/core.produto/campos/uom").text
        assert "Lista de opções (select)" in t and 'name="opcoes"' in t and 'name="required"' in t and "kg;Quilograma" in t
        t = web.get("/configuracoes/tecnico/modelos/core.produto").text
        assert "Personalizações (padrão)" in t and "Crie um módulo no Studio primeiro" not in t
        # grade: campos de base trazem as caixas editáveis
        assert 'name="l.0.flags"' in t or 'name="l.1.flags"' in t
