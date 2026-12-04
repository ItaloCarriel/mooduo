"""Estoque dentro do Catálogo: menus Saldo e Movimentos no Catálogo, sem ícone próprio, e o produto com disponível,
comprado e vendido."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from decimal import Decimal as D

from mooduo import clock
from mooduo.addons.mooduo_estoque import servico as E


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


# ---------------------------------------------------------------------------------------------------- grade e menus
def test_estoque_sai_da_grade_e_seus_menus_vao_para_o_catalogo():
    A = _web()
    apps = A.apps_for({"mooduo_core", "mooduo_estoque", "mooduo_entrada", "mooduo_catalogo"})
    novos = A._apps_dentro_de_outro(apps)
    chaves = [a["key"] for a in novos]
    assert "estoque" not in chaves and "catalogo" in chaves
    catalogo = next(a for a in novos if a["key"] == "catalogo")
    assert ("Estoque", [("Saldo", "/estoque"), ("Movimentos", "/estoque/movimentos")]) in catalogo["menus"]
    rotulos = [m[0] for m in catalogo["menus"]]
    assert rotulos.index("Produtos") < rotulos.index("Estoque") < rotulos.index("Tabelas")
    assert "/estoque" in catalogo["prefixes"] and A.current_app("/estoque/movimentos", novos)["key"] == "catalogo"
    # nenhum menu do Catálogo perdeu o ?app= de quem abre telas de outro módulo, e os do estoque não ganham (são do Catálogo)
    no_app = dict(A._menus_no_app(catalogo))
    assert no_app["Estoque"] == [("Saldo", "/estoque"), ("Movimentos", "/estoque/movimentos")]
    assert A.APPS is not None and next(a for a in A.APPS if a["key"] == "estoque")["menus"]      # o app e o módulo continuam


def test_sem_o_modulo_de_estoque_o_catalogo_nao_mostra_o_menu_e_a_grade_nao_mostra_o_tile():
    A = _web()
    novos = A._apps_dentro_de_outro(A.apps_for({"mooduo_core"}))
    assert "estoque" not in [a["key"] for a in novos]                         # nem "Em breve": o estoque é parte do Catálogo
    catalogo = next(a for a in novos if a["key"] == "catalogo")
    assert "Estoque" not in [m[0] for m in catalogo["menus"]]


def test_sem_o_catalogo_na_lista_o_estoque_continua_onde_esta():
    A = _web()
    so_estoque = [a for a in A.apps_for({"mooduo_estoque"}) if a["key"] == "estoque"]
    assert [a["key"] for a in A._apps_dentro_de_outro(so_estoque)] == ["estoque"]


def test_a_guarda_de_modulo_continua_valendo_para_os_enderecos_do_estoque():
    A = _web()
    from mooduo.web.guarda_modulos import modulo_do_caminho

    assert modulo_do_caminho("/estoque/movimentos", A.APPS) == "mooduo_estoque"


# ---------------------------------------------------------------------------------------------- formulário do produto
def test_formulario_do_produto_mostra_disponivel_comprado_e_vendido():
    import pathlib

    import mooduo.addons.mooduo_catalogo as C

    xml = pathlib.Path(C.__file__).parent / "views" / "catalogo_views.xml"
    root = ET.fromstring(xml.read_text(encoding="utf-8"))
    form = next(v for v in root.iter() if v.get("name") == "Cadastro de Produto completo")
    box = form.find(".//div[@name='button_box']")
    campos = {f.get("name"): f for f in box}
    assert list(campos) == ["estoque_atual", "qtd_comprada", "qtd_vendida", "preco_venda_atual"]
    assert [campos[n].get("string") for n in ("estoque_atual", "qtd_comprada", "qtd_vendida")] == ["Disponível", "Comprado", "Vendido"]
    assert all(campos[n].get("widget") == "statinfo" for n in campos)


# ------------------------------------------------------------------------------------------------ comprado e vendido
def _mov(env, produto, tipo, qtd, origem, motivo=None, ponto=None):
    from mooduo.addons.mooduo_entrada.importacao import ponto_padrao

    env["estoque.movimento"].create({"ponto_id": (ponto or ponto_padrao(env)).id, "produto_id": produto.id, "tipo": tipo,
                                     "quantidade": D(qtd), "origem": origem, "motivo": motivo, "criado_em": clock.now()})


def test_comprado_e_vendido_vem_dos_documentos_e_abatem_estorno_e_devolucao(make_env):
    with make_env("A") as env:
        p = env["core.produto"].create({"sku": "CV-1", "nome": "Produto comprado e vendido", "uom": "un", "preco_base": D("10")})
        outro = env["core.produto"].create({"sku": "CV-2", "nome": "Outro produto", "uom": "un", "preco_base": D("10")})
        assert E.comprado(env, p.id) == 0 and E.vendido(env, p.id) == 0
        _mov(env, p, "entrada", "10", "nfe_entrada")                       # NF-e de entrada: comprou 10
        _mov(env, p, "entrada", "5", "fatura_compra")                      # fatura de fornecedor avulsa: +5
        E.lancar(env, produto_id=p.id, tipo="entrada", quantidade_=D("3"), motivo="compra")        # entrada manual por compra: +3
        _mov(env, p, "saida", "-2", "devolucao_compra")                    # devolveu 2 ao fornecedor: −2
        _mov(env, p, "saida", "-4", "fatura_venda")                        # vendeu 4
        _mov(env, p, "saida", "-3", "pos.venda")                           # vendeu 3 no PDV
        _mov(env, p, "estorno", "3", "pos.venda.estorno")                  # cancelou a venda do PDV: volta 3
        _mov(env, p, "saida", "-1", "ordem_servico")                       # peça usada na OS: vendeu 1
        _mov(env, p, "entrada", "1", "devolucao_venda")                    # cliente devolveu 1
        # não são compra nem venda: ajuste de inventário e saída manual por entrega
        E.lancar(env, produto_id=p.id, tipo="entrada", quantidade_=D("2"), motivo="ajuste", motivo_ajuste="sobra")
        E.lancar(env, produto_id=p.id, tipo="saida", quantidade_=D("1"), motivo="entrega")
        _mov(env, outro, "entrada", "99", "nfe_entrada")                   # outro produto não entra na conta
        assert E.comprado(env, p.id) == D("16")                            # 10 + 5 + 3 − 2
        assert E.vendido(env, p.id) == D("4")                              # 4 + 3 − 3 + 1 − 1
        # o que a tela do produto mostra: o livro inteiro (disponível) e as duas somas; não o número importado da coluna
        _web()
        from mooduo.web.records import estoque_do_produto

        tela = estoque_do_produto(env, p.id)
        assert tela == {"estoque_atual": D("16") - D("4") + D("2") - D("1"), "qtd_comprada": D("16"), "qtd_vendida": D("4")}
        assert tela["estoque_atual"] == E.saldo(env, p.id) == D("13")
        assert estoque_do_produto(env, outro.id) == {"estoque_atual": D("99"), "qtd_comprada": D("99"), "qtd_vendida": D("0")}


def test_estorno_da_nfe_de_entrada_tira_da_quantidade_comprada(make_env):
    with make_env("A") as env:
        p = env["core.produto"].create({"sku": "CV-3", "nome": "Nota estornada", "uom": "un", "preco_base": D("1")})
        _mov(env, p, "entrada", "8", "nfe_entrada")
        _mov(env, p, "estorno", "-8", "nfe_entrada_estorno")
        assert E.comprado(env, p.id) == 0


def test_campos_comprado_e_vendido_existem_no_produto_sem_coluna_e_sem_calculo_na_leitura():
    _web()
    from mooduo.orm import registry

    campos = registry.get("core.produto")._fields
    for nome in ("qtd_comprada", "qtd_vendida"):
        assert campos[nome].readonly and not campos[nome].column and campos[nome].compute is None


# -------------------------------------------------------------------------------------------------------- na tela
import pytest  # noqa: E402


@pytest.fixture(scope="module")
def web():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


def test_grade_sem_o_aplicativo_estoque_e_catalogo_com_saldo_e_movimentos(web, conn, companies):
    from mooduo.seed import ADMIN_PASSWORD

    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})
    home = web.get("/").text
    assert 'data-app="estoque"' not in home and 'data-app="catalogo"' in home
    instalados = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state='installed'")}
    pagina = web.get("/produtos").text
    if "mooduo_estoque" in instalados:
        assert "/estoque/movimentos" in pagina and ">Saldo<" in pagina

