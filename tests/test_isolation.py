"""Testes obrigatórios de isolamento entre empresas (seção F.4)."""

import pytest
from psycopg import errors

from mooduo.orm import AccessError, Environment, Filter


def skus(rs):
    return {p.sku for p in rs}


def test_empresa_a_nao_ve_produtos_da_b(make_env):
    with make_env("A") as env:
        s = skus(env["core.produto"].search())
    assert "PAO-FERM" in s and "CAFE-250" in s          # próprio + global
    assert "PIZZA-M" not in s and "SRV-HORA" not in s     # B e C invisíveis


def test_compartilhamento_seletivo(make_env):
    with make_env("B") as env:
        s = skus(env["core.produto"].search())
    assert "GRANOLA" in s            # produto da A compartilhado só com a B
    assert "PAO-FERM" not in s
    with make_env("C") as env:
        assert "GRANOLA" not in skus(env["core.produto"].search())


def test_rls_barra_sql_direto_sem_passar_pelo_orm(make_env, companies):
    with make_env("A") as env:
        rows = env.conn.execute("SELECT company_id FROM core_produto").fetchall()
        cids = {r[0] for r in rows}
        assert companies["B"] not in cids and companies["C"] not in cids
        n = env.conn.execute("SELECT count(*) FROM core_parceiro WHERE company_id = %s",
                             (companies["C"],)).fetchone()[0]
        assert n == 0


def test_rls_impede_update_cruzado(make_env, companies):
    with make_env("A") as env:
        cur = env.conn.execute("UPDATE core_produto SET nome='hack' WHERE company_id=%s", (companies["B"],))
        assert cur.rowcount == 0


def test_rls_impede_insert_em_outra_empresa(make_env, companies):
    with make_env("A") as env:
        with pytest.raises(errors.InsufficientPrivilege):
            env.conn.execute(
                "INSERT INTO core_produto (id, company_id, sku, nome, hlc) VALUES (gen_random_uuid(), %s, 'X', 'X', 'h')",
                (companies["B"],),
            )


def test_sem_contexto_so_enxerga_globais(conn):
    with conn.transaction(force_rollback=True):
        rows = conn.execute("SELECT company_id FROM core_produto").fetchall()
        assert rows and all(r[0] is None for r in rows)
        assert conn.execute("SELECT count(*) FROM sync_outbox").fetchone()[0] == 0


def test_orm_recusa_criar_em_empresa_nao_permitida(make_env, companies):
    with make_env("A") as env:
        with pytest.raises(AccessError):
            env["core.produto"].create({"sku": "X1", "nome": "X", "company_id": companies["B"]})


def test_empresa_ativa_precisa_estar_nas_permitidas(conn, companies):
    with pytest.raises(AccessError):
        Environment(conn, user_id=None, company_id=companies["B"], company_ids=[companies["A"]])


def test_multiempresa_ve_a_e_b_mas_cria_na_ativa(make_env, companies):
    with make_env("B", allowed="AB") as env:
        s = skus(env["core.produto"].search())
        assert {"PAO-FERM", "PIZZA-M"} <= s and "SRV-HORA" not in s
        p = env["core.produto"].create({"sku": "NOVO-B", "nome": "Novo"})
        assert p.company_id == companies["B"]


def test_mesmo_sku_em_empresas_diferentes_e_permitido(make_env):
    with make_env("A", allowed="AB") as env:
        env["core.produto"].create({"sku": "DUP", "nome": "na A"})
        envb = env.with_company([c for c in env.company_ids if c != env.company_id][0])
        envb.apply_db_context()
        envb["core.produto"].create({"sku": "DUP", "nome": "na B"})
        assert env["core.produto"].search_count(Filter.eq("sku", "DUP")) == 2


def test_outbox_isolada_por_empresa(make_env, companies):
    with make_env("A") as env:
        evs = env["sync.outbox"].search()
        assert evs and {e.company_id for e in evs} == {companies["A"]}
    with make_env("C") as env:
        assert {e.company_id for e in env["sync.outbox"].search()} == {companies["C"]}


def test_usuario_ana_so_acessa_empresa_a(conn, companies):
    rows = conn.execute(
        "SELECT uc.company_id FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id WHERE u.login='ana'"
    ).fetchall()
    assert [r[0] for r in rows] == [companies["A"]]
