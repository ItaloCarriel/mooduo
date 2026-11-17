"""Grupo de tributação completo: NCM/CEST apontam para o grupo e o produto herda a tributação."""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Filter


def _grupo(env, nome, **extra):
    base = {"nome": nome, "cfop_entrada": "1102", "pis_cst_entrada": None, "pis_percentual_saida": Decimal("1.65"),
            "cofins_percentual_saida": Decimal("7.60"), "icms_aliquota": Decimal("17"), "origem_mercadoria": "0",
            "icms_st_mva_percentual": Decimal("30"), "cfop_saida": "5102"}
    base.update(extra)
    return env["fiscal.grupo_tributacao"].create({k: v for k, v in base.items() if v is not None})


def test_ncm_escolhido_puxa_grupo_e_tributacao(make_env):
    with make_env("A") as env:
        g = _grupo(env, "Ração")
        env["catalogo.grupo_reducao_uf"].create({"grupo_id": g.id, "uf": "RO", "reducao_icms_percentual": Decimal("12")})
        ncm = env["fiscal.ncm"].create({"codigo": "23091000", "descricao": "Ração", "grupo_tributacao_id": g.id})
        p = env["core.produto"].create({"sku": "GT-1", "nome": "Racao", "ncm_id": ncm.id})
        assert p.grupo_tributacao_id == g.id
        assert p.cfop_saida == "5102" and p.cfop_entrada == "1102" and p.icms_aliquota == Decimal("17")
        assert p.pis_percentual_saida == Decimal("1.65") and p.icms_st_mva_percentual == Decimal("30")
        linhas = env["catalogo.produto_reducao_uf"].search(Filter.eq("produto_id", p.id))
        assert [ln.uf for ln in linhas] == ["RO"]


def test_cest_vale_mais_que_ncm_e_troca_de_grupo_atualiza(make_env):
    with make_env("A") as env:
        g1, g2 = _grupo(env, "Grupo do NCM", icms_aliquota=Decimal("12")), _grupo(env, "Grupo do CEST", icms_aliquota=Decimal("25"))
        ncm = env["fiscal.ncm"].create({"codigo": "23091001", "descricao": "x", "grupo_tributacao_id": g1.id})
        cest = env["fiscal.cest"].create({"codigo": "2200100", "descricao": "y", "ncm_id": ncm.id, "grupo_tributacao_id": g2.id})
        p = env["core.produto"].create({"sku": "GT-2", "nome": "x", "ncm_id": ncm.id})
        assert p.grupo_tributacao_id == g1.id and p.icms_aliquota == Decimal("12")
        p.write({"cest_id": cest.id})
        assert p.grupo_tributacao_id == g2.id and p.icms_aliquota == Decimal("25")


def test_gravar_o_grupo_atualiza_os_produtos_dele(make_env):
    with make_env("A") as env:
        g = _grupo(env, "Grupo vivo")
        p = env["core.produto"].create({"sku": "GT-3", "nome": "x", "grupo_tributacao_id": g.id})
        assert p.icms_aliquota == Decimal("17")
        g.write({"icms_aliquota": Decimal("20"), "cfop_saida": "5405"})
        p = env["core.produto"].browse([p.id])
        assert p.icms_aliquota == Decimal("20") and p.cfop_saida == "5405"
