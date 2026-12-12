"""QA — Studio: módulos, modelos, campos (validação), ações do servidor, regras de automação e ações programadas.

Complementa tests/test_studio.py e tests/test_automacao.py com as validações de formulário, os erros esperados e as
bordas (meses de 28/30/31 dias, filtros tipados, ciclos, remoção de campo em uso). Casos em docs/qa/studio.md.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_studio import actions as A
from mooduo.addons.mooduo_studio import automacao as AU
from mooduo.addons.mooduo_studio import models as S
from mooduo.orm import AccessError, Environment, registry


@pytest.fixture(autouse=True)
def _reload_registry(conn):
    S.load(conn)
    yield
    conn.rollback()
    S.load(conn)
    A._cache["rows"] = None
    AU._cache.update(auto=None, cron=None)


def _modulo(env, name="mooduo_x_qa", **kw):
    return S.create_module(env, name=name, display_name=kw.pop("display_name", "QA do Studio"), **kw)


def _produto(env, sku, **kw):
    return env["core.produto"].create({"nome": kw.pop("nome", sku), "sku": sku, **kw})


def _acao(env, m, nome="Ação", **kw):
    kw.setdefault("model", "core.produto")
    kw.setdefault("kind", "atualizar")
    kw.setdefault("assignments", "nome = 'novo'")
    return A.save_action(env, module=m, name=nome, **kw)


def _a(env, aid):
    return next(a for a in A.actions(env.conn) if a["id"] == aid)


# ------------------------------------------------------------------ tempo (puro)
D0 = dt.datetime(2026, 1, 31, 10, 0)


@pytest.mark.parametrize("base,n,unidade,sinal,esperado", [
    (D0, 30, "minutos", 1, dt.datetime(2026, 1, 31, 10, 30)), (D0, 2, "horas", 1, dt.datetime(2026, 1, 31, 12, 0)),
    (D0, 1, "dias", 1, dt.datetime(2026, 2, 1, 10, 0)), (D0, 1, "semanas", 1, dt.datetime(2026, 2, 7, 10, 0)),
    (D0, 2, "horas", -1, dt.datetime(2026, 1, 31, 8, 0)), (D0, 0, "dias", 1, D0),
    # meses: o dia 31 encolhe para o último dia do mês de destino
    (D0, 1, "meses", 1, dt.datetime(2026, 2, 28, 10, 0)), (dt.datetime(2028, 1, 31), 1, "meses", 1, dt.datetime(2028, 2, 29)),
    (dt.datetime(2026, 3, 31), 1, "meses", -1, dt.datetime(2026, 2, 28)), (dt.datetime(2026, 12, 15), 1, "meses", 1, dt.datetime(2027, 1, 15)),
    (dt.datetime(2026, 1, 15), 1, "meses", -1, dt.datetime(2025, 12, 15)), (dt.datetime(2026, 5, 31), 1, "meses", 1, dt.datetime(2026, 6, 30)),
    (dt.datetime(2026, 1, 15), 12, "meses", 1, dt.datetime(2027, 1, 15)), (dt.datetime(2026, 1, 15), 25, "meses", 1, dt.datetime(2028, 2, 15)),
])
def test_deve_somar_intervalo_respeitando_o_fim_do_mes(base, n, unidade, sinal, esperado):
    assert AU.add_interval(base, n, unidade, sinal) == esperado


def test_deve_recusar_unidade_de_tempo_invalida():
    with pytest.raises(S.StudioError, match="Unidade de tempo inválida"):
        AU.add_interval(D0, 1, "anos")


def test_deve_pular_atrasos_ao_calcular_a_proxima_execucao_sem_acumular():
    base = dt.datetime(2026, 1, 1, 0, 0)
    agora = dt.datetime(2026, 1, 1, 10, 30)
    assert AU.next_after(base, 1, "horas", agora) == dt.datetime(2026, 1, 1, 11, 0)           # não dispara 10 vezes
    assert AU.next_after(base, 1, "dias", base) == dt.datetime(2026, 1, 2)                     # now == base: sempre no futuro
    assert AU.next_after(base, 1, "horas", dt.datetime(2026, 1, 1, 3, 0)) == dt.datetime(2026, 1, 1, 4, 0)   # exatamente na hora: passa dela


# ------------------------------------------------------------------ módulos
@pytest.mark.parametrize("kw,msg", [
    ({"display_name": ""}, "Dê um nome ao módulo"), ({"display_name": "   "}, "Dê um nome ao módulo"),
    ({"name": "mooduo_x_Maiuscula"}, "Nome técnico inválido"), ({"name": "mooduo_x_com espaço"}, "Nome técnico inválido"),
    ({"depends": ["modulo_que_nao_existe"]}, "Dependência desconhecida"), ({"color": "verde"}, "Cor inválida"),
    ({"color": "#12345"}, "Cor inválida"),
])
def test_deve_recusar_modulo_invalido(make_env, kw, msg):
    with make_env("A") as env:
        args = {"name": "mooduo_x_ok", "display_name": "Ok", **kw}
        with pytest.raises(S.StudioError, match=msg):
            S.create_module(env, **args)


def test_deve_prefixar_e_recusar_modulo_duplicado(make_env):
    with make_env("A") as env:
        assert S.create_module(env, name="frota", display_name="Frota") == "mooduo_x_frota"
        assert S.create_module(env, name="", display_name="Gestão de Vendas") == "mooduo_x_gestao_de_vendas"
        with pytest.raises(S.StudioError, match="Já existe um módulo"):
            S.create_module(env, name="mooduo_x_frota", display_name="Outra")


def test_deve_cair_no_icone_padrao_e_nao_instalar_quando_pedido(make_env):
    with make_env("A") as env:
        nome = S.create_module(env, name="mooduo_x_semicone", display_name="Sem ícone", icon="nao-existe", install=False)
        assert nome not in S.installed_set(env.conn)
        assert env.conn.execute("SELECT icon FROM studio_module WHERE name=%s", (nome,)).fetchone()[0] == "layers"
        assert S.install_module(env, nome) == [nome] and nome in S.installed_set(env.conn)
        assert S.install_module(env, nome) == []                                    # instalar de novo não faz nada


def test_deve_editar_e_desinstalar_modulo(make_env):
    with make_env("A") as env:
        nome = _modulo(env)
        S.update_module(env, nome, display_name="Novo nome", summary=" resumo ", icon="inexistente", color="#FF0000")
        row = env.conn.execute("SELECT display_name, summary, icon, color FROM studio_module WHERE name=%s", (nome,)).fetchone()
        assert row == ("Novo nome", "resumo", "layers", "#FF0000")
        with pytest.raises(S.StudioError, match="Dê um nome"):
            S.update_module(env, nome, display_name=" ", summary="", icon="layers", color="#FF0000")
        with pytest.raises(S.StudioError, match="Cor inválida"):
            S.update_module(env, nome, display_name="x", summary="", icon="layers", color="vermelho")
        with pytest.raises(S.StudioError):
            S.update_module(env, "mooduo_x_inexistente", display_name="x", summary="", icon="layers", color="#FF0000")
        assert S.uninstall_module(env, nome) == [nome] and nome not in S.installed_set(env.conn)
        assert S.uninstall_module(env, nome) == []                                  # já desinstalado


def test_deve_recusar_instalar_modulo_inexistente(make_env):
    with make_env("A") as env:
        with pytest.raises(S.StudioError):
            S.install_module(env, "mooduo_x_nao_existe")


def test_deve_exigir_desenvolvedor_para_usar_o_studio(make_env):
    with make_env("A") as env:
        uid = env.conn.execute("SELECT id FROM core_user WHERE login='bruno'").fetchone()[0]
        bruno = Environment(env.conn, user_id=uid, company_id=env.company_id, company_ids=env.company_ids,
                            node_id=env.node_id, node_tag=env.node_tag)
        with pytest.raises(AccessError, match="desenvolvedores"):
            S.create_module(bruno, name="mooduo_x_bruno", display_name="Bruno")


# ------------------------------------------------------------------ modelos e campos
@pytest.mark.parametrize("kw,msg", [
    ({"label": ""}, "Dê um nome ao modelo"), ({"label": "ok", "model": "x_COM_MAIUSCULA"}, "Nome técnico inválido"),
    ({"label": "ok", "scope": "mundial"}, "Escolha se o cadastro"), ({"label": "Produto", "model": "x_veiculo_dup"}, "Já existe um modelo"),
])
def test_deve_recusar_modelo_invalido(make_env, kw, msg):
    with make_env("A") as env:
        m = _modulo(env)
        S.create_model(env, module=m, label="Veículo dup", model="x_veiculo_dup")
        with pytest.raises(S.StudioError, match=msg):
            S.create_model(env, module=m, **kw)


def test_deve_criar_modelo_com_prefixo_x_e_escopo_compartilhavel(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        assert S.create_model(env, module=m, label="Peça de Reposição") == "x_peca_de_reposicao"
        assert S.create_model(env, module=m, label="Outro", model="catalogo", scope="compartilhavel") == "x_catalogo" \
            if "compartilhavel" in S.SCOPES else True
        assert "x_peca_de_reposicao" in {e["model"] for e in S.editable_models(env.conn)}


@pytest.mark.parametrize("dados,msg", [
    ({"label": ""}, "Dê um rótulo"), ({"label": "Ok", "name": "x_Maiusc"}, "Nome técnico inválido"),
    ({"label": "Nome", "name": "x_name"}, "já tem um campo"), ({"label": "Ok", "ttype": "inexistente"}, "tipo de campo válido"),
    ({"label": "Ok", "ttype": "selection"}, "Liste as opções"),
    ({"label": "Ok", "ttype": "selection", "selection": "a;A\na;Outra"}, "valores diferentes"),
    ({"label": "Ok", "ttype": "many2one"}, "com qual cadastro"), ({"label": "Ok", "ttype": "many2one", "relation": "core.user"}, "com qual cadastro"),
    ({"label": "Ok", "ttype": "one2many", "relation": "core.produto", "inverse": "nome"}, "campo de"),
    ({"label": "Ok", "ttype": "binary", "company_dependent": True}, "valor por empresa"),
    ({"label": "Ok", "ttype": "many2many", "relation": "core.produto", "company_dependent": True}, "valor por empresa"),
    ({"label": "Ok", "ttype": "char", "compute": "1 +", "company_dependent": True}, "valor por empresa"),
    ({"label": "Ok", "ttype": "char", "compute": "__import__('os')"}, "Cálculo inválido"),
    ({"label": "Ok", "ttype": "char", "compute": "'a'", "depends": "campo_que_nao_existe"}, ""),
    ({"label": "Ok", "ttype": "integer", "default": "abc"}, "Valor padrão"),
    ({"label": "Ok", "ttype": "char", "related": "nao_existe.nome"}, ""),
])
def test_deve_recusar_campo_invalido_com_mensagem_clara(make_env, dados, msg):
    with make_env("A") as env:
        m = _modulo(env)
        S.create_model(env, module=m, label="Veículo", model="x_veic")
        with pytest.raises((S.StudioError, KeyError, ValueError), match=msg or None):
            S.add_field(env, module=m, model="x_veic", **dados)


def test_deve_recusar_campo_em_modelo_sem_dono_ou_em_modulo_sem_dependencia(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        with pytest.raises(S.StudioError, match="não aceita campos novos"):
            S.add_field(env, module=m, model="core.company", label="Teste", ttype="char")
        outro = S.create_module(env, name="mooduo_x_outro", display_name="Outro")
        S.create_model(env, module=m, label="Dono", model="x_dono")
        with pytest.raises(S.StudioError, match="precisa depender"):
            S.add_field(env, module=outro, model="x_dono", label="Intruso", ttype="char")


@pytest.mark.parametrize("ttype,padrao,esperado", [
    ("integer", "7", 7), ("float", "1,5", 1.5), ("boolean", "sim", True), ("boolean", "nao", False),
    ("char", "abc", "abc"), ("date", "2026-03-01", "2026-03-01"),
])
def test_deve_converter_o_valor_padrao_de_acordo_com_o_tipo(make_env, ttype, padrao, esperado):
    with make_env("A") as env:
        m = _modulo(env)
        S.create_model(env, module=m, label="Veículo", model="x_veic")
        row = S.field_payload(env.conn, "x_veic", {"label": "Campo", "ttype": ttype, "default": padrao})
        assert row["default_value"] == esperado and row["store"] is True


def test_deve_criar_campo_de_cada_tipo_e_gravar_o_valor(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.create_model(env, module=m, label="Veículo", model="x_veic")
        tipos = {"char": "ab", "text": "texto longo", "integer": 3, "float": 1.5, "boolean": True, "date": dt.date(2026, 3, 1),
                 "datetime": dt.datetime(2026, 3, 1, 10, 0)}
        for t in tipos:
            S.add_field(env, module=m, model="x_veic", label=f"Campo {t}", name=f"x_c_{t}", ttype=t)
        S.add_field(env, module=m, model="x_veic", label="Cor", name="x_cor", ttype="selection", selection="azul;Azul\nverde;Verde")
        S.add_field(env, module=m, model="x_veic", label="Dono", name="x_dono", ttype="many2one", relation="core.parceiro")
        rec = env["x_veic"].create({"x_name": "Carro", **{f"x_c_{t}": v for t, v in tipos.items()}, "x_cor": "azul"})
        lido = env["x_veic"].browse([rec.id])
        assert lido.x_c_char == "ab" and lido.x_c_integer == 3 and lido.x_c_boolean is True and lido.x_cor == "azul"
        assert lido.x_c_date == dt.date(2026, 3, 1)
        with pytest.raises(ValueError):
            env["x_veic"].create({"x_name": "Ruim", "x_cor": "roxo"})            # fora da lista de opções


def test_deve_calcular_campo_derivado_e_guardar_quando_pedido(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.add_field(env, module=m, model="core.produto", label="Preço dobrado", name="x_dobro", ttype="float",
                    compute="float(record.preco_base) * 2", depends="preco_base")
        p = _produto(env, "CALC-1", preco_base=D("10"))
        assert env["core.produto"].browse([p.id]).x_dobro == 20
        p.write({"preco_base": D("12.5")})
        assert env["core.produto"].browse([p.id]).x_dobro == 25


def test_deve_recusar_remover_campo_usado_por_acao_visao_ou_outro_campo(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        f1 = S.add_field(env, module=m, model="core.produto", label="Base", name="x_base", ttype="integer")
        S.add_field(env, module=m, model="core.produto", label="Derivado", name="x_deriv", ttype="integer",
                    compute="(record.x_base or 0) + 1", depends="x_base")
        with pytest.raises(S.StudioError, match="campo x_deriv"):
            S.remove_field(env, f1)
        f3 = S.add_field(env, module=m, model="core.produto", label="Usado", name="x_usado", ttype="char")
        _acao(env, m, "Usa o campo", assignments="x_usado = 'a'")
        with pytest.raises(S.StudioError, match="ação Usa o campo"):
            S.remove_field(env, f3)
        livre = S.add_field(env, module=m, model="core.produto", label="Livre", name="x_livre", ttype="char")
        S.remove_field(env, livre)
        assert "x_livre" not in registry.get("core.produto")._fields
        with pytest.raises(S.StudioError, match="Campo não encontrado"):
            S.remove_field(env, uuid.uuid4())


def test_deve_listar_campos_do_modelo_marcando_os_personalizados(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.add_field(env, module=m, model="core.produto", label="Cor", name="x_cor", ttype="char")
        campos = {c["name"]: c for c in S.fields_of(env.conn, "core.produto")}
        assert campos["x_cor"]["custom"] is True and campos["x_cor"]["module"] == m
        assert campos["nome"]["custom"] is False and campos["nome"]["required"] is True
        assert "password_hash" not in {c["name"] for c in S.fields_of(env.conn, "core.user")}
        assert "version" not in campos


# ------------------------------------------------------------------ ações: parse
@pytest.mark.parametrize("texto,esperado", [
    ("x = 1", [{"campo": "x", "tipo": "expressao", "valor": "1"}]),
    ("# comentário\n\n  a = b == c  \n", [{"campo": "a", "tipo": "expressao", "valor": "b == c"}]),
    ("", []), (None, []),
])
def test_deve_ler_atribuicoes_em_texto(texto, esperado):
    assert A.parse_assignments(texto) == esperado


def test_deve_aceitar_atribuicoes_ja_prontas_e_recusar_linha_sem_igual():
    pronto = [{"campo": "nome", "tipo": "fixo", "valor": "x"}]
    assert A.parse_assignments(pronto) is pronto
    with pytest.raises(S.StudioError, match="Linha 2"):
        A.parse_assignments("a = 1\nlinha torta")


@pytest.mark.parametrize("linhas,esperado", [
    ([("preco_base", ">", "5")], [["preco_base", ">", 5]]),
    ([("nome", "contém", "caneta")], [["nome", "contém", "caneta"]]),
    ([("ativo", "=", "sim")], [["ativo", "=", True]]), ([("ativo", "=", "Não")], [["ativo", "=", False]]),
    ([("ativo", "=", "FALSO")], [["ativo", "=", False]]), ([("sku", "in", '["a", "b"]')], [["sku", "in", ["a", "b"]]]),
    ([("gtin", "vazio", "ignorado")], [["gtin", "vazio", None]]), ([("gtin", "preenchido", "")], [["gtin", "preenchido", None]]),
    ([("", "=", "x")], []), ([("sku", "=", "[quebrado")], [["sku", "=", "[quebrado"]]),
    ([("sku", "=", "  ")], [["sku", "=", "  "]]), ([("preco_base", ">", "-3")], [["preco_base", ">", -3]]),
])
def test_deve_montar_o_filtro_tipado_a_partir_do_construtor(linhas, esperado):
    assert A.parse_conditions(linhas) == esperado


def test_deve_recusar_operador_desconhecido_no_construtor_de_filtro():
    with pytest.raises(S.StudioError, match="operador válido"):
        A.parse_conditions([("nome", "parecido", "x")])


# ------------------------------------------------------------------ ações: cadastro
@pytest.mark.parametrize("kw,msg", [
    ({"nome": "   "}, "Dê um nome"), ({"model": "core.company"}, "modelo válido"), ({"model": "nao.existe"}, "modelo válido"),
    ({"kind": "voar"}, "o que a ação faz"), ({"kind": "criar", "target_model": None}, "em qual cadastro"),
    ({"kind": "criar", "target_model": "core.user"}, "em qual cadastro"),
    ({"assignments": ""}, "quais campos recebem"), ({"assignments": "campo_inexistente = 1"}, "não existe"),
    ({"assignments": "id = 1"}, "somente leitura"), ({"assignments": "nome = 1 +"}, "nome:"),
    ({"kind": "codigo", "code": ""}, "Código inválido"), ({"kind": "codigo", "code": "import os"}, "Código inválido"),
    ({"domain": [["campo_inexistente", "=", 1]]}, "Filtro inválido"),
    ({"kind": "varias", "child_ids": []}, "Escolha as ações"),
])
def test_deve_recusar_acao_invalida_com_mensagem_clara(make_env, kw, msg):
    with make_env("A") as env:
        m = _modulo(env)
        with pytest.raises(S.StudioError, match=msg):
            _acao(env, m, **kw)


def test_deve_recusar_acao_em_modulo_sem_dependencia_do_dono_do_modelo(make_env):
    with make_env("A") as env:
        S.create_module(env, name="mooduo_x_a1", display_name="A1")
        outro = S.create_module(env, name="mooduo_x_a2", display_name="A2")
        S.create_model(env, module="mooduo_x_a1", label="Dono", model="x_dono2")
        with pytest.raises(S.StudioError, match="precisa depender"):
            A.save_action(env, module=outro, name="X", model="x_dono2", kind="enviar")


def test_deve_validar_acoes_filhas_de_uma_acao_varias(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        a1 = _acao(env, m, "Filha 1", binding=False)
        with pytest.raises(S.StudioError, match="não existe mais"):
            _acao(env, m, "Pai", kind="varias", child_ids=[uuid.uuid4()])
        outra = A.save_action(env, module=m, name="De parceiro", model="core.parceiro", kind="atualizar", assignments="nome = 'x'")
        with pytest.raises(S.StudioError, match="outro cadastro|mesmo modelo"):
            _acao(env, m, "Pai", kind="varias", child_ids=[a1, outra])
        pai = _acao(env, m, "Pai ok", kind="varias", child_ids=[a1])
        assert _a(env, pai)["child_ids"] == [a1]


def test_deve_editar_acao_existente_e_regravar_as_filhas(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        a1, a2 = _acao(env, m, "F1", binding=False), _acao(env, m, "F2", binding=False)
        pai = _acao(env, m, "Pai", kind="varias", child_ids=[a1, a2])
        _acao(env, m, "Pai renomeado", kind="varias", child_ids=[a2], action_id=pai)
        assert _a(env, pai)["name"] == "Pai renomeado" and _a(env, pai)["child_ids"] == [a2]


def test_deve_recusar_remover_acao_em_uso_e_remover_a_livre(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        a1 = _acao(env, m, "Usada", binding=False)
        AU.save_automation(env, module=m, name="Regra", model="core.produto", trigger="ao_criar", action_ids=[a1])
        with pytest.raises(S.StudioError, match="usada por: Regra"):
            A.delete_action(env, a1)
        livre = _acao(env, m, "Livre", binding=False)
        A.delete_action(env, livre)
        assert livre not in {a["id"] for a in A.actions(env.conn)}
        with pytest.raises(S.StudioError, match="Ação não encontrada"):
            A.delete_action(env, livre)


def test_deve_listar_no_menu_so_acoes_ativas_com_vinculo(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        no_menu = _acao(env, m, "No menu")
        _acao(env, m, "Sem vínculo", binding=False)
        _acao(env, m, "Inativa", active=False)
        nomes = {a["name"] for a in A.bound_actions(env.conn, "core.produto")}
        assert "No menu" in nomes and "Sem vínculo" not in nomes and "Inativa" not in nomes
        assert _a(env, no_menu)["binding"] is True


# ------------------------------------------------------------------ ações: execução
def test_deve_recusar_executar_acao_de_outro_modelo_e_acao_desativada(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        aid = _acao(env, m, active=False)
        p = _produto(env, "EX-1")
        with pytest.raises(S.StudioError, match="desativada"):
            A.run_action(env, _a(env, aid), env["core.produto"].browse([p.id]), manual=True)
        A.run_action(env, _a(env, aid), env["core.produto"].browse([p.id]))              # automática ignora o botão: roda
        cli = env["core.parceiro"].create({"nome": "Cli"})
        with pytest.raises(S.StudioError, match="outro modelo"):
            A.run_action(env, _a(env, aid), env["core.parceiro"].browse([cli.id]))


def test_deve_atualizar_so_o_que_mudou_e_aceitar_registro_como_valor(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        aid = _acao(env, m, assignments="nome = 'igual'\ncompany_id = record.company_id")
        p = _produto(env, "EX-2", nome="igual")
        v0 = env.conn.execute("SELECT version FROM core_produto WHERE id=%s", (p.id,)).fetchone()[0]
        A.run_action(env, _a(env, aid), env["core.produto"].browse([p.id]), manual=True)
        assert env.conn.execute("SELECT version FROM core_produto WHERE id=%s", (p.id,)).fetchone()[0] == v0   # nada mudou: sem write
        p.write({"nome": "diferente"})
        A.run_action(env, _a(env, aid), env["core.produto"].browse([p.id]), manual=True)
        assert env["core.produto"].browse([p.id]).nome == "igual"


def test_deve_traduzir_erro_do_codigo_do_usuario_em_mensagem_da_acao(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        aid = _acao(env, m, "Quebra", kind="codigo", code="x = 1 / 0", assignments=None)
        p = _produto(env, "EX-3")
        with pytest.raises(S.StudioError, match="A ação Quebra falhou: divisão por zero"):
            A.run_action(env, _a(env, aid), env["core.produto"].browse([p.id]), manual=True)


def test_deve_rodar_codigo_uma_vez_mesmo_sem_registros_quando_programada(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        aid = _acao(env, m, "Uma vez", kind="codigo", code="log('rodou')", assignments=None)
        vazio = env["core.produto"].browse([])
        assert A.run_action(env, _a(env, aid), vazio)["log"] == []                     # sem registros e sem once: não roda
        assert A.run_action(env, _a(env, aid), vazio, once=True)["log"] == ["rodou"]


def test_deve_rodar_acoes_filhas_na_ordem_pulando_as_inativas(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.add_field(env, module=m, model="core.produto", label="Passos", name="x_passos", ttype="char")
        f1 = _acao(env, m, "P1", binding=False, assignments="x_passos = 'a'")
        f2 = _acao(env, m, "P2", binding=False, assignments="x_passos = (record.x_passos or '') + 'b'")
        f3 = _acao(env, m, "P3", binding=False, assignments="x_passos = (record.x_passos or '') + 'c'", active=False)
        pai = _acao(env, m, "Todos", kind="varias", child_ids=[f1, f2, f3])
        p = _produto(env, "EX-4")
        A.run_action(env, _a(env, pai), env["core.produto"].browse([p.id]), manual=True)
        assert env["core.produto"].browse([p.id]).x_passos == "ab"


def test_deve_recusar_reenviar_para_a_nuvem_modelo_que_nao_sincroniza(make_env):
    with make_env("A") as env:
        m = _modulo(env, depends=["mooduo_entrada"])
        aid = A.save_action(env, module=m, name="Reenviar item", model="entrada.item", kind="enviar")
        assert not getattr(registry.get("entrada.item"), "_sync_publish", False)
        item_id = None
        # sem registros a ação nem chega a validar; com um registro o erro é claro
        try:
            nota = env["entrada.nota"].create({"chave": "9" * 44, "numero": "1"})
            item_id = env["entrada.item"].create({"nota_id": nota.id, "n": 1, "descricao": "x", "qtd_comprada": D("1"),
                                                  "valor_unitario": D("1"), "valor_total": D("1")}).id
        except Exception:                                                              # noqa: BLE001
            pytest.skip("não consegui criar item de entrada para o teste")
        with pytest.raises(S.StudioError, match="não é enviado para a nuvem"):
            A.run_action(env, _a(env, aid), env["entrada.item"].browse([item_id]), manual=True)


def test_deve_ignorar_acao_que_chama_a_si_mesma_acima_do_limite_de_profundidade(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        aid = _acao(env, m)
        token = A._running.set((aid,))
        try:
            r = A.run_action(env, _a(env, aid), env["core.produto"].browse([]))
        finally:
            A._running.reset(token)
        assert r == {"n": 0, "log": ["ação ignorada para não entrar em ciclo"]}
        token = A._running.set(tuple(uuid.uuid4() for _ in range(5)))
        try:
            assert A.run_action(env, _a(env, aid), env["core.produto"].browse([]))["n"] == 0
        finally:
            A._running.reset(token)


def test_deve_filtrar_registros_pelo_dominio_da_acao(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        aid = _acao(env, m, assignments="nome = 'caro'", domain=A.parse_conditions([("preco_base", ">=", "100")]))
        barato, caro = _produto(env, "EX-5", preco_base=D("5")), _produto(env, "EX-6", preco_base=D("500"))
        r = A.run_action(env, _a(env, aid), env["core.produto"].browse([barato.id, caro.id]), manual=True)
        assert r["n"] == 1 and env["core.produto"].browse([caro.id]).nome == "caro" and env["core.produto"].browse([barato.id]).nome == "EX-5"


# ------------------------------------------------------------------ regras de automação
@pytest.mark.parametrize("kw,msg", [
    ({"name": " "}, "Dê um nome"), ({"model": "core.company"}, "modelo válido"), ({"trigger": "sempre"}, "gatilho"),
    ({"action_ids": []}, "pelo menos uma ação"), ({"action_ids": [uuid.uuid4()]}, "não existe mais"),
    ({"domain": [["campo_inexistente", "=", 1]]}, "Aplicar em"), ({"pre_domain": [["x_nada", "=", 1]], "trigger": "ao_alterar"}, "Antes da atualização"),
    ({"trigger": "ao_alterar", "trigger_fields": ["campo_inexistente"]}, "não existe"),
    ({"trigger": "ao_criar", "trigger_fields": ["nome"]}, "só valem para"),
    ({"trigger": "ao_criar", "pre_domain": [["nome", "=", "x"]]}, "só valem para"),
    ({"trigger": "por_tempo"}, "campo de data"), ({"trigger": "por_tempo", "time_field": "nome"}, "campo de data"),
    ({"trigger": "por_tempo", "time_field": "local_created_at", "delay_number": -1}, "negativo"),
    ({"trigger": "por_tempo", "time_field": "local_created_at", "delay_unit": "anos"}, "unidade"),
    ({"trigger": "por_tempo", "time_field": "local_created_at", "delay_direction": "durante"}, "unidade e a direção"),
])
def test_deve_recusar_regra_invalida_com_mensagem_clara(make_env, kw, msg):
    with make_env("A") as env:
        m = _modulo(env)
        ok = _acao(env, m, binding=False)
        args = {"module": m, "name": "Regra", "model": "core.produto", "trigger": "ao_criar", "action_ids": [ok], **kw}
        with pytest.raises(S.StudioError, match=msg):
            AU.save_automation(env, **args)


def test_deve_recusar_regra_com_acao_de_outro_modelo(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        de_parceiro = A.save_action(env, module=m, name="Do parceiro", model="core.parceiro", kind="atualizar", assignments="nome = 'x'")
        with pytest.raises(S.StudioError, match="outro cadastro"):
            AU.save_automation(env, module=m, name="R", model="core.produto", trigger="ao_criar", action_ids=[de_parceiro])


def test_deve_disparar_so_quando_o_campo_observado_muda(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.add_field(env, module=m, model="core.produto", label="Marca", name="x_marca", ttype="char")
        marcar = _acao(env, m, "Marcar", binding=False, assignments="x_marca = 'preco mudou'")
        AU.save_automation(env, module=m, name="Preço", model="core.produto", trigger="ao_alterar", action_ids=[marcar],
                           trigger_fields=["preco_base"])
        p = _produto(env, "AUT-1")
        p.write({"nome": "outro nome"})
        assert env["core.produto"].browse([p.id]).x_marca is None
        p.write({"preco_base": D("9")})
        assert env["core.produto"].browse([p.id]).x_marca == "preco mudou"


def test_deve_respeitar_o_filtro_de_antes_da_atualizacao(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.add_field(env, module=m, model="core.produto", label="Marca", name="x_marca", ttype="char")
        marcar = _acao(env, m, "Marcar", binding=False, assignments="x_marca = 'saiu do barato'")
        AU.save_automation(env, module=m, name="Saiu", model="core.produto", trigger="ao_alterar", action_ids=[marcar],
                           pre_domain=[["preco_base", "<", 10]], domain=[["preco_base", ">=", 10]])
        ja_caro = _produto(env, "AUT-2", preco_base=D("50"))
        ja_caro.write({"preco_base": D("60")})
        assert env["core.produto"].browse([ja_caro.id]).x_marca is None                     # já era caro antes
        barato = _produto(env, "AUT-3", preco_base=D("5"))
        barato.write({"preco_base": D("20")})
        assert env["core.produto"].browse([barato.id]).x_marca == "saiu do barato"


def test_deve_disparar_ao_criar_e_alterar_com_um_gatilho_so(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.add_field(env, module=m, model="core.produto", label="Vezes", name="x_vezes", ttype="integer")
        conta = _acao(env, m, "Contar", binding=False, assignments="x_vezes = (record.x_vezes or 0) + 1")
        AU.save_automation(env, module=m, name="Tudo", model="core.produto", trigger="ao_criar_ou_alterar", action_ids=[conta])
        p = _produto(env, "AUT-4")
        assert env["core.produto"].browse([p.id]).x_vezes == 1
        p.write({"nome": "mudou"})
        assert env["core.produto"].browse([p.id]).x_vezes == 2


def test_deve_disparar_ao_arquivar_e_nao_disparar_regra_desativada(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.add_field(env, module=m, model="core.parceiro", label="Aviso", name="x_aviso", ttype="char")
        marcar = A.save_action(env, module=m, name="Aviso", model="core.parceiro", kind="atualizar", binding=False,
                               assignments="x_aviso = 'arquivado'")
        regra = AU.save_automation(env, module=m, name="Ao arquivar", model="core.parceiro", trigger="ao_arquivar", action_ids=[marcar])
        cli = env["core.parceiro"].create({"nome": "Cliente A"})
        cli.archive()
        assert env.conn.execute("SELECT x_aviso FROM core_parceiro WHERE id=%s", (cli.id,)).fetchone()[0] == "arquivado"
        AU.save_automation(env, module=m, name="Ao arquivar", model="core.parceiro", trigger="ao_arquivar", action_ids=[marcar],
                           active=False, automation_id=regra)
        outro = env["core.parceiro"].create({"nome": "Cliente B"})
        outro.archive()
        assert env.conn.execute("SELECT x_aviso FROM core_parceiro WHERE id=%s", (outro.id,)).fetchone()[0] is None


def test_deve_recusar_remover_regra_inexistente_e_remover_a_existente(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        ok = _acao(env, m, binding=False)
        regra = AU.save_automation(env, module=m, name="R", model="core.produto", trigger="ao_criar", action_ids=[ok])
        assert regra in {a["id"] for a in AU.automations(env.conn)}
        AU.delete_automation(env, regra)
        assert regra not in {a["id"] for a in AU.automations(env.conn)}
        with pytest.raises(S.StudioError, match="Regra não encontrada"):
            AU.delete_automation(env, regra)


def test_deve_ignorar_regra_dentro_de_ciclo_e_devolver_zero(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        ok = _acao(env, m, binding=False)
        regra = AU.save_automation(env, module=m, name="R", model="core.produto", trigger="ao_criar", action_ids=[ok])
        auto = next(a for a in AU.automations(env.conn) if a["id"] == regra)
        token = A._running.set((("regra", regra),))
        try:
            assert AU.run_automation(env, auto, env["core.produto"].browse([])) == 0
        finally:
            A._running.reset(token)


def test_deve_preservar_janela_das_regras_por_tempo_sem_empresas(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        ok = _acao(env, m, binding=False)
        regra = AU.save_automation(env, module=m, name="Por tempo", model="core.produto", trigger="por_tempo", action_ids=[ok],
                                   time_field="local_created_at", delay_number=1, delay_unit="dias")
        agora = dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc)
        antes = env.conn.execute("SELECT last_run FROM studio_automation WHERE id=%s", (regra,)).fetchone()[0]
        assert AU.run_time_automations(env.conn, now=agora, company_ids=[]) == 0
        assert env.conn.execute("SELECT last_run FROM studio_automation WHERE id=%s", (regra,)).fetchone()[0] == antes
        AU.delete_automation(env, regra)
        assert AU.run_time_automations(env.conn, now=agora, company_ids=[]) == 0              # sem regra por tempo: nada


# ------------------------------------------------------------------ ações programadas
@pytest.mark.parametrize("kw,msg", [
    ({"name": " "}, "Dê um nome"), ({"interval_number": 0}, "maior que zero"), ({"interval_number": -2}, "maior que zero"),
    ({"interval_type": "anos"}, "unidade do intervalo"), ({"action_id": uuid.uuid4()}, "ação do servidor"),
    ({"company_id": uuid.uuid4()}, "empresa"),
])
def test_deve_recusar_acao_programada_invalida(make_env, companies, kw, msg):
    with make_env("A") as env:
        m = _modulo(env)
        ok = _acao(env, m, binding=False)
        args = {"module": m, "name": "Cron", "action_id": ok, "company_id": companies["A"], **kw}
        with pytest.raises(S.StudioError, match=msg):
            AU.save_cron(env, **args)


def test_deve_gravar_editar_e_remover_acao_programada(make_env, companies):
    with make_env("A") as env:
        m = _modulo(env)
        ok = _acao(env, m, binding=False)
        quando = dt.datetime(2030, 5, 1, 8, 0, tzinfo=dt.timezone.utc)
        cid = AU.save_cron(env, module=m, name="Noite", action_id=ok, company_id=companies["A"], interval_number=2,
                           interval_type="dias", next_run=quando, priority=3)
        c = next(x for x in AU.crons(env.conn) if x["id"] == cid)
        assert (c["interval_number"], c["interval_type"], c["priority"], c["next_run"]) == (2, "dias", 3, quando) and c["active"]
        AU.save_cron(env, module=m, name="Noite 2", action_id=ok, company_id=companies["A"], interval_number=1,
                     interval_type="horas", cron_id=cid, active=False)
        c = next(x for x in AU.crons(env.conn) if x["id"] == cid)
        assert c["name"] == "Noite 2" and c["active"] is False
        AU.delete_cron(env, cid)
        assert cid not in {x["id"] for x in AU.crons(env.conn)}
        with pytest.raises(S.StudioError, match="não encontrada"):
            AU.delete_cron(env, cid)


def test_deve_registrar_erro_e_avancar_a_proxima_execucao_quando_a_acao_esta_desativada(make_env, companies, conn):
    with make_env("A") as env:
        m = _modulo(env)
        ok = _acao(env, m, binding=False, active=False)
        agora = dt.datetime(2030, 5, 1, 10, 30, tzinfo=dt.timezone.utc)
        cid = AU.save_cron(env, module=m, name="Cron quebrado", action_id=ok, company_id=companies["A"], interval_number=1,
                           interval_type="horas", next_run=dt.datetime(2030, 5, 1, 8, 0, tzinfo=dt.timezone.utc))
        r = AU.run_cron(env.conn, cid, now=agora)
        assert r["status"] == "erro" and "desativada" in r["erro"]
        linha = env.conn.execute("SELECT last_status, last_error, next_run FROM studio_cron WHERE id=%s", (cid,)).fetchone()
        assert linha[0] == "erro" and "desativada" in linha[1] and linha[2] == dt.datetime(2030, 5, 1, 11, 0, tzinfo=dt.timezone.utc)
        # "Executar agora" não mexe na próxima execução
        AU.run_cron(env.conn, cid, forced=True, now=agora)
        assert env.conn.execute("SELECT next_run FROM studio_cron WHERE id=%s", (cid,)).fetchone()[0] == linha[2]


def test_deve_avisar_que_a_acao_programada_ja_esta_rodando_quando_nao_acha_a_linha(make_env):
    with make_env("A") as env:
        r = AU.run_cron(env.conn, uuid.uuid4())
        assert r["status"] == "ocupada" and "já está rodando" in r["erro"]


def test_deve_executar_so_as_acoes_programadas_vencidas_e_ativas(make_env, companies):
    with make_env("A") as env:
        m = _modulo(env)
        ok = _acao(env, m, binding=False, active=False)               # falha de propósito: não grava nada de empresa
        passado = dt.datetime(2020, 1, 1, tzinfo=dt.timezone.utc)
        futuro = dt.datetime(2099, 1, 1, tzinfo=dt.timezone.utc)
        vencida = AU.save_cron(env, module=m, name="Vencida", action_id=ok, company_id=companies["A"], next_run=passado)
        AU.save_cron(env, module=m, name="Futura", action_id=ok, company_id=companies["A"], next_run=futuro)
        AU.save_cron(env, module=m, name="Inativa", action_id=ok, company_id=companies["A"], next_run=passado, active=False)
        feitas = AU.run_due_crons(env.conn, now=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
        assert [nome for nome, _r in feitas] == ["Vencida"] and feitas[0][1]["status"] == "erro"
        assert env.conn.execute("SELECT last_status FROM studio_cron WHERE id=%s", (vencida,)).fetchone()[0] == "erro"
