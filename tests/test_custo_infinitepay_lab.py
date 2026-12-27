"""Cobranças fictícias reservadas localmente: sem chamar provedor, e-mail ou baixa."""
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_infinitepay import servico as S
from mooduo.orm import AccessError, Environment, Filter, operacoes as O, registry
from mooduo.orm import custo_studio_lab as ST
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import custo_exportacao_lab as EX
from tests.test_infinitepay_fluxo import preparar


def test_cobranca_infinitepay_respeita_projecao_financeira(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        t = preparar(env, monkeypatch)
        rid = t.rid
        assert t.cob["estado"] == "fila" and t.cob["valor_centavos"] == 15000
        env.conn.execute("UPDATE infinitepay_cobranca SET detalhe=%s WHERE id=%s", ("QA-reservado", rid))
        uid = env["core.user"].create({
            "nome": "Cobrança QA", "login": "qa.inf." + uuid4().hex[:10],
            "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
            "nova_senha": "descartavel-infinitepay-lab",
        }).id
        grupo = uuid4()
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "Cobrança QA", "qa-inf-" + uuid4().hex[:10]))
        for nome in ("infinitepay.cobranca", "fin.movimento_linha", "fin.movimento"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, nome))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, grupo))

        def ator(cid):
            e = Environment(env.conn, user_id=uid, company_id=cid,
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
            e.apply_db_context()
            return e

        dom = Filter.eq("id", rid)
        anterior = ator(companies["A"])["infinitepay.cobranca"].search(dom)
        assert anterior.read()[0]["valor_centavos"] == 15000
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        env.apply_db_context()
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        segredos = ("referencia", "valor_centavos", "url", "detalhe", "linha_id", "pagamento_id")
        for grant in (False, True):
            if grant:
                env.apply_db_context()
                for key in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (uid, gids[key]))
            a = ator(companies["A"])
            M = a["infinitepay.cobranca"]
            assert M.search_count(dom) == 1
            assert M.search(dom).ids == [rid]
            for row in (M.browse([rid]).read()[0], anterior.read()[0]):
                assert row["estado"] == "fila" and row["id"] == rid
                assert not set(segredos) & row.keys()
            for campo in segredos[:4]:
                for action in (
                    lambda: M.search(Filter.eq(campo, None)),
                    lambda: M.search(dom, order=campo),
                    lambda: M.sum_of(campo, dom),
                ):
                    with pytest.raises(AccessError):
                        action()
            assert ST.ativo(M)
            assert all(not EX.caminho_permitido(a, registry.get(M._name), n) for n in M._fields)
            b = ator(companies["B"])["infinitepay.cobranca"]
            assert not b.search(dom).ids and not b.browse([rid]).read()
        env.apply_db_context()
        # Sem nenhuma ACL cadastrada o modelo é aberto por padrão no ORM.
        # Mantenha a ACL, mas retire a concessão de leitura do grupo.
        env.conn.execute("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model=%s",
                         (grupo, "fin.movimento_linha"))
        a = ator(companies["A"])
        assert a.acesso.pode("infinitepay.cobranca", "read")
        assert not a.acesso.pode("fin.movimento_linha", "read")
        sem_pai = a["infinitepay.cobranca"]
        for action in (lambda: sem_pai.search(dom), lambda: sem_pai.search_count(dom),
                       lambda: sem_pai.browse([rid]).read()):
            with pytest.raises(AccessError):
                action()
        env.apply_db_context()
        cob = S._one(env, "SELECT * FROM infinitepay_cobranca WHERE id=%s", (rid,))
        assert cob["estado"] == "fila" and cob["valor_centavos"] == 15000
        assert not cob["pagamento_id"] and not cob["url"]
