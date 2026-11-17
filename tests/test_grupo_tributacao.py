"""Grupo de tributação completo: NCM/CEST apontam para o grupo e o produto herda a tributação."""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Filter


def _grupo(env, nome, **extra):
    base = {"nome": nome, "cfop_entrada": "1102", "pis_cst_entrada": None, "pis_percentual_saida": Decimal("1.65"),
            "cofins_percentual_saida": Decimal("7.60"), "icms_aliquota": "17", "origem_mercadoria": "0",
            "icms_st_mva_percentual": Decimal("30"), "cfop_saida": "5102"}
    base.update(extra)
    return env["fiscal.grupo_tributacao"].create({k: v for k, v in base.items() if v is not None})


def test_ncm_escolhido_puxa_grupo_e_tributacao(make_env):
    with make_env("A") as env:
        g = _grupo(env, "Ração")
        env["catalogo.grupo_reducao_uf"].create({"grupo_id": g.id, "uf": "RO", "reducao_icms_percentual": Decimal("12")})
        ncm = env["fiscal.ncm"].create({"codigo": "99999991", "descricao": "Ração"})
        env["catalogo.grupo_vinculo"].create({"grupo_id": g.id, "ncm_id": ncm.id})
        p = env["core.produto"].create({"sku": "GT-1", "nome": "Racao", "ncm_id": ncm.id})
        assert p.grupo_tributacao_id == g.id
        assert p.cfop_saida == "5102" and p.cfop_entrada == "1102" and p.icms_aliquota == "17"
        assert p.pis_percentual_saida == Decimal("1.65") and p.icms_st_mva_percentual == Decimal("30")
        linhas = env["catalogo.produto_reducao_uf"].search(Filter.eq("produto_id", p.id))
        assert [ln.uf for ln in linhas] == ["RO"]


def test_cest_vale_mais_que_ncm_e_troca_de_grupo_atualiza(make_env):
    with make_env("A") as env:
        g1, g2 = _grupo(env, "Grupo do NCM", icms_aliquota="12"), _grupo(env, "Grupo do CEST", icms_aliquota="25")
        ncm = env["fiscal.ncm"].create({"codigo": "23091001", "descricao": "x"})
        cest = env["fiscal.cest"].create({"codigo": "2200100", "descricao": "y", "ncm_id": ncm.id})
        env["catalogo.grupo_vinculo"].create({"grupo_id": g1.id, "ncm_id": ncm.id})
        v = env["catalogo.grupo_vinculo"].create({"grupo_id": g2.id, "cest_id": cest.id})
        assert v.ncm_id == ncm.id                      # o CEST escolhido trouxe o NCM dele
        p = env["core.produto"].create({"sku": "GT-2", "nome": "x", "ncm_id": ncm.id})
        assert p.grupo_tributacao_id == g1.id and p.icms_aliquota == "12"
        p.write({"cest_id": cest.id})
        assert p.grupo_tributacao_id == g2.id and p.icms_aliquota == "25"


def test_gravar_o_grupo_atualiza_os_produtos_dele(make_env):
    with make_env("A") as env:
        g = _grupo(env, "Grupo vivo")
        p = env["core.produto"].create({"sku": "GT-3", "nome": "x", "grupo_tributacao_id": g.id})
        assert p.icms_aliquota == "17"
        g.write({"icms_aliquota": "20", "cfop_saida": "5405"})
        p = env["core.produto"].browse([p.id])
        assert p.icms_aliquota == "20" and p.cfop_saida == "5405"


def test_janela_dos_produtos_afetados_pelo_grupo(conn, companies):
    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.web.app import app
    with TestClient(app) as web:
        _janela(web, conn, companies, db)


def _janela(web, conn, companies, db):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        g = _grupo(env, "Grupo da janela")
        env["core.produto"].create({"sku": "GJ-1", "nome": "Produto da janela", "grupo_tributacao_id": g.id})
        gid = str(g.id)
    conn.commit()
    d = web.get(f"/catalogo/grupos-tributacao/{gid}/produtos").json()
    assert d["total"] == 1 and d["itens"][0]["nome"] == "Produto da janela"
    pag = web.get(f"/catalogo/grupos-tributacao/{gid}").text
    assert "data-affect-url" in pag and "sofrerão alteração" in pag and "NCMs e CESTs" in pag
    assert "data-grid-pick=\"cest_id\"" in pag and "data-grid-pick=\"ncm_id\"" in pag
    busca = web.get("/selecionar/fiscal.cest?q=&sub=ncm_id")
    assert busca.status_code == 200 and "itens" in busca.json() and web.get("/selecionar/nao.existe").status_code == 404
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        nid = str(env["fiscal.ncm"].search(Filter.TRUE, limit=1).id)
    r = web.get(f"/catalogo/ncm/{nid}")
    assert r.status_code == 200 and "CESTs deste NCM" in r.text
    with db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]]) as env:
        env.conn.execute("DELETE FROM core_produto WHERE sku = 'GJ-1'")
        env.conn.execute("DELETE FROM fiscal_grupo_tributacao WHERE nome = 'Grupo da janela'")


def test_icms_aceita_percentual_ou_sigla(make_env):
    import pytest
    with make_env("A") as env:
        for entrada, saida in (("FF", "FF"), ("ii", "II"), ("NN", "NN"), ("19,5", "19,5"), ("19", "19"), ("20.00", "20")):
            g = _grupo(env, f"ICMS {entrada}", icms_aliquota=entrada)
            assert g.icms_aliquota == saida
            p = env["core.produto"].create({"sku": f"IC-{entrada}", "nome": "x", "grupo_tributacao_id": g.id})
            assert p.icms_aliquota == saida
        with pytest.raises(ValueError, match="FF, II ou NN"):
            _grupo(env, "ruim", icms_aliquota="XYZ")


def test_cest_so_pode_estar_em_um_grupo_e_ncm_lista_seus_cests(make_env):
    import pytest
    with make_env("A") as env:
        g1, g2 = _grupo(env, "G um"), _grupo(env, "G dois")
        ncm = env["fiscal.ncm"].create({"codigo": "23091002", "descricao": "x"})
        cest = env["fiscal.cest"].create({"codigo": "2200101", "descricao": "y", "ncm_id": ncm.id})
        outro = env["fiscal.ncm"].create({"codigo": "23091003", "descricao": "z"})
        env["catalogo.grupo_vinculo"].create({"grupo_id": g1.id, "cest_id": cest.id})
        with pytest.raises(ValueError, match="já está no grupo"):
            env["catalogo.grupo_vinculo"].create({"grupo_id": g2.id, "cest_id": cest.id})
        with pytest.raises(ValueError, match="outro NCM"):
            env["catalogo.grupo_vinculo"].create({"grupo_id": g1.id, "cest_id": cest.id, "ncm_id": outro.id})
        assert env["fiscal.ncm"].browse([ncm.id]).cest_ids
