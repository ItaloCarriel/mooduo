"""Relatórios como visões e o layout de documento (cabeçalho e cores por empresa)."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo import views as V
from mooduo.addons.mooduo_settings import relatorio as R
from tests.test_fatura import _cliente
from tests.test_entrada import _produto


def _limpar(env, company_id):
    env.conn.execute(
        """UPDATE core_company SET report_layout = NULL, report_cor_primaria = NULL,
                  report_cor_secundaria = NULL, report_slogan = NULL, report_rodape = NULL
            WHERE id = %s""",
        (company_id,),
    )


def test_visao_de_relatorio_valida_os_campos(make_env):
    with make_env("A") as env:
        root, prim, _exts = V.resolve(env.conn, "venda.pedido", "report")
        assert prim.xml_id == "mooduo_fatura.venda_report"
        assert root.find(".//t").get("t-call") == "external_layout"
        assert V.validate_tree("venda.pedido", "report", root) == []
        with pytest.raises(V.ViewError, match="nao_existe"):
            V.validate_view(env.conn, model="venda.pedido", vtype="report",
                            arch="<report><field name='nao_existe'/></report>")


def test_folha_a4_paisagem_e_tamanho_personalizado(make_env):
    with make_env("A") as env:
        paisagem = V.parse_arch(
            '<report string="Pedido" paper="A4" orientation="landscape"><div class="page"><h2>T</h2></div></report>')
        assert V.validate_tree("venda.pedido", "report", paisagem) == []
        folha = V.ler_folha(paisagem)
        assert (folha["width"], folha["height"]) == (297, 210) and "Paisagem" in folha["resumo"]
        nova = V.aplicar_folha(
            V.to_string(paisagem), paper="custom", orientation="portrait", width="180,5", height="90",
            margin_top="5", margin_right="6", margin_bottom="7", margin_left="8")
        assert 'paper="custom"' in nova and 'page-width="180.5"' in nova and 'page-height="90"' in nova
        custom = V.ler_folha(V.parse_arch(nova))
        assert (custom["width"], custom["height"]) == (180.5, 90)
        assert custom["margins"] == {"top": 5, "right": 6, "bottom": 7, "left": 8}
        ruim = V.parse_arch('<report paper="azul"><div class="page"/></report>')
        assert any("paper=" in e for e in V.validate_tree("venda.pedido", "report", ruim))
        with pytest.raises(V.ViewError, match="Largura"):
            V.aplicar_folha(nova, paper="custom", orientation="portrait", width="1", height="90",
                            margin_top="5", margin_right="5", margin_bottom="5", margin_left="5")


def test_impressao_usa_a_visao_e_o_layout_da_empresa(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        prod = _produto(env, "REL-1")
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "ref": "PV", "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item do relatório", "quantidade": D("3"), "preco_unitario": D("10"),
        })]})
        html = R.html_do_relatorio(env, "venda.pedido", ped)
        assert "r-layout-light" in html and "--r-primary:#0b6b57" in html
        assert "Item do relatório" in html and "Cliente da venda" in html and "R$ 30,00" in html
        assert "Empresa A" in html and "Pedido de venda" in html
        assert "external_layout" not in html  # o layout já foi aplicado no HTML
        assert "size: 210mm 297mm" in html
        conteudo, arquivo = R.pdf_do_relatorio(env, "venda.pedido", ped)
        assert arquivo == f"{ped.display_name} - {ped.id}.pdf"
        assert conteudo.startswith(b"%PDF")


def test_filial_herda_cabecalho_e_cores_da_matriz(make_env, companies):
    with make_env("A", allowed="AB", rollback=False) as env:
        env["core.company"].browse([companies["A"]]).write({
            "report_layout": "bold", "report_cor_primaria": "#112233",
            "report_cor_secundaria": "#445566", "report_slogan": "Da matriz",
        })
    try:
        with make_env("B", allowed="AB") as env:
            lay = R.layout_efetivo(env)
            assert lay["layout"] == "bold" and lay["cor_primaria"] == "#112233"
            assert lay["slogan"] == "Da matriz" and lay["origem"] == "herdado"
            assert "Empório" in (lay["origem_nome"] or "")
        with pytest.raises(ValueError, match="Cor principal"):
            with make_env("A", allowed="AB") as env:
                env["core.company"].browse([companies["A"]]).write({"report_cor_primaria": "azul"})
    finally:
        with make_env("A", allowed="AB", rollback=False) as env:
            _limpar(env, companies["A"])


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_tela_de_layout_salva_cores_e_so_admin_altera(web, make_env, companies):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    page = web.get("/configuracoes/layout")
    assert page.status_code == 200
    for nome in ("Claro", "Caixa", "Forte", "Listrado", "Bolhas", "Onda", "Pasta"):
        assert nome in page.text
    assert "Empresa A" in page.text and "Layout de documentos" in web.get("/configuracoes").text
    try:
        salvo = web.post("/configuracoes/layout", data={
            "report_layout": "wave", "report_cor_primaria": "#aa3300", "report_cor_secundaria": "#004455",
            "report_slogan": "Entrega no mesmo dia", "report_rodape": "Obrigado.",
        })
        assert "Layout dos documentos salvo" in salvo.text
        assert "r-layout-wave" in salvo.text and "#aa3300" in salvo.text and "Entrega no mesmo dia" in salvo.text
        ruim = web.post("/configuracoes/layout", data={
            "report_layout": "bold", "report_cor_primaria": "vermelho", "report_cor_secundaria": "#004455",
            "report_slogan": "", "report_rodape": "",
        })
        assert "Não foi salvo" in ruim.text and "#0B6B57" in ruim.text
        web.post("/login", data={"login": "ana", "senha": "mooduo"})
        recusa = web.post("/configuracoes/layout", data={"report_layout": "bold", "report_cor_primaria": "#000000",
                                                         "report_cor_secundaria": "#111111"})
        assert "Só administradores" in recusa.text
    finally:
        with make_env("A", rollback=False) as env:
            _limpar(env, companies["A"])
