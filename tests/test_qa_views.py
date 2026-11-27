"""QA — registro de visões (mooduo/views.py): leitura da arquitetura, herança por xpath, prévia, folha do relatório e
validação de estrutura/campos/expressões.

Quase tudo é puro (sem banco): as funções recebem a lista de visões. ``validate_view``/``all_views`` usam a conexão de teste.
Casos listados em docs/qa/web_app.md.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from mooduo import views as V
from mooduo.config import settings


def _v(xml_id, arch, *, model="core.produto", vtype="form", inherit=None, priority=16, module="mooduo_core", source="arquivo"):
    return V.ViewDef(xml_id=xml_id, model=model, vtype=vtype, arch=arch, module=module, inherit=inherit, priority=priority, source=source)


BASE = '<form string="F"><sheet><group name="a"><field name="nome"/></group><group name="b"><field name="sku"/></group></sheet></form>'


def _campos(root):
    return [e.get("name") for e in root.iter("field")]


# --------------------------------------------------------------------------- parse_arch / to_string
@pytest.mark.parametrize("arch, trecho", [
    ("", "vazia"), ("   \n ", "vazia"), (None, "vazia"), (123, "vazia"),
    ("<form>" + "x" * V.MAX_ARCH + "</form>", "grande demais"),
    ('<!DOCTYPE form [<!ENTITY x "y">]><form/>', "DOCTYPE"), ('<form>&xxe;<!ENTITY a "b"></form>', "ENTITY"),
    ("<form><sheet></form>", "XML inválido"), ("nao e xml", "XML inválido"),
])
def test_parse_arch_recusa_entradas_invalidas_com_mensagem_clara(arch, trecho):
    with pytest.raises(V.ViewError, match=trecho):
        V.parse_arch(arch)


def test_parse_arch_informa_a_linha_do_erro():
    with pytest.raises(V.ViewError, match="na linha 2"):
        V.parse_arch("<form>\n<sheet></form>")


def test_parse_arch_aceita_espacos_nas_bordas_e_to_string_indenta():
    root = V.parse_arch("  \n<form><sheet><field name='nome'/></sheet></form>\n ")
    texto = V.to_string(root)
    assert root.tag == "form" and "\n  <sheet>" in texto and "<field" in texto


def test_to_string_nao_altera_a_arvore_original():
    root = V.parse_arch(BASE)
    antes = ET.tostring(root)
    V.to_string(root)
    assert ET.tostring(root) == antes


# --------------------------------------------------------------------------- escolha da visão
def test_visao_primaria_e_a_de_menor_prioridade_e_depois_xml_id():
    vs = [_v("b", BASE, priority=10), _v("a", BASE, priority=10), _v("c", BASE, priority=5, vtype="list"),
          _v("ext", "<data/>", inherit="a", priority=1)]
    assert V.primary_view(vs, "core.produto", "form").xml_id == "a"
    assert V.primary_view(vs, "core.produto", "list").xml_id == "c"
    assert V.primary_view(vs, "core.produto", "kanban") is None and V.primary_view(vs, "outro.modelo", "form") is None


def test_find_view_por_xml_id():
    vs = [_v("a", BASE), _v("b", BASE)]
    assert V.find_view(vs, "b") is vs[1] and V.find_view(vs, "zzz") is None


def test_extensoes_vem_em_cascata_na_ordem_de_prioridade():
    vs = [_v("base", BASE), _v("e2", "<data/>", inherit="base", priority=20), _v("e1", "<data/>", inherit="base", priority=10),
          _v("e1a", "<data/>", inherit="e1", priority=5), _v("solta", BASE, model="outro.modelo")]
    assert [x.xml_id for x in V.extensions_of(vs, "base")] == ["e1", "e2", "e1a"]
    assert V.extensions_of(vs, "solta") == []


# --------------------------------------------------------------------------- _xpath e _locate
@pytest.mark.parametrize("expr, esperado", [("//field[@name='x']", ".//field[@name='x']"), ("/form/sheet", "./sheet"),
                                            ("/form", "."), ("group", ".//group"), (".//group", ".//group"),
                                            ("  //group  ", ".//group"), ("/form[1]/sheet", "./sheet")])
def test_xpath_normaliza_para_caminho_relativo(expr, esperado):
    assert V._xpath(expr, ET.Element("form")) == esperado


def test_xpath_absoluto_que_nao_comeca_na_raiz_e_erro():
    with pytest.raises(V.ViewError, match="não começa em <form>"):
        V._xpath("/list/field", ET.Element("form"))


def test_locate_por_atributo_do_atalho_field_e_por_xpath():
    root = V.parse_arch(BASE)
    assert V._locate(root, ET.fromstring('<field name="sku"/>')).get("name") == "sku"
    assert V._locate(root, ET.fromstring('<xpath expr="//group[@name=\'b\']" position="after"/>')).get("name") == "b"
    assert V._locate(root, ET.fromstring('<xpath expr="/form" position="inside"/>')) is root


def test_locate_sem_atributos_ou_inexistente_ou_xpath_invalido():
    root = V.parse_arch(BASE)
    with pytest.raises(V.ViewError, match="precisa de name"):
        V._locate(root, ET.fromstring('<field position="after"/>'))
    with pytest.raises(V.ViewError, match="Não achei <field name=\"nada\">"):
        V._locate(root, ET.fromstring('<field name="nada"/>'))
    with pytest.raises(V.ViewError, match="Não achei //group"):
        V._locate(root, ET.fromstring('<xpath expr="//group[@name=\'z\']"/>'))
    with pytest.raises(V.ViewError, match="Caminho inválido"):
        V._locate(root, ET.fromstring('<xpath expr="//group[@]"/>'))


@pytest.mark.xfail(strict=True, reason="BUG-VIEWS-01 (docs/qa/BUGS_frete_fiscal_web.md)")
@pytest.mark.parametrize("expr", ["//group[", "//group[[", "//group[@name='a'", "//group[@name='a']]"])
def test_locate_xpath_malformado_deve_virar_view_error_e_nao_type_error(expr):
    # o ElementTree levanta TypeError/KeyError (não SyntaxError) para predicado sem fechar; a tela do Studio deveria avisar
    with pytest.raises(V.ViewError):
        V._locate(V.parse_arch(BASE), ET.fromstring(f'<xpath expr="{expr}"/>'))


# --------------------------------------------------------------------------- herança
def _ext(spec_xml):
    return V.parse_arch(f"<data>{spec_xml}</data>")


def test_heranca_inside_after_before_e_replace():
    base = V.parse_arch(BASE)
    r = V.apply_inheritance(base, _ext('<xpath expr="//group[@name=\'a\']" position="inside"><field name="ncm"/></xpath>'))
    assert _campos(r) == ["nome", "ncm", "sku"]
    r = V.apply_inheritance(base, _ext('<field name="nome" position="after"><field name="x1"/><field name="x2"/></field>'))
    assert _campos(r) == ["nome", "x1", "x2", "sku"]
    r = V.apply_inheritance(base, _ext('<field name="sku" position="before"><field name="y"/></field>'))
    assert _campos(r) == ["nome", "y", "sku"]
    r = V.apply_inheritance(base, _ext('<field name="nome" position="replace"><field name="outro"/></field>'))
    assert _campos(r) == ["outro", "sku"]
    assert _campos(base) == ["nome", "sku"]                                   # a base nunca é alterada


def test_heranca_replace_sem_conteudo_remove_o_elemento():
    r = V.apply_inheritance(V.parse_arch(BASE), _ext('<field name="nome" position="replace"/>'))
    assert _campos(r) == ["sku"]


def test_heranca_attributes_define_e_remove_atributo():
    base = V.parse_arch('<form string="F"><field name="nome" readonly="1"/></form>')
    r = V.apply_inheritance(base, _ext('<field name="nome" position="attributes"><attribute name="required">1</attribute>'
                                       '<attribute name="readonly"></attribute></field>'))
    campo = r.find(".//field")
    assert campo.get("required") == "1" and campo.get("readonly") is None


def test_heranca_attributes_malformado_e_erro():
    with pytest.raises(V.ViewError, match="attribute name"):
        V.apply_inheritance(V.parse_arch(BASE), _ext('<field name="nome" position="attributes"><x/></field>'))


def test_heranca_posicao_invalida_e_erro():
    with pytest.raises(V.ViewError, match="Posição inválida: depois"):
        V.apply_inheritance(V.parse_arch(BASE), _ext('<field name="nome" position="depois"/>'))


def test_heranca_antes_ou_depois_da_raiz_e_erro_mas_replace_da_raiz_vale():
    with pytest.raises(V.ViewError, match="antes/depois da raiz"):
        V.apply_inheritance(V.parse_arch(BASE), _ext('<xpath expr="/form" position="after"><field name="x"/></xpath>'))
    novo = V.apply_inheritance(V.parse_arch(BASE), _ext('<xpath expr="/form" position="replace"><form><field name="z"/></form></xpath>'))
    assert novo.tag == "form" and _campos(novo) == ["z"]


def test_heranca_replace_da_raiz_com_varios_filhos_e_erro():
    with pytest.raises(V.ViewError, match="raiz"):
        V.apply_inheritance(V.parse_arch(BASE), _ext('<xpath expr="/form" position="replace"><a/><b/></xpath>'))


def test_heranca_ignora_comentarios_e_aceita_extensao_sem_data():
    r = V.apply_inheritance(V.parse_arch(BASE), V.parse_arch('<field name="nome" position="after"><field name="x"/></field>'))
    assert _campos(r) == ["nome", "x", "sku"]
    r2 = V.apply_inheritance(V.parse_arch(BASE), V.parse_arch('<data><!-- nada --><field name="nome" position="after"><field name="k"/></field></data>'))
    assert _campos(r2) == ["nome", "k", "sku"]


# --------------------------------------------------------------------------- resolve
def test_resolve_aplica_extensoes_e_ignora_a_quebrada_sem_derrubar_a_tela():
    vs = [_v("base", BASE), _v("boa", '<data><field name="nome" position="after"><field name="ncm"/></field></data>', inherit="base"),
          _v("quebrada", '<data><field name="inexistente" position="after"/></data>', inherit="base", priority=30)]
    root, prim, exts = V.resolve(None, "core.produto", "form", views=vs)
    assert prim.xml_id == "base" and _campos(root) == ["nome", "ncm", "sku"] and [e.xml_id for e in exts] == ["boa", "quebrada"]


def test_resolve_da_visao_de_previa_propaga_o_erro_da_propria_extensao():
    vs = [_v("base", BASE)]
    previa = _v("previa", '<data><field name="inexistente" position="after"/></data>', inherit="base", priority=99, source="studio")
    with pytest.raises(V.ViewError, match="inexistente"):
        V.resolve(None, "core.produto", "form", views=vs, override=previa)


def test_resolve_override_substitui_a_visao_de_mesmo_id():
    vs = [_v("base", BASE)]
    nova = _v("base", '<form><sheet><field name="sku"/></sheet></form>')
    root, prim, _ = V.resolve(None, "core.produto", "form", views=vs, override=nova)
    assert _campos(root) == ["sku"] and prim is nova


def test_resolve_escolhe_outra_primaria_pelo_xml_id_so_se_for_do_mesmo_modelo_tipo_e_sem_heranca():
    vs = [_v("a", BASE, priority=1), _v("b", '<form><field name="nome"/></form>', priority=2),
          _v("lista", "<list/>", vtype="list"), _v("filha", "<data/>", inherit="a"), _v("outra", BASE, model="outro.modelo")]
    assert V.resolve(None, "core.produto", "form", views=vs, xml_id="b")[1].xml_id == "b"
    for ruim in ("lista", "filha", "outra", "naoexiste"):
        assert V.resolve(None, "core.produto", "form", views=vs, xml_id=ruim)[1].xml_id == "a", ruim


def test_resolve_sem_visao_cadastrada_cai_na_arquitetura_padrao_do_modelo():
    root, prim, exts = V.resolve(None, "core.produto", "list", views=[])
    assert prim is None and exts == [] and root.tag == "list" and root.find("field") is not None


# --------------------------------------------------------------------------- arquitetura padrão
@pytest.mark.parametrize("vtype", ["form", "list", "kanban", "search", "report"])
def test_arquitetura_padrao_de_cada_tipo_e_valida_para_modelos_reais(vtype):
    import mooduo.addons.mooduo_fiscal_br.models  # noqa: F401
    import mooduo.addons.mooduo_frete.models  # noqa: F401

    for modelo in ("core.produto", "frete.viagem", "fiscal.emitido", "core.parceiro"):
        root = V.parse_arch(V.default_arch(modelo, vtype))
        erros = V.validate_tree(modelo, vtype, root)
        assert erros == [], (modelo, vtype, erros)


def test_arquitetura_padrao_do_formulario_tem_titulo_e_bloco_da_empresa():
    root = V.parse_arch(V.default_arch("core.produto", "form"))
    assert root.find(".//h1/field") is not None and root.find(".//field[@name='company_id']") is not None


def test_arquitetura_padrao_do_relatorio_escapa_o_texto_do_modelo():
    root = V.parse_arch(V.default_arch("frete.viagem", "report"))
    assert root.get("string") and root.find(".//t[@t-call='external_layout']") is not None


# --------------------------------------------------------------------------- expressões
@pytest.mark.parametrize("valor", [None, "0", "1", "True", "False", "estado == 'rascunho'", "not ativo and tipo in ('a', 'b')"])
def test_check_expr_aceita_literais_e_expressoes_seguras(valor):
    el = ET.Element("field", {"name": "nome"})
    if valor is not None:
        el.set("invisible", valor)
    V._check_expr(el, "invisible")


@pytest.mark.parametrize("valor", ["__import__('os').system('ls')", "().__class__", "x.__dict__", "lambda: 1"])
def test_check_expr_recusa_codigo_perigoso(valor):
    el = ET.Element("field", {"name": "nome", "invisible": valor})
    with pytest.raises(V.ViewError, match='invisible="'):
        V._check_expr(el, "invisible")


# --------------------------------------------------------------------------- folha do relatório
@pytest.mark.parametrize("valor, esperado", [(None, 10), ("", 10), ("  ", 10), ("12", 12), ("12,5", 12.5), ("0", 0), ("80", 80), ("7.25", 7.2)])
def test_mm_aceita_virgula_e_devolve_padrao_para_vazio(valor, esperado):
    assert V._mm(valor, 10, "Margem", 0, 80) == esperado


@pytest.mark.parametrize("valor, trecho", [("abc", "milímetros"), ("-1", "entre 0 e 80"), ("81", "entre 0 e 80")])
def test_mm_recusa_texto_e_fora_da_faixa(valor, trecho):
    with pytest.raises(V.ViewError, match=trecho):
        V._mm(valor, 10, "Margem", 0, 80)


def test_ler_folha_padrao_e_a4_retrato_com_margens_de_10mm():
    f = V.ler_folha(None)
    assert f["paper"] == "A4" and (f["width"], f["height"]) == (210, 297) and set(f["margins"].values()) == {10}
    assert f["resumo"] == "A4 · Retrato · 210 × 297 mm"


def test_ler_folha_paisagem_troca_largura_e_altura():
    f = V.ler_folha(ET.fromstring('<report paper="A3" orientation="landscape" margin-top="5" margin-left="7,5"/>'))
    assert (f["width"], f["height"]) == (420, 297) and f["margins"]["top"] == 5 and f["margins"]["left"] == 7.5
    assert "Paisagem" in f["resumo"]


def test_ler_folha_personalizada_usa_largura_e_altura_informadas():
    f = V.ler_folha(ET.fromstring('<report paper="custom" page-width="100" page-height="150,5"/>'))
    assert (f["width"], f["height"]) == (100, 150.5) and f["resumo"].startswith("Personalizado")
    padrao = V.ler_folha(ET.fromstring('<report paper="custom"/>'))
    assert (padrao["width"], padrao["height"]) == (210, 297)


@pytest.mark.parametrize("atrib, trecho", [('paper="B7"', "paper="), ('orientation="diagonal"', "orientation"),
                                           ('paper="custom" page-width="5"', "Largura"), ('paper="custom" page-height="9999"', "Altura"),
                                           ('margin-right="-3"', "Margem direita"), ('margin-bottom="abc"', "Margem inferior")])
def test_ler_folha_recusa_valores_invalidos(atrib, trecho):
    with pytest.raises(V.ViewError, match=trecho):
        V.ler_folha(ET.fromstring(f"<report {atrib}/>"))


def _folha(**kw):
    base = dict(paper="A4", orientation="portrait", width=None, height=None, margin_top=10, margin_right=10, margin_bottom=10, margin_left=10)
    base.update(kw)
    return base


def test_aplicar_folha_grava_atributos_e_valida():
    novo = V.parse_arch(V.aplicar_folha('<report><div class="page"/></report>', **_folha(paper="A5", orientation="landscape", margin_top="15,5")))
    assert novo.get("paper") == "A5" and novo.get("orientation") == "landscape" and novo.get("margin-top") == "15.5"


def test_aplicar_folha_personalizada_remove_orientacao_e_a4_remove_dimensoes():
    custom = V.parse_arch(V.aplicar_folha('<report orientation="landscape"/>', **_folha(paper="custom", width="100,5", height=None)))
    assert custom.get("orientation") is None and custom.get("page-width") == "100.5" and custom.get("page-height") == "297"
    a4 = V.parse_arch(V.aplicar_folha(V.to_string(custom), **_folha(paper="A4")))
    assert a4.get("page-width") is None and a4.get("page-height") is None and a4.get("orientation") == "portrait"


def test_aplicar_folha_em_outro_tipo_de_visao_devolve_sem_mexer():
    assert V.aplicar_folha(BASE, **_folha()) == BASE


def test_aplicar_folha_com_valor_invalido_nao_grava():
    with pytest.raises(V.ViewError):
        V.aplicar_folha("<report/>", **_folha(margin_top="999"))
    with pytest.raises(V.ViewError):
        V.aplicar_folha("<report/>", **_folha(paper="B7"))


# --------------------------------------------------------------------------- validate_tree
def _erros(xml, modelo="core.produto", vtype="form"):
    return V.validate_tree(modelo, vtype, V.parse_arch(xml))


def test_validate_tree_modelo_inexistente():
    assert V.validate_tree("nao.existe", "form", ET.Element("form")) == ["Modelo nao.existe não encontrado."]


def test_validate_tree_raiz_errada_tag_proibida_e_campo_inexistente():
    assert any("A raiz deve ser <form>" in e for e in _erros("<list><field name='nome'/></list>"))
    assert any("<iframe> não é permitido" in e for e in _erros("<form><iframe/></form>"))
    assert any("O campo fantasma não existe" in e for e in _erros("<form><field name='fantasma'/></form>"))
    assert any("<field> sem name" in e for e in _erros("<form><field/></form>"))


@pytest.mark.parametrize("atributo", ["onclick", "onload", "style", "href", "src", "OnMouseOver"])
def test_validate_tree_recusa_atributos_de_script_e_estilo(atributo):
    assert any(f"O atributo {atributo} não é permitido" in e for e in _erros(f"<form><div {atributo}='x'/></form>"))


def test_validate_tree_filtro_com_domain_invalido():
    assert any("domain inválido" in e for e in _erros("<search><filter name='f' domain='[[1,'/></search>", vtype="search"))
    assert _erros("<search><filter name='f' domain='[[\"nome\", \"=\", \"x\"]]'/></search>", vtype="search") == []


def test_validate_tree_expressao_perigosa_em_invisible():
    assert any('invisible="' in e for e in _erros("<form><field name='nome' invisible='__import__(\"os\")'/></form>"))


def test_validate_tree_list_solta_no_formulario_so_cabe_em_campo_de_linhas():
    assert any("<list> só cabe dentro de um campo de linhas" in e for e in _erros("<form><field name='nome'><list/></field></form>"))


def test_validate_tree_grade_de_linhas_valida_os_campos_do_modelo_da_linha():
    import mooduo.addons.mooduo_frete.models  # noqa: F401

    ok = "<form><field name='doc_ids'><list><field name='chave'/><field name='valor'/></list></field></form>"
    assert _erros(ok, "frete.viagem") == []
    ruim = "<form><field name='doc_ids'><list><field name='inexistente'/><div/></list></field></form>"
    erros = _erros(ruim, "frete.viagem")
    assert any("O campo inexistente não existe" in e for e in erros) and any("não é permitido dentro de uma grade" in e for e in erros)


def test_validate_tree_relatorio_checa_layout_folha_e_conteudo_de_campo():
    assert any("não é um layout" in e for e in _erros("<report><t t-call='outro'/></report>", vtype="report"))
    assert any("aceita t-call" in e for e in _erros("<report><t t-if='x'/></report>", vtype="report"))
    assert any("paper=" in e for e in _erros("<report paper='B7'/>", vtype="report"))
    assert any("Só um campo de linhas pode ter conteúdo" in e for e in _erros("<report><field name='nome'><b/></field></report>", vtype="report"))
    assert _erros("<report><t t-call='external_layout'><div class='page'><h2>x</h2></div></t></report>", vtype="report") == []


def test_validate_tree_relatorio_aceita_linhas_de_um_one2many():
    import mooduo.addons.mooduo_frete.models  # noqa: F401

    xml = "<report><div class='page'><field name='doc_ids'><table><tbody><tr><td><field name='chave'/></td></tr></tbody></table></field></div></report>"
    assert _erros(xml, "frete.viagem", "report") == []
    ruim = xml.replace("name='chave'", "name='nao_existe'")
    assert any("não existe" in e for e in _erros(ruim, "frete.viagem", "report"))


# --------------------------------------------------------------------------- validate_view / all_views (com banco)
def test_validate_view_tipo_invalido_e_raiz_errada(conn):
    with pytest.raises(V.ViewError, match="Tipo de visão inválido"):
        V.validate_view(conn, model="core.produto", vtype="mapa", arch="<mapa/>")
    with pytest.raises(V.ViewError, match="A raiz deve ser <list>"):
        V.validate_view(conn, model="core.produto", vtype="list", arch="<form/>")


def test_validate_view_herdada_exige_pai_existente_do_mesmo_modelo_e_tipo(conn):
    with pytest.raises(V.ViewError, match="não existe"):
        V.validate_view(conn, model="core.produto", vtype="form", arch='<data><field name="nome" position="after"/></data>', inherit="x.y.z")
    base = V.primary_view(V.all_views(conn), "core.produto", "form")
    with pytest.raises(V.ViewError, match="outro modelo ou tipo"):
        V.validate_view(conn, model="core.parceiro", vtype="form", arch="<data/>", inherit=base.xml_id)
    with pytest.raises(V.ViewError, match="usa <data>"):
        V.validate_view(conn, model="core.produto", vtype="form", arch="<form/>", inherit=base.xml_id)


def test_validate_view_devolve_a_arquitetura_final_e_junta_os_erros(conn):
    base = V.primary_view(V.all_views(conn), "core.produto", "form")
    ok = V.validate_view(conn, model="core.produto", vtype="form", inherit=base.xml_id,
                         arch='<data><xpath expr="//group" position="inside"><field name="nome"/></xpath></data>')
    assert ok.tag == "form"
    with pytest.raises(V.ViewError) as e:
        V.validate_view(conn, model="core.produto", vtype="form",
                        arch="<form><field name='x1'/><field name='x1'/><iframe/></form>")
    assert str(e.value).count("O campo x1 não existe") == 1 and "<iframe>" in str(e.value)


def test_all_views_so_traz_visoes_de_modulos_instalados(conn):
    todas = V.all_views(conn)
    assert todas and all(v.module for v in todas)
    so_core = V.all_views(conn, {"mooduo_core"})
    assert {v.module for v in so_core} <= {"mooduo_core"} and len(so_core) < len(todas)
    assert not [v for v in V.all_views(conn, set()) if v.source == "arquivo"]


def test_file_views_le_os_xml_dos_modulos_e_guarda_em_cache():
    a = V.file_views(Path(settings.addons_path))
    assert a and V.file_views(Path(settings.addons_path)) is a
    assert all(v.xml_id and v.model and v.vtype and v.module for v in a)
    assert len({v.xml_id for v in a}) == len(a)                       # xml_id único no repositório inteiro
