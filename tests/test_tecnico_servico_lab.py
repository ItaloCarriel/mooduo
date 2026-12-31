"""A consulta genérica não contorna o escopo de OS do técnico."""
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Filter
from mooduo.orm import tecnico_servico_lab as T
from mooduo.orm.domain import compile_domain


@pytest.mark.parametrize("nome", sorted(T.MODELOS))
def test_dominio_fixo_e_parametrizado(monkeypatch, nome):
    env = NS(conn=Mock(), user_id="u", company_id="A", company_ids=["A", "B"])
    model = NS(_name=nome, env=env)
    monkeypatch.setattr(T, "modo_lab", lambda _: True)
    sql, params = compile_domain(T.dominio_leitura(model), {})
    assert params == ["u", "A", "A"]
    assert "uc.company_id=t.company_id" in sql
    assert "ot.company_id=os.company_id" in sql
    assert f"os.id={'t.id' if nome == 'svc.ordem' else 't.ordem_id'}" in sql
    assert "p.tecnico_id IS NOT NULL" in sql
    env.company_ids = ["B"]
    assert T.dominio_leitura(model) == Filter.in_("id", [])
    env.user_id = None
    assert T.dominio_leitura(model) == Filter.TRUE
    env.user_id = "u"
    monkeypatch.setattr(T, "modo_lab", lambda _: False)
    assert T.dominio_leitura(model) == Filter.TRUE


def test_tecnico_consulta_orm_e_linhas_na_empresa_ativa(make_env, companies, monkeypatch):
    from tests.msg_helpers import como, os_, tecnico, voltar

    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        uid, func = tecnico(env, "qa.escopo." + uuid4().hex[:8])
        env.conn.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (uid, b))
        # ACL ampla proposital: o domínio deve impedir a leitura mesmo se o grupo permite.
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA escopo", "qa-escopo-" + gid.hex[:8]))
        for m in T.MODELOS:
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                             "VALUES (%s,%s,%s,true,true,true,true)", (uuid4(), gid, m))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gid))
        minha = os_(env, "Responsável", funcionario_id=func.id)
        equipe = os_(env, "Equipe")
        outra = os_(env, "Outra")
        # A associação de equipe é materializada sem acionar os efeitos da OS.
        link = uuid4()
        env.conn.execute("INSERT INTO svc_ordem_tecnico(id,company_id,ordem_id,tecnico_id) VALUES (%s,%s,%s,%s)",
                         (link, a, equipe.id, func.id))
        item_ids = []
        for os in (minha, equipe, outra):
            item = uuid4()
            env.conn.execute("INSERT INTO svc_item(id,company_id,ordem_id,descricao,quantidade,preco_unitario) "
                             "VALUES (%s,%s,%s,'QA',1,10)", (item, a, os.id))
            item_ids.append(item)
        estrangeira = uuid4()
        env.conn.execute("INSERT INTO svc_ordem(id,company_id,defeito) VALUES (%s,%s,'Outra empresa')",
                         (estrangeira, b))
        ids = [minha.id, equipe.id, outra.id, estrangeira]
        actor = como(env, uid)
        M, I = actor["svc.ordem"], actor["svc.item"]
        assert set(M.browse(ids).ids) == set(ids)  # evidencia o bypass anterior
        E = actor["svc.ordem_tecnico"]
        anterior = E.create({"ordem_id": outra.id, "tecnico_id": func.id})
        anterior.unlink()
        cached = M.browse([outra.id])
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        assert set(M.browse(ids).ids) == {minha.id, equipe.id}
        assert M.search_count(Filter.in_("id", ids)) == 2
        assert not M.browse([outra.id, estrangeira])
        assert set(I.browse(item_ids).ids) == set(item_ids[:2])
        assert I.search_count(Filter.in_("id", item_ids)) == 2
        assert I.sum_of("preco_unitario", Filter.in_("id", item_ids)) == 20
        with actor.acesso.interno():
            assert not M.browse([outra.id])
        # Uma ACL ampla não pode fabricar o vínculo que libera a leitura.
        with pytest.raises(AccessError, match="responsáveis ou a equipe"):
            E.create({"ordem_id": outra.id, "tecnico_id": func.id})
        with pytest.raises(AccessError, match="responsáveis ou a equipe"):
            E.browse([link]).write({"ordem_id": outra.id})
        with pytest.raises(AccessError, match="responsáveis ou a equipe"):
            E.browse([link]).unlink()
        with pytest.raises(AccessError, match="responsáveis ou a equipe"):
            cached._do_write({"funcionario_id": func.id}, "alterado")
        with pytest.raises(AccessError, match="responsáveis ou a equipe"):
            M.browse([minha.id]).write({"tecnico_ids": [("create", {"tecnico_id": func.id})]})
        with actor.acesso.sistema(), pytest.raises(AccessError, match="responsáveis ou a equipe"):
            E.create({"ordem_id": outra.id, "tecnico_id": func.id})
        from mooduo.orm.registry import pre_write_hooks

        def injetar(registros, vals):
            if registros._name == "svc.ordem":
                vals["funcionario_id"] = None

        pre_write_hooks.append(injetar)
        try:
            with pytest.raises(AccessError, match="responsáveis ou a equipe"):
                M.browse([minha.id]).write({"defeito": "Não deve persistir"})
        finally:
            pre_write_hooks.remove(injetar)
        assert M.browse([minha.id]).funcionario_id == func.id
        assert M.browse([minha.id]).defeito == "Responsável"
        assert not M.browse([outra.id])
        # Revogação de associação na mesma sessão: a próxima consulta não usa cache do papel/vínculo.
        voltar(env)
        env.conn.execute("DELETE FROM svc_ordem_tecnico WHERE id=%s", (link,))
        actor.apply_db_context()
        assert M.browse(ids).ids == [minha.id]
        assert not I.browse(item_ids[1:])
        voltar(env)


@pytest.mark.parametrize(("nome", "vals", "criacao"), [
    ("svc.ordem_tecnico", {"ordem_id": "x"}, True),
    ("svc.ordem_tecnico", {}, False),
    ("svc.ordem", {"funcionario_id": "x"}, False),
    ("svc.ordem", {"tecnico_ids": []}, False),
    ("svc.ordem", {"company_id": "B"}, False),
])
def test_vinculo_rele_papel_e_nao_confia_em_contexto(monkeypatch, nome, vals, criacao):
    env = NS(conn=Mock(), user_id="u", company_id="A", company_ids=["A", "B"])
    model = MagicMock()
    model._name, model.env = nome, env
    model.__iter__ = Mock(return_value=iter([NS(company_id="A")]))
    monkeypatch.setattr(T, "modo_lab", lambda _: True)
    consulta = env.conn.execute.return_value.fetchone
    consulta.return_value = (False, True)
    with pytest.raises(AccessError, match="responsáveis ou a equipe"):
        T.conferir_vinculo(model, vals, criacao=criacao)
    assert env.conn.execute.call_args.args[1][1:] == ("u", "A")
    assert "p.ativo" in env.conn.execute.call_args.args[0]
    consulta.return_value = None
    with pytest.raises(AccessError):
        T.conferir_vinculo(model, vals, criacao=criacao)
    consulta.return_value = (False, False)
    T.conferir_vinculo(model, vals, criacao=criacao)
    consulta.return_value = (True, True)
    T.conferir_vinculo(model, vals, criacao=criacao)
    env.user_id = None
    consulta.return_value = (False, True)
    T.conferir_vinculo(model, vals, criacao=criacao)


def test_vinculo_nao_interfere_nas_acoes_de_execucao(monkeypatch):
    env = NS(conn=Mock(), user_id="u", company_id="A", company_ids=["A"])
    model = NS(_name="svc.ordem", env=env)
    monkeypatch.setattr(T, "modo_lab", lambda _: True)
    T.conferir_vinculo(model, {"situacao_id": "s", "horas": 1, "tempo_gasto": "1h"})
    model._name = "svc.anexo"
    T.conferir_vinculo(model, {"ordem_id": "x"}, criacao=True)
    env.conn.execute.assert_not_called()
