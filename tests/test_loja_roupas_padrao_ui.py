"""Loja de roupas no padrão das telas: formulário (docs/ui/PADRAO_FORMS.md), estado vazio (_vazio.html) e busca."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
VIEWS = RAIZ / "mooduo/addons/mooduo_loja_roupas/views/loja_views.xml"
TEMPLATES = ["loja_estoque.html", "loja_clientes.html", "loja_cliente_compras.html", "loja_relatorios.html"]


def _view(xml_id: str) -> ET.Element:
    raiz = ET.parse(VIEWS).getroot()
    return next(v for v in raiz.iter("view") if v.get("id") == xml_id)


def test_form_do_modelo_segue_o_padrao():
    form = _view("mooduo_loja_roupas.modelo_form").find("form")
    paginas = form.find("sheet").find("notebook").findall("page")
    assert [p.get("name") for p in paginas] == ["grade", "outros"]
    assert paginas[-1].get("string") == "Outras informações"
    notas = paginas[-1].find("group[@name='notas']")
    assert notas.get("string") == "Observação" and notas.find("field").get("name") == "observacao"
    for g in form.iter("group"):                   # seção com campos tem título e no máximo 5 campos
        campos = g.findall("field")
        if campos and g.get("name") != "notas":
            assert g.get("string"), g.get("name")
            assert len(campos) <= 5, g.get("name")
    assert form.find("sheet").find("group[@name='main']") is not None


def test_buscas_tem_agrupamentos():
    for xml_id, minimo in (("mooduo_loja_roupas.modelo_search", 2), ("mooduo_loja_roupas.variacao_search", 3)):
        busca = _view(xml_id).find("search")
        assert len([f for f in busca.findall("filter") if f.get("group_by")]) >= minimo, xml_id


def test_telas_proprias_usam_o_estado_vazio_padrao():
    for nome in TEMPLATES:
        texto = (RAIZ / "mooduo/web/templates" / nome).read_text(encoding="utf-8")
        assert '{% import "_vazio.html" as vz %}' in texto, nome
        assert "vz.vazio(" in texto, nome
        assert '<div class="o-nocontent">' not in texto, nome           # nada de mensagem solta montada à mão
