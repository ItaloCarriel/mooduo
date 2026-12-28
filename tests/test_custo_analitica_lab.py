"""Analítica e contador interno isolados por empresa, sem emitir fatura."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O, registry
from mooduo.orm import custo_studio_lab as ST
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.orm.safe_api import SafeModel
from mooduo.orm.safe_eval import SandboxError
from mooduo.web import custo_exportacao_lab as EX


def test_analitica_acl_venda_e_contador_interno(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_fatura.servico import _maior_analitica

    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        ea, eb = env.with_company(a), env.with_company(b)
        va = ea["venda.pedido"].create({"nome": "QA pedido A"})
        vb = eb["venda.pedido"].create({"nome": "QA pedido B"})
        aa = ea["fin.analitica"].create({"nome": "ET900001 - QA A", "venda_id": va.id})
        av = ea["fin.analitica"].create({"nome": "ET900002 - QA órfã"})
        ax = ea["fin.analitica"].create({"nome": "ET900003 - QA vínculo antigo"})
        ab = eb["fin.analitica"].create({"nome": "ET999999 - QA B", "venda_id": vb.id})
        ea.conn.execute("UPDATE fin_analitica SET venda_id=%s WHERE id=%s", (vb.id, ax.id))
        ids = [aa.id, av.id, ax.id, ab.id]
        u = env["core.user"].create({"nome": "QA Analítica", "login": "lab.ana." + uuid4().hex[:10],
                "company_id": a, "company_ids": [a, b], "nova_senha": "descartavel-analitica-lab"})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (u.id,))
        grupo = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "QA Analítica", "qa-an-" + uuid4().hex[:8]))
        for modelo in ("fin.analitica", "venda.pedido"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, modelo))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (u.id, grupo))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        actor = Environment(env.conn, user_id=u.id, company_id=a, company_ids=[a, b], node_id=env.node_id)
        for grant in (False, True):
            if grant:
                for k in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (u.id, gids[k]))
            actor.apply_db_context()
            M = actor["fin.analitica"]
            dom = Filter.in_("id", ids)
            assert set(M.search(dom).ids) == {aa.id, av.id} and M.search_count(dom) == 2
            assert {r["id"] for r in M.browse(ids).read()} == {aa.id, av.id}
            assert all(set(r) <= {"id", "company_id", "ativo"} for r in M.browse(ids).read())
            assert ST.ativo(M)
            assert all(not EX.caminho_permitido(actor, registry.get(M._name), n) for n in M._fields)
            with pytest.raises(SandboxError):
                SafeModel(actor, M._name, writable=True)._create({})
            # Mesmo com um vínculo legado ilegível, o número da empresa
            # não pode ser reutilizado, e B não entra no contador de A.
            assert _maior_analitica(actor) == 900003
            env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model=%s",
                         (grupo, "venda.pedido"))
        actor = Environment(env.conn, user_id=u.id, company_id=a, company_ids=[a, b], node_id=env.node_id)
        actor.apply_db_context()
        with pytest.raises(AccessError):
            actor["fin.analitica"].search_count(Filter.in_("id", ids))
        assert _maior_analitica(actor) == 900003
        env.apply_db_context()
