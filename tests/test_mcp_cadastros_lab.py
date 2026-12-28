"""Testes sem banco do limite de serviço dos cadastros operacionais."""
import ast
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Denied(Exception):
    pass


@pytest.fixture()
def lab():
    src = ROOT / "mooduo/addons/mooduo_mcp/cadastros_mcp.py"
    code = ast.parse(src.read_text())
    code.body = [n for n in code.body if not isinstance(n, (ast.Import, ast.ImportFrom))]
    empresa = uuid4()
    estado = SimpleNamespace(modo="todas", ligado=True, admin=True, duplicado=False, chamadas=[])
    versao = SimpleNamespace(conn=SimpleNamespace(execute=lambda sql, args: SimpleNamespace(
        fetchone=lambda: (estado.modo,))), company_id=empresa, user_id=uuid4())
    orm = SimpleNamespace(search=lambda *_a, **_k: estado.duplicado,
                          create=lambda vals: estado.chamadas.append(vals) or SimpleNamespace(id=uuid4()))
    class Env:
        company_id = versao.company_id
        user_id = versao.user_id
        conn = versao.conn
        def __contains__(self, modelo):
            return modelo in scope["MODELOS"]
        def __getitem__(self, modelo):
            assert modelo in scope["MODELOS"]
            return orm
    filtros = SimpleNamespace(eq=lambda *a:a, ne=lambda *a:a, and_=lambda *a:a)
    seg = SimpleNamespace(OPCIONAIS={"mooduo_pos_restaurant", "mooduo_mensagens"},
                          estado=lambda *_a:{m: estado.ligado for m in seg.OPCIONAIS},
                          ligado_sem_configuracao=lambda *_a:True)
    def salvar(_env, dados, tipo):
        estado.chamadas.append((dados, tipo))
        return SimpleNamespace(id=tipo or uuid4())
    scope = {"Filter": filtros, "Raw": lambda *a:a, "AccessError": Denied, "segmentos": seg,
             "mensagens_acesso": SimpleNamespace(pode_configurar=lambda _:estado.admin),
             "atividades": SimpleNamespace(salvar_tipo=salvar)}
    exec(compile(code,str(src),"exec"),scope)
    return SimpleNamespace(api=scope, env=Env(), estado=estado, empresa=empresa)


@pytest.mark.parametrize("modelo", ["catalogo.marca", "catalogo.categoria", "catalogo.linha", "rest.area", "msg.atividade_tipo"])
def test_cadastro_novo_somente_campos_permitidos(lab, modelo):
    assert lab.api["disponivel"](lab.env, modelo, "create")
    assert lab.api["gravar"](lab.env, modelo, {"nome": "Cadastro QA"})
    with pytest.raises(ValueError):
        lab.api["gravar"](lab.env, modelo, {"nome": "QA", "preco": 99})
    with pytest.raises(ValueError):
        lab.api["gravar"](lab.env, modelo, {})
    lab.estado.duplicado = True
    with pytest.raises(ValueError, match="Já existe"):
        lab.api["gravar"](lab.env, modelo, {"nome": "Cadastro QA"})
    assert len(lab.estado.chamadas) == 1


def test_modo_leitura_desligamento_e_acesso_atividade(lab):
    d = lab.api["disponivel"]
    lab.estado.modo = "leitura"
    assert d(lab.env, "rest.area", "search") and not d(lab.env, "rest.area", "create")
    lab.estado.ligado = False
    assert not d(lab.env, "rest.area", "read")
    lab.estado.ligado = True
    lab.estado.admin = False
    assert not d(lab.env, "msg.atividade_tipo", "read")
    lab.estado.admin = True
    lab.estado.modo = "todas"
    with pytest.raises(Denied):
        lab.api["gravar"](lab.env, "catalogo.marca", {"nome": "X"},
                         SimpleNamespace(company_id=uuid4()))
    with pytest.raises(Denied):
        lab.api["gravar"](lab.env, "fin.movimento", {"nome": "X"})


def test_tipo_atividade_preserva_configuracao_fora_contrato(lab):
    rec = SimpleNamespace(company_id=lab.empresa, id=uuid4(), nome="Antes", prazo_qtd=2,
                          prazo_unidade="dias", resumo_padrao="Resumo", encadeamento="disparar",
                          proximo_tipo_id=uuid4(), responsavel_padrao_id=uuid4(), ativo=True)
    lab.api["gravar"](lab.env, "msg.atividade_tipo", {"nome": "Depois"}, rec)
    dados, id_ = lab.estado.chamadas[0]
    assert id_ == rec.id and dados["nome"] == "Depois" and dados["encadeamento"] == "disparar"
    assert dados["proximo_tipo_id"] == rec.proximo_tipo_id and dados["responsavel_padrao_id"] == rec.responsavel_padrao_id
    with pytest.raises(ValueError):
        lab.api["gravar"](lab.env, "msg.atividade_tipo", {"encadeamento": "sugerir"}, rec)
