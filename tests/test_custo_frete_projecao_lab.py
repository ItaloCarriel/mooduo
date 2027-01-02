"""Metadados de frete em banco descartável; sem emissão, compra ou transmissão."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O, registry
from mooduo.orm import custo_entrada_lab as E, custo_studio_lab as ST
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.orm.safe_api import SafeModel
from mooduo.orm.safe_eval import SandboxError
from mooduo.web import custo_exportacao_lab as EX


def test_frete_empresa_ativa_acl_e_rastreio(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_frete.logistica import viagem_em_andamento_da_placa

    with make_env("A", allowed="AB") as env:
        ids = {m: [] for m in E.MODELOS_FRETE}
        placas = []
        for cid in (companies["A"], companies["B"]):
            e = env.with_company(cid)
            placa = ("QAA" if not placas else "QAB") + str(uuid4().int % 10000).zfill(4)
            placas.append(placa)
            veic = e["frete.veiculo"].create({"placa": placa})
            v = e["frete.viagem"].create({"nome": "QA viagem", "estado": "emitida", "veiculo_id": veic.id,
                                         "valor_frete": 123, "valor_carga": 456, "pix": "QA-segredo"})
            c = e["frete.conhecimento"].create({"nome": "QA ficha", "valor_frete": 123, "pedagio": 45})
            ids["frete.viagem"].append(v.id)
            ids["frete.conhecimento"].append(c.id)
            ids["frete.viagem_doc"].append(e["frete.viagem_doc"].create({"viagem_id": v.id, "valor": 89}).id)
            ids["frete.conhecimento_doc"].append(e["frete.conhecimento_doc"].create(
                {"conhecimento_id": c.id, "valor": 89}).id)
            ids["frete.vale_pedagio"].append(e["frete.vale_pedagio"].create(
                {"viagem_id": v.id, "valor_estimado": 45}).id)
        u = env["core.user"].create({"nome": "QA Frete", "login": "lab.frete." + uuid4().hex[:10],
                "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
                "nova_senha": "descartavel-frete-lab"})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (u.id,))
        grupo = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "QA Frete", "qa-fr-" + uuid4().hex[:8]))
        for modelo in set(ids) | {"fiscal.emitido", "fin.movimento", "ped.carrinho", "frete.veiculo"}:
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, modelo))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (u.id, grupo))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        actor = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        guardas = {
            "frete.viagem": {"valor_frete", "valor_carga", "pix", "mdfe_chave"},
            "frete.viagem_doc": {"chave", "emitido_id", "valor"},
            "frete.conhecimento": {"cte_chave", "valor_frete", "pedagio"},
            "frete.conhecimento_doc": {"chave", "emitido_id", "valor"},
            "frete.vale_pedagio": {"valor_estimado", "valor_comprado", "numero"},
        }
        for grant in (False, True):
            if grant:
                for k in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (u.id, gids[k]))
            actor.apply_db_context()
            assert viagem_em_andamento_da_placa(actor, placas[0]).id == ids["frete.viagem"][0]
            assert not viagem_em_andamento_da_placa(actor, placas[1])
            for modelo, valores in ids.items():
                M = actor[modelo]
                dom = Filter.in_("id", valores)
                assert M.search(dom).ids == valores[:1] and M.search_count(dom) == 1
                rows = M.browse(valores).read()
                assert [r["id"] for r in rows] == valores[:1]
                assert not guardas[modelo] & rows[0].keys()
                for campo in guardas[modelo]:
                    with pytest.raises(AccessError):
                        M.search(Filter.eq(campo, None))
                assert ST.ativo(M)
                assert all(not EX.caminho_permitido(actor, registry.get(modelo), n) for n in M._fields)
                with pytest.raises(SandboxError, match=E.MENSAGEM_FRETE):
                    SafeModel(actor, modelo, writable=True)._create({})
            env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model=%s",
                         (grupo, "frete.viagem"))
        actor = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        actor.apply_db_context()
        for modelo in ("frete.viagem_doc", "frete.vale_pedagio"):
            with pytest.raises(AccessError):
                actor[modelo].search_count(Filter.in_("id", ids[modelo]))
            with pytest.raises(AccessError):
                actor[modelo].browse(ids[modelo]).read()
        env.apply_db_context()
