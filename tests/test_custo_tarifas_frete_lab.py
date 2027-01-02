"""Tarifas sintéticas: preservar cálculo interno, proteger projeção e vínculo."""
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O, registry
from mooduo.orm import custo_entrada_lab as E, custo_studio_lab as ST
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.orm.safe_api import SafeModel
from mooduo.orm.safe_eval import SandboxError
from mooduo.web import custo_exportacao_lab as EX


def test_tarifa_acl_projecao_e_calculo_interno(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_frete.logistica import linhas_da_tabela, precificar

    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        ea, eb = env.with_company(a), env.with_company(b)
        pa = ea["core.parceiro"].create({"nome": "QA parceiro A"})
        pb = eb["core.parceiro"].create({"nome": "QA parceiro B"})
        ps = ea["core.parceiro"].create({"nome": "QA parceiro comum", "shared": True})
        ids_t, ids_l = [], []
        for e, parceiro in ((ea, pa.id), (ea, ps.id), (ea, None), (eb, pb.id)):
            tabela = e["frete.tabela"].create({"nome": "QA tarifa", "contratante_id": parceiro,
                                               "observacao": "QA-restrito"})
            linha = e["frete.tabela_linha"].create({"tabela_id": tabela.id, "valor_fixo": 19,
                                                   "valor_kg": 2, "valor_km": 3})
            ids_t.append(tabela.id)
            ids_l.append(linha.id)
        # Simular um vínculo legado incoerente em dado sintético, sem
        # afrouxar check_company ou RLS no código.
        ruim = ea["frete.tabela"].create({"nome": "QA vínculo inválido"})
        env.conn.execute("UPDATE frete_tabela SET contratante_id=%s WHERE id=%s", (pb.id, ruim.id))
        ids_t.append(ruim.id)
        ids_l.append(ea["frete.tabela_linha"].create({"tabela_id": ruim.id, "valor_fixo": 99}).id)
        u = env["core.user"].create({"nome": "QA Tarifa", "login": "lab.tarifa." + uuid4().hex[:10],
                "company_id": a, "company_ids": [a, b], "nova_senha": "descartavel-tarifa-lab"})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (u.id,))
        grupo = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "QA Tarifa", "qa-ta-" + uuid4().hex[:8]))
        for modelo in E.MODELOS_TARIFAS_FRETE | {"core.parceiro"}:
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, modelo))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (u.id, grupo))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        actor = Environment(env.conn, user_id=u.id, company_id=a, company_ids=[a, b], node_id=env.node_id)
        cases = {
            "frete.tabela": (ids_t, {"nome", "contratante_id", "observacao", "linha_ids"}),
            "frete.tabela_linha": (ids_l, {"valor_fixo", "valor_kg", "valor_km", "minimo", "tabela_id"}),
        }
        for grant in (False, True):
            if grant:
                for k in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (u.id, gids[k]))
            actor.apply_db_context()
            for modelo, (ids, campos) in cases.items():
                M = actor[modelo]
                dom = Filter.in_("id", ids)
                assert set(M.search(dom).ids) == set(ids[:3]) and M.search_count(dom) == 3
                rows = M.browse(ids).read()
                assert {r["id"] for r in rows} == set(ids[:3])
                assert all(not campos & r.keys() for r in rows)
                assert ST.ativo(M)
                assert all(not EX.caminho_permitido(actor, registry.get(modelo), n) for n in M._fields)
                with pytest.raises(SandboxError, match=E.MENSAGEM_FRETE):
                    SafeModel(actor, modelo, writable=True)._create({})
            # O cálculo interno de uma tabela autorizada continua íntegro.
            linhas = linhas_da_tabela(actor, ids_t[0])
            assert len(linhas) == 1
            assert precificar(linhas[0], 5, 10) == Decimal("59.00")
            env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model=%s",
                         (grupo, "frete.tabela"))
        actor = Environment(env.conn, user_id=u.id, company_id=a, company_ids=[a, b], node_id=env.node_id)
        actor.apply_db_context()
        with pytest.raises(AccessError):
            actor["frete.tabela_linha"].search_count(Filter.in_("id", ids_l))
        env.apply_db_context()
