"""Trava por produto: a reaplicação em massa da tributação (NCM, CEST, estado ou grupo) não sobrescreve o produto."""

from __future__ import annotations

from decimal import Decimal as D

import mooduo.addons.mooduo_core.models  # noqa: F401  (registra core.produto antes do catálogo estendê-lo)
from mooduo.addons.mooduo_catalogo import models as M


def _produto(env, sku, **kw):
    return env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", **kw})


def test_produto_travado_nao_recebe_a_tributacao_nova_do_ncm(make_env):
    with make_env("C") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999931", "descricao": "x"})
        t = env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "AM", "icms_aliquota": "18", "cfop_saida": "5102"})
        livre = _produto(env, "TRV-1", ncm_id=n.id)
        travado = _produto(env, "TRV-2", ncm_id=n.id)
        travado.write({"travar_tributacao": True, "icms_aliquota": "7"})          # ajuste manual do usuário
        t.write({"icms_aliquota": "25"})
        assert env["core.produto"].browse([livre.id]).icms_aliquota == "25"
        assert env["core.produto"].browse([travado.id]).icms_aliquota == "7"
        assert M.reaplicar_em_produtos(env, [n.id]) == 1                          # só o livre
        env["core.produto"].browse([travado.id]).write({"travar_tributacao": False})
        assert M.reaplicar_em_produtos(env, [n.id]) == 2
        assert env["core.produto"].browse([travado.id]).icms_aliquota == "25"


def test_produto_travado_nao_recebe_a_mudanca_do_grupo(make_env):
    with make_env("A") as env:
        g = env["fiscal.grupo_tributacao"].create({"nome": "Grupo trava", "icms_aliquota": "17",
                                                    "pis_percentual_saida": D("1.65")})
        livre = _produto(env, "TRV-3", grupo_tributacao_id=g.id)
        travado = _produto(env, "TRV-4", grupo_tributacao_id=g.id, travar_tributacao=True)
        g.write({"icms_aliquota": "20"})
        assert env["core.produto"].browse([livre.id]).icms_aliquota == "20"
        assert env["core.produto"].browse([travado.id]).icms_aliquota == "17"


def test_trava_aparece_no_formulario_do_produto():
    from pathlib import Path

    xml = (Path(M.__file__).parent / "views" / "catalogo_views.xml").read_text(encoding="utf-8")
    assert '<field name="travar_tributacao" />' in xml
    assert M.registry.get("core.produto")._fields["travar_tributacao"].string == "Travar tributação"
