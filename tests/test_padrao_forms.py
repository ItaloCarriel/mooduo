"""Padrão de formulário (docs/ui/PADRAO_FORMS.md) nos formulários de documento: seções com título no topo,
"Outras informações" como última aba, gerencial e observação fora do topo, e nenhuma extensão (Studio ou
tela por ramo) perdida ao reorganizar os blocos."""

from __future__ import annotations

import pytest

from mooduo import views as V

DOCUMENTOS = [
    ("venda.pedido", "mooduo_fatura.venda_form"),
    ("compra.pedido", "mooduo_fatura.compra_form"),
    ("fin.movimento", "mooduo_fatura.movimento_form"),
    ("svc.ordem", "mooduo_service.ordem_form"),
]
RAMOS = ("", "oficina", "assistencia", "petshop")


def _resolver_estrito(conn, model, xml_id, ramo):
    """Como V.resolve, mas falha se alguma extensão não achar o alvo (V.resolve a ignoraria em silêncio)."""
    views = V.all_views(conn)
    prim = V.find_view(views, xml_id)
    root = V.parse_arch(prim.arch)
    for e in V.extensions_of(views, prim.xml_id):
        ext = V.parse_arch(e.arch)
        if V.ramo_confere(ext.get("ramo"), ramo):
            root = V.apply_inheritance(root, ext)  # ViewError aqui = extensão quebrada pela reorganização
    return root


@pytest.mark.parametrize("model,xml_id", DOCUMENTOS)
@pytest.mark.parametrize("ramo", RAMOS)
def test_extensoes_continuam_achando_o_alvo(conn, model, xml_id, ramo):
    root = _resolver_estrito(conn, model, xml_id, ramo)
    assert V.validate_tree(model, "form", root) == []


@pytest.mark.parametrize("model,xml_id", DOCUMENTOS)
def test_topo_com_secoes_e_outras_informacoes_por_ultimo(conn, model, xml_id):
    root = _resolver_estrito(conn, model, xml_id, "")
    topo = root.find(".//group[@name='main']")
    if topo is None:
        topo = root.find(".//group[@name='abertura']")      # OS: o bloco principal chama-se abertura
    assert topo is not None
    for g in topo.findall("group"):
        assert g.get("string"), f"grupo {g.get('name')} do topo sem título"
        assert len([c for c in g if c.tag == "field" and c.get("invisible") is None]) <= 5, g.get("name")
    abas = root.find(".//notebook").findall("page")
    fixas = [p for p in abas if p.get("invisible") is None or "not id" not in p.get("invisible", "")]
    assert "outros" in [p.get("name") for p in abas]
    assert fixas[-1].get("name") == "outros"
    assert root.find(".//page[@name='notas']") is None          # observação mora em Outras informações
    nb = root.find(".//notebook")
    fora_das_abas = {f.get("name") for f in root.iter("field")} - {f.get("name") for f in nb.iter("field")}
    assert not ({"etiqueta_ids", "analitica_id", "servico_campo"} & fora_das_abas)
    outros = root.find(".//page[@name='outros']")
    assert outros.find(".//field[@name='etiqueta_ids']") is not None


def test_os_blocos_raros_recolhidos_e_fora_do_pet_shop(conn):
    ofi = _resolver_estrito(conn, "svc.ordem", "mooduo_service.ordem_form", "oficina")
    for nome in ("selo", "nota"):
        g = ofi.find(f".//page[@name='outros']//group[@name='{nome}']")
        assert g is not None and g.get("collapsible") == "1" and g.get("collapsed") == "1"
    assert ofi.find(".//page[@name='selo']") is None and ofi.find(".//page[@name='nota']") is None
    pet = _resolver_estrito(conn, "svc.ordem", "mooduo_service.ordem_form", "petshop")
    assert pet.find(".//group[@name='selo']") is None and pet.find(".//group[@name='nota']") is None
    assert pet.find(".//page[@name='outros']//field[@name='etiqueta_ids']") is not None


CADASTROS = [
    ("core.parceiro", "mooduo_core.parceiro_form"),            # pessoa física (herda a ficha do núcleo)
    ("core.parceiro", "mooduo_clientes.pessoa_juridica_form"),
    ("core.produto", "mooduo_core.produto_form"),
    ("svc.ativo", "mooduo_service.ativo_form"),                 # ficha do pet
]


@pytest.mark.parametrize("model,xml_id", CADASTROS)
@pytest.mark.parametrize("ramo", RAMOS)
def test_cadastros_extensoes_inteiras_e_outras_informacoes_por_ultimo(conn, model, xml_id, ramo):
    root = _resolver_estrito(conn, model, xml_id, ramo)
    assert V.validate_tree(model, "form", root) == []
    abas = [p for p in root.find(".//notebook").findall("page") if "not id" not in (p.get("invisible") or "")]
    assert abas[-1].get("string") == "Outras informações"


def test_blocos_pouco_usados_ficam_recolhidos(conn):
    prod = _resolver_estrito(conn, "core.produto", "mooduo_core.produto_form", "")
    precos = prod.find(".//notebook/page[@name='preco']")
    assert precos.find("./group[@name='preco_main']/group[@name='preco_margens']/field[@name='preco_atacado']") is not None
    for nome in ("preco_promo", "preco_outros", "preco_custo"):
        g = precos.find(f"./group[@name='{nome}']")
        assert g.get("collapsible") == "1" and g.get("collapsed") == "1", nome
    for nome in ("trib_reforma", "trib_icms_reducao"):
        assert prod.find(f".//group[@name='{nome}']").get("collapsed") == "1", nome
    pf = _resolver_estrito(conn, "core.parceiro", "mooduo_core.parceiro_form", "")
    assert pf.find(".//group[@name='trab_credito']").get("collapsed") == "1"


# Leva 2: demais formulários com aba "Notas" ou sem seções
LEVA2 = [
    ("ped.carrinho", "mooduo_fatura.carrinho_form"),
    ("fin.movimento_linha", "mooduo_fatura.linha_form"),
    ("frete.viagem", "mooduo_frete.viagem_form"),
    ("rest.item", "mooduo_pos_restaurant.item_form"),
    ("fiscal.grupo_tributacao", "mooduo_catalogo.grupo_tributacao_form"),
    ("rest.mesa", "mooduo_pos_restaurant.mesa_form"),
    ("rest.comanda", "mooduo_pos_restaurant.comanda_form"),
    ("rest.grupo_mod", "mooduo_pos_restaurant.grupo_mod_form"),
    ("svc.apontamento", "mooduo_service.apontamento_form"),
    ("svc.situacao", "mooduo_service.situacao_form"),
]


@pytest.mark.parametrize("model,xml_id", LEVA2)
@pytest.mark.parametrize("ramo", RAMOS)
def test_leva2_secoes_com_titulo_e_sem_aba_notas(conn, model, xml_id, ramo):
    root = _resolver_estrito(conn, model, xml_id, ramo)
    assert V.validate_tree(model, "form", root) == []
    pai = {c: p for p in root.iter() for c in p}
    for g in root.iter("group"):
        campos = [c for c in g if c.tag == "field" and c.get("invisible") is None]
        if not campos:
            continue
        coluna = pai.get(g) is not None and pai[g].tag == "group" and pai[g].get("string")
        assert g.get("string") or coluna, f"{xml_id}: grupo {g.get('name')} sem título"
        assert len(campos) <= 5, f"{xml_id}: grupo {g.get('name')} com {len(campos)} campos"
    abas = [p.get("name") for p in root.iter("page")]
    assert "notas" not in abas
    if "outros" in abas:
        assert abas[-1] == "outros"


def test_leva2_observacao_e_gerencial_em_outras_informacoes(conn):
    for model, xml_id in (("ped.carrinho", "mooduo_fatura.carrinho_form"), ("frete.viagem", "mooduo_frete.viagem_form"),
                          ("fiscal.grupo_tributacao", "mooduo_catalogo.grupo_tributacao_form"),
                          ("rest.comanda", "mooduo_pos_restaurant.comanda_form")):
        root = _resolver_estrito(conn, model, xml_id, "")
        assert root.find(".//page[@name='outros']//field[@name='observacao']") is not None, xml_id
    linha = _resolver_estrito(conn, "fin.movimento_linha", "mooduo_fatura.linha_form", "")
    assert linha.find(".//page[@name='outros']//field[@name='etiqueta_ids']") is not None
    assert linha.find(".//group[@name='b']").get("collapsed") == "1"      # produto recolhido: abre se tiver valor


# Lote design 11/12/2026: vendas com valor na lista e no cartão, totais titulados e linha sem modal
def test_vendas_lista_e_kanban_mostram_valor(conn):
    lista = _resolver_estrito(conn, "venda.pedido", "mooduo_fatura.venda_list", "")
    colunas = [f.get("name") for f in lista if f.tag == "field"]
    assert colunas[0] == "nome" and lista[0].get("widget") == "link"
    assert len(colunas) <= 8
    valor = lista.find("./field[@name='total']")
    assert valor is not None and valor.get("sum") == "1"      # coluna de valor com rodapé de total
    kanban = _resolver_estrito(conn, "venda.pedido", "mooduo_fatura.venda_kanban", "")
    rodape = kanban.find(".//footer")
    assert rodape.find("./field[@name='total']") is not None   # cartão mostra o valor
    assert rodape.find("./field[@name='company_id']") is None  # sem etiqueta de empresa no cartão


def test_vendas_totais_com_titulo_e_linha_sem_modal(conn):
    form = _resolver_estrito(conn, "venda.pedido", "mooduo_fatura.venda_form", "")
    totais = form.find(".//group[@name='totais']")
    assert totais is not None and totais.get("string") == "Totais"
    itens = form.find(".//field[@name='item_ids']")
    assert itens.get("row_modal") is None                      # edição na grade, como na fatura


def test_lista_soma_rodape_e_oculta_coluna():
    import xml.etree.ElementTree as ET
    from decimal import Decimal

    from mooduo.orm import fields as F
    from mooduo.web.renderer import ListHelper

    class _Cls:
        _fields = {"nome": F.Char("Nome"), "tipo": F.Char("Tipo"), "total": F.Monetary("Valor")}
        _company_shareable = False

    lista = ET.fromstring('<list><field name="nome"/><field name="tipo"/><field name="total" sum="1"/></list>')
    ajudante = ListHelper(None, _Cls, names={"a": "Empresa A"}, active_company="a")
    ajudante.ocultar = {"tipo"}
    assert [c.get("name") for c in ajudante.columns(lista)] == ["nome", "total"]

    class _Rec:
        def __init__(self, total):
            self._records = [{"total": total}]

    coluna = lista.find("./field[@name='total']")
    assert ajudante.soma(coluna, [_Rec(Decimal("10.50")), _Rec(Decimal("2.25")), _Rec(None)]) == "R$ 12,75"


def test_cadastro_sem_estetica_cloud(conn):
    """Produto/Parceiro: sem aba Sincronização, sem coluna Nuvem, sem agrupar por nuvem.
    O filtro na_nuvem continua (âncora da extensão do catálogo), só muda o rótulo."""
    for model, form, lista, busca in (
            ("core.produto", "mooduo_core.produto_form", "mooduo_core.produto_list", "mooduo_core.produto_search"),
            ("core.parceiro", "mooduo_core.parceiro_form", "mooduo_core.parceiro_list", "mooduo_core.parceiro_search")):
        root = _resolver_estrito(conn, model, form, "")
        assert root.find(".//page[@name='nuvem']") is None, form
        root = _resolver_estrito(conn, model, lista, "")
        assert root.find(".//field[@name='sync_status']") is None, lista
        root = _resolver_estrito(conn, model, busca, "")
        assert root.find(".//filter[@group_by='nuvem']") is None, busca
        assert root.find(".//filter[@name='na_nuvem']").get("string") == "Sincronizados"


# Lote design mobile 11/12/2026: empresas do usuário em etiquetas (many2many_tags, como
# vendas/faturas) e acessos agrupados por aplicativo (como os direitos do Odoo)
def test_usuario_empresas_em_etiquetas_e_acessos_agrupados(conn):
    form = _resolver_estrito(conn, "core.user", "mooduo_settings.usuario_form", "")
    empresas = form.find(".//field[@name='company_ids']")
    assert empresas.get("widget") == "many2many_tags"
    assert empresas.get("required") == "1"
    grupos = form.find(".//field[@name='grupo_ids']")
    assert grupos.get("widget") == "many2many_checkboxes"
    assert grupos.get("group_by") == "categoria"
