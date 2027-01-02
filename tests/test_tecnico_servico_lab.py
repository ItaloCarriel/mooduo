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
        cached.write({"defeito": "QA alteração preexistente"})
        cached.write({"defeito": "Outra"})
        lote_cached = M.browse([minha.id, outra.id])
        A = actor["svc.anexo"]
        anexos = []
        for os in (minha, outra):
            aid = uuid4()
            env.conn.execute("INSERT INTO svc_anexo(id,company_id,ordem_id,tipo,arquivo,legenda) "
                             "VALUES (%s,%s,%s,'documento',%s,'QA')",
                             (aid, a, os.id, b"%PDF-1.4 QA"))
            anexos.append(aid)
        anexos_lote = A.browse(anexos)
        anexo_outra = A.browse([anexos[1]])
        assert anexo_outra
        anexo_outra.write({"legenda": "QA anterior"})
        anexo_outra.write({"legenda": "QA"})
        # A FK simples permitia anexar documento à OS alheia.
        temporario = A.create({"ordem_id": outra.id, "tipo": "documento", "arquivo": b"%PDF-1.4 QA"})
        temporario.unlink()
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        assert set(M.browse(ids).ids) == {minha.id, equipe.id}
        assert M.search_count(Filter.in_("id", ids)) == 2
        assert not M.browse([outra.id, estrangeira])
        assert A.browse(anexos).ids == [anexos[0]]
        from mooduo.addons.mooduo_service import execucao as EX

        for vals in ({"ordem_id": outra.id}, {"ordem_id": estrangeira},
                     {"ordem_id": minha.id, "company_id": b}):
            with pytest.raises(AccessError, match="anexos desta OS"):
                A.create({"tipo": "documento", "arquivo": b"%PDF-1.4 QA", **vals})
        with pytest.raises(AccessError, match="anexos desta OS"):
            A.create_batch([{"ordem_id": minha.id, "arquivo": b"%PDF-1.4 QA"},
                            {"ordem_id": outra.id, "arquivo": b"%PDF-1.4 QA"}])
        with pytest.raises(AccessError, match="inacessíveis para alteração"):
            anexo_outra.write({"legenda": "QA negado"})
        with pytest.raises(AccessError, match="inacessíveis para alteração"):
            anexo_outra._do_write({"legenda": "QA negado"}, "alterado")
        with pytest.raises(AccessError, match="inacessíveis para arquivamento"):
            anexos_lote.unlink()
        with pytest.raises(AccessError, match="anexos desta OS"):
            A.browse([anexos[0]]).write({"ordem_id": outra.id})
        with actor.acesso.sistema(), pytest.raises(AccessError, match="anexos desta OS"):
            A.create({"ordem_id": outra.id, "arquivo": b"%PDF-1.4 QA"})
        novo = EX.adicionar_anexo(actor, M.browse([minha.id]), b"%PDF-1.4 QA", tipo="documento")
        novo.write({"legenda": "QA permitido"})
        assert A.browse(novo.ids).legenda == "QA permitido"
        EX.remover_anexo(actor, novo)
        assert not A.browse(novo.ids)
        assert A.browse([anexos[0]])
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

        def injetar_pai_anexo(registros, vals):
            if registros._name == "svc.anexo":
                vals["ordem_id"] = outra.id

        pre_write_hooks.append(injetar_pai_anexo)
        try:
            with pytest.raises(AccessError, match="anexos desta OS"):
                A.browse([anexos[0]]).write({"legenda": "QA hook negado"})
        finally:
            pre_write_hooks.remove(injetar_pai_anexo)
        assert A.browse([anexos[0]]).ordem_id == minha.id
        assert A.browse([anexos[0]]).legenda == "QA"

        chamadas = []

        def registrar_hook(registros, vals):
            if registros._name == "svc.ordem":
                chamadas.append(registros.ids)

        pre_write_hooks.append(registrar_hook)
        try:
            with pytest.raises(AccessError, match="inacessíveis para alteração"):
                cached.write({"defeito": "QA não autorizado"})
            with pytest.raises(AccessError, match="inacessíveis para alteração"):
                cached._do_write({"defeito": "QA não autorizado"}, "alterado")
            with pytest.raises(AccessError, match="inacessíveis para alteração"):
                lote_cached.write({"defeito": "QA lote não autorizado"})
            with actor.acesso.interno(), pytest.raises(AccessError, match="inacessíveis para alteração"):
                cached.write({"defeito": "QA não autorizado"})
            assert not chamadas
            # Uma ação de execução em OS própria não perde a permissão de mutação.
            M.browse([minha.id]).write({"horas": 1})
            assert M.browse([minha.id]).horas == 1
            assert chamadas
        finally:
            pre_write_hooks.remove(registrar_hook)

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
        # Revogação de associação na mesma sessão: leitura e mutação não usam cache do vínculo.
        cached_equipe = M.browse([equipe.id])
        voltar(env)
        env.conn.execute("DELETE FROM svc_ordem_tecnico WHERE id=%s", (link,))
        actor.apply_db_context()
        assert M.browse(ids).ids == [minha.id]
        assert not I.browse(item_ids[1:])
        with pytest.raises(AccessError, match="inacessíveis para alteração"):
            cached_equipe.write({"defeito": "QA vínculo revogado"})
        voltar(env)
        assert env["svc.ordem"].browse([outra.id]).defeito == "Outra"
        assert env["svc.ordem"].browse([equipe.id]).defeito == "Equipe"
        assert env.conn.execute("SELECT ordem_id, legenda FROM svc_anexo WHERE id=%s",
                                (anexos[1],)).fetchone() == (outra.id, "QA")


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


@pytest.mark.parametrize("perm", ["read", "write", "unlink"])
@pytest.mark.parametrize("nome", ["svc.ordem", "svc.anexo", "svc.apontamento", "svc.ordem_check"])
def test_regra_do_cabecalho_preserva_acl_e_escopo(monkeypatch, perm, nome):
    from mooduo.orm.model import Model

    acesso = Mock()
    acesso.dominio.return_value = Filter.TRUE
    env = NS(conn=Mock(), user_id="u", company_id="A", company_ids=["A"], acesso=acesso)
    model = NS(_name=nome, env=env, _rule_domain=lambda: Filter.TRUE)
    monkeypatch.setattr(T, "modo_lab", lambda _: True)
    sql, params = compile_domain(Model._regra_final(model, perm), {})
    acesso.exigir.assert_called_once_with(nome, perm)
    acesso.dominio.assert_called_once_with(model, perm)
    assert f"os.id={'t.id' if nome == 'svc.ordem' else 't.ordem_id'}" in sql
    assert params == ["u", "A", "A"]
    monkeypatch.setattr(T, "modo_lab", lambda _: False)
    _, params = compile_domain(Model._regra_final(model, perm), {})
    assert not params


@pytest.mark.parametrize(("nome", "rotulo"), [("svc.anexo", "anexos desta OS"), ("svc.apontamento", "apontamentos desta OS"), ("svc.ordem_check", "checklist desta OS")])
def test_pai_execucao_requer_escopo_e_empresa_parametrizados(monkeypatch, nome, rotulo):
    cid, oid, uid = uuid4(), uuid4(), uuid4()
    pai = Mock()
    pai._regra_final.return_value = Filter.TRUE
    pai._base_domain.return_value = Filter.TRUE
    pai._column_types.return_value = {"id": "uuid", "company_id": "uuid"}
    env = MagicMock()
    env.user_id, env.company_id, env.company_ids = uid, cid, [cid]
    env.__getitem__.return_value = pai
    model = NS(_name=nome, env=env)
    monkeypatch.setattr(T, "modo_lab", lambda _: True)
    env.conn.execute.return_value.fetchone.return_value = (oid,)
    T.conferir_pais_execucao(model, [{"ordem_id": oid}, {"ordem_id": oid, "company_id": cid}])
    pai._regra_final.assert_called_once_with("read")
    consulta, params = env.conn.execute.call_args.args
    assert "FOR SHARE OF t" in consulta and str(oid) not in consulta
    assert params == [oid, cid]
    with pytest.raises(AccessError, match=rotulo):
        T.conferir_pais_execucao(model, [{"ordem_id": oid, "company_id": uuid4()}])
    with pytest.raises(AccessError, match=rotulo):
        T.conferir_pais_execucao(model, [{"ordem_id": "inválido"}])
    env.conn.execute.return_value.fetchone.return_value = None
    with pytest.raises(AccessError, match=rotulo):
        T.conferir_pais_execucao(model, [{"ordem_id": oid}])
    env.conn.execute.reset_mock()
    env.user_id = None
    T.conferir_pais_execucao(model, [{"ordem_id": oid}])
    env.conn.execute.assert_not_called()


def test_apontamentos_origem_destino_e_horas_nativas(make_env, companies, monkeypatch):
    """A ACL ampla não autoriza editar ou mover apontamento de outra OS."""
    import datetime as dt

    from mooduo import clock
    from mooduo.addons.mooduo_service import execucao as EX
    from mooduo.orm.registry import pre_write_hooks
    from tests.msg_helpers import como, os_, tecnico, voltar

    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with make_env("A", allowed="AB") as env:
        b = companies["B"]
        uid, func = tecnico(env, "qa.apontamento." + uuid4().hex[:8])
        env.conn.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (uid,b))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid,"QA horas","qa-horas-"+gid.hex[:8]))
        for m in ("svc.ordem", "svc.apontamento", "svc.ordem_tecnico"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                             "VALUES (%s,%s,%s,true,true,true,true)",(uuid4(),gid,m))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",(uid,gid))
        propria = os_(env,"Horas próprias",funcionario_id=func.id)
        alheia = os_(env,"Horas alheias")
        env["svc.tipo"].browse([propria.tipo_id]).write({"usa_apontamento":True})
        estrangeira=uuid4()
        env.conn.execute("INSERT INTO svc_ordem(id,company_id,defeito) VALUES (%s,%s,'QA outra empresa')",(estrangeira,b))
        actor=como(env,uid)
        P=actor["svc.apontamento"]
        now=clock.now()
        inicio=now-dt.timedelta(minutes=30)
        # Reproduz a mutação legítima no código anterior (só banco sintético).
        alheio=P.create({"ordem_id":alheia.id,"tecnico_id":func.id,"inicio":inicio,"fim":now,"observacao":"QA"})
        alheio.write({"observacao":"QA anterior"})
        alheio.write({"observacao":"QA"})
        proprio=P.create({"ordem_id":propria.id,"tecnico_id":func.id,"inicio":inicio,"fim":now})
        lote=P.browse([proprio.id,alheio.id])
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB","1")
        assert P.browse([proprio.id,alheio.id]).ids==[proprio.id]
        assert actor["svc.ordem"].browse([propria.id]).tempo_gasto=="0h30"
        chamadas=[]

        def registrar_hook(records, vals):
            if records._name=="svc.apontamento":
                chamadas.append(records.ids)

        pre_write_hooks.append(registrar_hook)
        try:
            for vals in ({"ordem_id":alheia.id},{"ordem_id":estrangeira},
                         {"ordem_id":propria.id,"company_id":b}):
                with pytest.raises(AccessError,match="apontamentos desta OS"):
                    P.create({"inicio":inicio,"fim":now,**vals})
            with pytest.raises(AccessError,match="apontamentos desta OS"):
                P.create_batch([{"ordem_id":propria.id,"inicio":inicio,"fim":now},
                                {"ordem_id":alheia.id,"inicio":inicio,"fim":now}])
            with actor.acesso.sistema(), pytest.raises(AccessError,match="apontamentos desta OS"):
                P.create({"ordem_id":alheia.id,"inicio":inicio,"fim":now})
            # Mesmo destino autorizado não libera a origem proibida.
            with pytest.raises(AccessError,match="inacessíveis para alteração"):
                alheio.write({"ordem_id":propria.id,"observacao":"Mover"})
            with pytest.raises(AccessError,match="inacessíveis para alteração"):
                alheio._do_write({"observacao":"QA negado"},"alterado")
            with pytest.raises(AccessError,match="inacessíveis para alteração"):
                lote.write({"observacao":"QA lote negado"})
            with pytest.raises(AccessError,match="inacessíveis para arquivamento"):
                lote.unlink()
            with pytest.raises(AccessError,match="apontamentos desta OS"):
                proprio.write({"ordem_id":alheia.id})
            assert not chamadas
        finally:
            pre_write_hooks.remove(registrar_hook)

        def injetar_pai(records, vals):
            if records._name=="svc.apontamento":
                vals["ordem_id"]=alheia.id

        pre_write_hooks.append(injetar_pai)
        try:
            with pytest.raises(AccessError,match="apontamentos desta OS"):
                proprio.write({"observacao":"QA hook negado"})
        finally:
            pre_write_hooks.remove(injetar_pai)
        assert P.browse([proprio.id]).ordem_id==propria.id
        # Caminho nativo de apontamento continua calculando as horas na OS autorizada.
        novo=EX.iniciar_apontamento(actor,actor["svc.ordem"].browse([propria.id]),func.id)
        novo.write({"inicio":novo.inicio-dt.timedelta(minutes=60)})
        EX.parar_apontamento(actor,actor["svc.ordem"].browse([propria.id]))
        assert actor["svc.ordem"].browse([propria.id]).tempo_gasto=="1h30"
        assert float(actor["svc.ordem"].browse([propria.id]).horas)==1.5
        assert P.search_count(Filter.eq("ordem_id",propria.id))==2
        voltar(env)
        assert env.conn.execute("SELECT ordem_id,observacao,minutos FROM svc_apontamento WHERE id=%s",(alheio.id,)).fetchone()==(alheia.id,"QA",30)
        assert env["svc.ordem"].browse([alheia.id]).tempo_gasto=="0h30"


def test_checklist_origem_destino_e_operacao_nativa(make_env, companies, monkeypatch):
    """A ACL ampla não autoriza alterar checklist de uma OS fora do escopo."""
    from mooduo.addons.mooduo_service import servico as S
    from mooduo.orm.registry import pre_write_hooks
    from tests.msg_helpers import como, os_, tecnico, voltar

    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with make_env("A", allowed="AB") as env:
        b = companies["B"]
        uid, func = tecnico(env, "qa.checklist." + uuid4().hex[:8])
        env.conn.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (uid, b))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA checklist", "qa-checklist-" + gid.hex[:8]))
        for m in ("svc.ordem", "svc.ordem_check", "svc.checklist"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                             "VALUES (%s,%s,%s,true,true,true,true)", (uuid4(), gid, m))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gid))
        propria = os_(env, "Checklist próprio", funcionario_id=func.id)
        alheia = os_(env, "Checklist alheio")
        estrangeira = uuid4()
        env.conn.execute("INSERT INTO svc_ordem(id,company_id,defeito) VALUES (%s,%s,'QA outra empresa')",
                         (estrangeira, b))
        actor = como(env, uid)
        C = actor["svc.ordem_check"]
        alheio = C.create({"ordem_id": alheia.id, "descricao": "QA alheio"})
        alheio.write({"feito": True})
        alheio.write({"feito": False})
        proprio = C.create({"ordem_id": propria.id, "descricao": "QA próprio"})
        lote = C.browse([proprio.id, alheio.id])
        temporario = C.create({"ordem_id": alheia.id, "descricao": "QA temporário"})
        temporario.unlink()
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        assert C.browse([proprio.id, alheio.id]).ids == [proprio.id]
        chamadas = []

        def registrar_hook(records, vals):
            if records._name == "svc.ordem_check":
                chamadas.append(records.ids)

        pre_write_hooks.append(registrar_hook)
        try:
            for vals in ({"ordem_id": alheia.id}, {"ordem_id": estrangeira},
                         {"ordem_id": propria.id, "company_id": b}):
                with pytest.raises(AccessError, match="checklist desta OS"):
                    C.create({"descricao": "QA negado", **vals})
            with pytest.raises(AccessError, match="checklist desta OS"):
                C.create_batch([{"ordem_id": propria.id, "descricao": "QA lote"},
                                {"ordem_id": alheia.id, "descricao": "QA lote negado"}])
            with actor.acesso.sistema(), pytest.raises(AccessError, match="checklist desta OS"):
                C.create({"ordem_id": alheia.id, "descricao": "QA negado"})
            with pytest.raises(AccessError, match="inacessíveis para alteração"):
                alheio.write({"ordem_id": propria.id, "feito": True})
            with pytest.raises(AccessError, match="inacessíveis para alteração"):
                alheio._do_write({"feito": True}, "alterado")
            with pytest.raises(AccessError, match="inacessíveis para alteração"):
                lote.write({"feito": True})
            with pytest.raises(AccessError, match="inacessíveis para arquivamento"):
                lote.unlink()
            with pytest.raises(AccessError, match="checklist desta OS"):
                proprio.write({"ordem_id": alheia.id})
            assert not chamadas
        finally:
            pre_write_hooks.remove(registrar_hook)

        def injetar_pai(records, vals):
            if records._name == "svc.ordem_check":
                vals["ordem_id"] = alheia.id

        pre_write_hooks.append(injetar_pai)
        try:
            with pytest.raises(AccessError, match="checklist desta OS"):
                proprio.write({"feito": True})
        finally:
            pre_write_hooks.remove(injetar_pai)
        assert C.browse([proprio.id]).ordem_id == propria.id
        assert not C.browse([proprio.id]).feito
        # Mesmo caminho de geração e marcação usado pelas telas nativas.
        S.abrir_checklist(actor, actor["svc.ordem"].browse([propria.id]))
        itens = C.search(Filter.eq("ordem_id", propria.id))
        assert len(itens) > 1
        proprio.write({"feito": True})
        assert C.browse([proprio.id]).feito
        proprio.unlink()
        assert not C.browse([proprio.id])
        voltar(env)
        assert env.conn.execute("SELECT ordem_id,feito FROM svc_ordem_check WHERE id=%s",
                                (alheio.id,)).fetchone() == (alheia.id, False)


def test_eventos_da_os_nao_sao_editaveis_pelo_usuario_lab(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_service import servico as S
    from tests.msg_helpers import como, os_, tecnico, voltar

    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with make_env("A", allowed="AB") as env:
        uid, func = tecnico(env, "qa.evento." + uuid4().hex[:8])
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA eventos", "qa-eventos-" + gid.hex[:8]))
        for m in ("svc.ordem", "svc.evento"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                             "VALUES (%s,%s,%s,true,true,true,true)", (uuid4(), gid, m))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gid))
        minha = os_(env, "Minha", funcionario_id=func.id)
        outra = os_(env, "Outra")
        outra.write({"item_ids": [("create", {"descricao": "QA suporte", "tipo": "servico",
                                              "quantidade": 1, "preco_unitario": 10})]})
        pedido = S.pedir_aprovacao(env, env["svc.ordem"].browse([outra.id]))
        actor = como(env, uid)
        E = actor["svc.evento"]
        vals = {"ordem_id": minha.id, "tipo": "aprovacao", "descricao": "QA falso", "usuario": "QA falso"}
        anterior = E.create(vals)
        anterior.write({"descricao": "QA editado"})
        assert anterior.descricao == "QA editado"
        anterior.unlink()
        cached = E.search(Filter.eq("ordem_id", outra.id), limit=1)
        assert cached
        proprio = E.search(Filter.eq("ordem_id", minha.id), limit=1)
        original = proprio.descricao
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        assert not E.browse(cached.ids)
        for row in (vals, {**vals, "ordem_id": outra.id}):
            with pytest.raises(AccessError, match="linha do tempo"):
                E.create(row)
        with pytest.raises(AccessError, match="linha do tempo"):
            E.create_batch([vals, {**vals, "ordem_id": outra.id}])
        with pytest.raises(AccessError, match="linha do tempo"):
            E._create_batch_vals([vals])
        for rec in (proprio, cached):
            with pytest.raises(AccessError, match="linha do tempo"):
                rec.write({"descricao": "QA falso"})
            with pytest.raises(AccessError, match="linha do tempo"):
                rec._do_write({"ordem_id": outra.id}, "alterado")
            with pytest.raises(AccessError, match="linha do tempo"):
                rec.unlink()
        with actor.acesso.sistema(), pytest.raises(AccessError, match="linha do tempo"):
            E.create(vals)
        with pytest.raises(AccessError, match="linha do tempo"):
            actor["svc.ordem"].browse([minha.id]).write({"evento_ids": [("create", vals)]})
        assert E.browse(proprio.ids).descricao == original
        # Abertura e troca de situação continuam gravadas pelo gancho nativo.
        ag = actor["svc.situacao"].search(Filter.eq("codigo", "oficina_aguardando"), limit=1)
        S.mudar_situacao(actor, actor["svc.ordem"].browse([minha.id]), ag.id)
        assert E.search(Filter.and_(Filter.eq("ordem_id", minha.id),
                                    Filter.eq("descricao", "Situação: Aguardando aprovação")))
        # A gravação nativa continua derivando autor e horário, inclusive nos ganchos do sistema.
        S.registrar_evento(actor, minha.id, "teste", "QA legítimo")
        nativo = E.search(Filter.eq("descricao", "QA legítimo"))
        assert len(nativo.ids) == 1 and nativo.usuario and nativo.quando
        voltar(env)
        assert env.conn.execute("SELECT count(*) FROM svc_evento WHERE descricao='QA falso'").fetchone()[0] == 0
        assert env.conn.execute("SELECT count(*) FROM msg_mensagem WHERE origem_modelo='svc.evento' "
                                "AND origem_id=%s AND corpo='QA legítimo'", (nativo.id,)).fetchone()[0] == 1
        S.registrar_evento(env, outra.id, "teste", "QA sistema")
        assert env["svc.evento"].search(Filter.eq("descricao", "QA sistema"))
        # Resposta pública já autenticada pelo token, sem usuário interno.
        S.responder_aprovacao(env, pedido.token, True, "QA cliente")
        assert env["svc.evento"].search(Filter.eq("descricao", "Orçamento aprovado por QA cliente"))
        assert S.aprovada(env, env["svc.ordem"].browse([outra.id]))
