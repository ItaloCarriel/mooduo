"""Cadastro de Produto (docs/specs/Cadastro_Produto.md): cobertura da especificação,
buscas só de registros existentes, reforma travada, grades, cálculos, PDV, empresas e outbox."""

from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo import views as V
from mooduo.addons.mooduo_catalogo.campos import CAMPOS, calc_custo
from mooduo.orm import AccessError, Filter, registry

ABAS = ["Cadastro", "Formação de Preço", "Tributação de Saída", "PIS/COFINS/IPI", "Outros", "Opções Sim/Não",
        "Grades do Produto", "Somente Leitura"]

# Itens da especificação, aba por aba (texto da especificação → tem de existir em CAMPOS)
ESPEC = {
    "Cadastro": ["Nome", "Código de barras", "Código da empresa", "Código original", "Código do fornecedor",
                 "Referência do fornecedor", "NCM", "CEST", "Grupo de tributação", "Grade", "Unidade", "Embalagem",
                 "Quantidade por embalagem", "Peso líquido", "Peso bruto", "Fabricante", "Marca", "Linha", "Sublinha",
                 "Cor", "Localização", "Tipo de produto", "Classe de desconto", "Classe de comissão", "Categoria",
                 "Observação", "Código interno (gerado pelo sistema)", "Código visível ao operador"],
    "Formação de Preço": ["Valor de compra", "Compra média", "Compra anterior", "IPI de compra", "Custo fixo",
                          "Custo variável", "Frete", "Comissão de varejo", "Comissão de atacado", "Comissão geral",
                          "ICMS de compra", "ICMS de venda", "FECOEP", "ICMS ST unitário de compra", "Custo de varejo",
                          "Custo de atacado", "Preço de varejo", "Preço de atacado", "Preço a prazo", "Preço de caixa",
                          "Preço de revendedor", "Margem de varejo", "Margem de atacado", "Margem de revenda",
                          "Percentual de atacado", "Quantidade mínima de atacado", "Desconto à vista",
                          "Preço de varejo extra 1", "Preço de varejo extra 2", "Preço de atacado extra 1",
                          "Preço de atacado extra 2", "Em promoção", "Valor da promoção", "Percentual da promoção",
                          "Data inicial", "Data final"],
    "Tributação de Saída": ["Origem", "CST/CSOSN", "Classificação fiscal", "Alíquota", "Alíquota de crédito", "FECOEP",
                            "Código do selo", "Enquadramento de IPI", "Modalidade ICMS", "Modalidade ST", "MVA",
                            "Alíquota ST", "Ad rem retido", "% biodiesel", "Motivo", "Deduz ICMS desonerado",
                            "Nacional", "Importada", "CST IBS/CBS", "Classe tributária", "% CBS", "Redução CBS",
                            "Redução IBS UF", "Redução IBS município", "CST IS", "Classe IS", "Usar tributação padrão"],
    "PIS/COFINS/IPI": ["CST PIS", "CST COFINS", "% PIS", "% COFINS", "CST IPI", "Tipo alíquota IPI", "CFOP",
                       "Natureza da receita", "% IPI"],
    "Outros": ["Estoque máximo", "Estoque mínimo", "Dias de venda", "Dias de reposição", "Dias do período",
               "Saídas do período", "Dias de vencimento na balança", "Data da última compra",
               "Quantidade da última compra", "Desconto máximo", "Registro Anvisa", "Descrição ANP", "% GLP",
               "% gás nacional", "% gás importado", "Valor por kg"],
    "Opções Sim/Não": ["Inativo", "Data em que ficou inativo", "Controla validade", "Controla série",
                       "Permite alterar descrição na venda", "Mão de obra", "Controlado", "Combustível", "Antibiótico",
                       "Farmácia Popular", "De terceiros", "Balança", "Balança checkout", "Balança por peso",
                       "Fracionado", "Diversos", "Não gera comissão", "Não gera comissão na promoção",
                       "Não gera comissão na Farmácia Popular", "Usa comissão variável", "Usa comissão do produto",
                       "Não valida estoque", "Não valida GTIN", "Não permite desconto", "IPPT", "IAT",
                       "Código da guia da farmácia", "Agrotóxico", "Situação ABC", "Quantidade de produção",
                       "Não desconta na OS", "Código de barras para abatimento na nota"],
    "Somente Leitura": ["Data de cadastro", "Firma", "Data da última alteração", "Data da última alteração de preço",
                        "Estoque atual", "Marca de enviado na replicação", "Data da última importação de estoque"],
}
# Ficha redesenhada: abas por tarefa (a especificação continua sendo a lista de itens acima).
ABAS_FORM = ["Preços", "Fiscal", "Estoque e logística", "Classificação", "Grades", "Venda e PDV", "Outras informações"]
TOPO = {"nome", "imagem", "sku", "gtin", "preco_base", "valor_compra", "margem_varejo", "uom", "categoria_id", "ativo",
        "company_id", "shared", "estoque_atual", "qtd_comprada", "qtd_vendida", "preco_venda_atual"}
# Fora da ficha de propósito (a coluna continua no banco): redundantes ou de controle interno.
REMOVIDOS = {"inativo": "o 'Ativo' do topo grava inativo e a data",
             "enviado_replicacao": "marca interna da replicação antiga",
             "sync_status": "a barra de status da ficha já mostra a nuvem",
             "version": "contador técnico de concorrência"}
GRADES = {  # campo one2many → colunas exigidas pela especificação
    "reducoes_uf_ids": ["uf", "reducao_icms_percentual", "reducao_st_percentual", "aplica_consumidor",
                        "aplica_contribuinte", "aplica_produtor_rural"],
    "origens_combustivel_ids": ["indicador_importacao", "uf", "percentual_originario_uf"],
    "especies_pagamento_ids": ["especie"],
    "semelhantes_ids": ["codigo_barras", "descricao", "quantidade", "valor_unitario", "principal"],
    "precos_filial_ids": ["filial_id", "varejo_percentual", "varejo_valor", "atacado_percentual", "atacado_valor"],
    "referencias_fornecedor_ids": ["fornecedor_id", "referencia"],
}
REFORMA = ["ibs_cbs_cst", "ibs_cbs_classe_tributaria", "cbs_percentual", "cbs_reducao_percentual",
           "ibs_uf_reducao_percentual", "ibs_municipio_reducao_percentual"]


def P():
    return registry.get("core.produto")


def _form(conn):
    root, _p, _e = V.resolve(conn, "core.produto", "form")
    return root


def _ncm(env, code="09012100"):
    return env["fiscal.ncm"].search(Filter.eq("codigo", code), limit=1).id


def _grupo(env, nome="Alimentos — redução de 60%"):
    return env["fiscal.grupo_tributacao"].search(Filter.eq("nome", nome), limit=1)


# --------------------------------------------------------------------------- cobertura da especificação
def test_checklist_cobre_cada_item_da_especificacao(conn):
    itens = {}
    for aba, _bloco, item, nome, _f in CAMPOS:
        assert aba in ABAS, aba
        itens.setdefault(aba, []).append(item)
        assert nome in P()._fields, f"{item} → {nome} não existe no produto"
        assert re.fullmatch(r"[a-z][a-z0-9_]*", nome), nome  # nomes descritivos, sem nomes físicos antigos
    for aba, esperados in ESPEC.items():
        for item in esperados:
            assert any(item == i or i.startswith(item + " ") for i in itens[aba]), f"{aba}: falta {item!r}"
    assert {c[3] for c in CAMPOS if c[0] == "Grades do Produto"} >= {"semelhantes_ids", "precos_filial_ids",
                                                                       "referencias_fornecedor_ids"}
    assert len({c[3] for c in CAMPOS}) == len(CAMPOS)  # um campo por item


def test_formulario_tem_topo_estrategico_abas_por_tarefa_e_blocos_de_ate_5(conn):
    root = _form(conn)
    pages = root.findall(".//notebook/page")
    assert [p.get("string") for p in pages] == ABAS_FORM
    assert V.validate_tree("core.produto", "form", root) == []
    todos = [fe.get("name") for fe in root.iter("field") if fe.get("name")]
    nomes_form = set(todos)
    for _aba, _b, item, nome, _f in CAMPOS:
        if nome in REMOVIDOS:
            assert nome not in nomes_form, f"{nome} saiu da ficha ({REMOVIDOS[nome]})"
        else:
            assert nome in nomes_form, f"{item} ({nome}) não aparece no formulário"
    # cada campo uma vez só (fora as colunas das grades)
    grade_cols = {c.get("name") for g in root.iter("list") for c in g}
    simples = [n for n in todos if n not in grade_cols]
    assert len(simples) == len(set(simples)), sorted({n for n in simples if simples.count(n) > 1})
    # topo: só o estratégico, fora das abas
    nb = root.find(".//notebook")
    nas_abas = {fe.get("name") for fe in nb.iter("field")}
    assert TOPO <= nomes_form and not (TOPO & nas_abas)
    box = root.find(".//div[@name='button_box']")
    assert [f.get("name") for f in box] == ["estoque_atual", "qtd_comprada", "qtd_vendida", "preco_venda_atual"]
    assert root.find(".//div[@name='title']/field[@name='imagem']").get("widget") == "image"
    # no máximo 5 campos por bloco visível
    for g in root.iter("group"):
        if any(c.tag == "group" for c in g):
            continue
        assert len([c for c in g if c.tag == "field"]) <= 5, g.get("name")
    # a aba principal começa pelo essencial e os extras ficam recolhidos
    assert pages[0].find("./group[@collapsible='1']") is not None
    assert root.find(".//group[@name='venda']/field[@name='sku']") is not None
    # grades com as colunas da especificação
    for fname, cols in GRADES.items():
        fe = root.find(f".//field[@name='{fname}']")
        assert fe is not None and fe.find("list") is not None
        assert [c.get("name") for c in fe.find("list")][:len(cols)] == cols
    assert root.find(".//field[@name='referencias_fornecedor_ids']").get("widget") == "grid_dialog"


def test_validacao_da_grade_aponta_coluna_inexistente():
    root = ET.fromstring("<form><field name='semelhantes_ids'><list><field name='nao_existe'/></list></field></form>")
    errs = V.validate_tree("core.produto", "form", root)
    assert any("nao_existe" in e for e in errs)


# --------------------------------------------------------------------------- buscas (lookups)
def test_buscas_so_escolhem_registros_existentes_e_visiveis(make_env):
    with make_env("A") as env:
        with pytest.raises((psycopg.errors.ForeignKeyViolation, AccessError)):
            env["core.produto"].create({"sku": "LK-1", "nome": "x", "ncm_id": uuid.uuid4()})
    with make_env("A") as env:
        with pytest.raises((psycopg.errors.ForeignKeyViolation, AccessError)):
            env["core.produto"].create({"sku": "LK-2", "nome": "x", "marca_id": uuid.uuid4()})
    with make_env("B", rollback=False) as env:
        so_b = env["catalogo.marca"].create({"nome": "Marca só da Cantina"})
    try:
        with make_env("A") as env:
            assert not env["catalogo.marca"].browse([so_b.id])
            with pytest.raises(AccessError):
                env["core.produto"].create({"sku": "LK-3", "nome": "x", "marca_id": so_b.id})
            p = env["core.produto"].create({"sku": "LK-4", "nome": "x"})
            with pytest.raises(AccessError):
                p.write({"marca_id": so_b.id})
        with make_env("A") as env:
            sub = env["catalogo.sublinha"].search(Filter.eq("nome", "Cafés"), limit=1)
            bebidas = env["catalogo.linha"].search(Filter.eq("nome", "Bebidas"), limit=1)
            with pytest.raises(ValueError, match="sublinha"):
                env["core.produto"].create({"sku": "LK-5", "nome": "x", "linha_id": bebidas.id, "sublinha_id": sub.id})
            p = env["core.produto"].create({"sku": "LK-6", "nome": "x", "sublinha_id": sub.id})
            assert p.linha_id == sub.linha_id  # a linha vem da sublinha
    finally:
        with make_env("B", rollback=False) as env:
            env.conn.execute("DELETE FROM catalogo_marca WHERE id = %s", (so_b.id,))


def test_ncm_e_cest_validam_os_digitos(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "1234.56.78", "descricao": "Teste"})
        assert n.codigo == "12345678" and n.display_name.startswith("1234.56.78")
        with pytest.raises(ValueError, match="8 números"):
            env["fiscal.ncm"].create({"codigo": "123", "descricao": "x"})
        with pytest.raises(ValueError, match="7 números"):
            env["fiscal.cest"].create({"codigo": "12", "descricao": "x"})


# --------------------------------------------------------------------------- reforma tributária
def test_reforma_vem_do_grupo_e_fica_travada(make_env):
    with make_env("A") as env:
        g = _grupo(env)
        p = env["core.produto"].create({"sku": "RF-1", "nome": "Arroz", "grupo_tributacao_id": g.id,
                                        "imposto_seletivo_cst": "000", "imposto_seletivo_classe_tributaria": "000001"})
        assert p.ibs_cbs_cst == "200" and p.ibs_cbs_classe_tributaria == "200034"
        assert p.cbs_reducao_percentual == Decimal("60") and p.ibs_municipio_reducao_percentual == Decimal("60")
        for k in REFORMA:
            assert P()._fields[k].readonly
            with pytest.raises(ValueError):
                p.write({k: "1"})
            with pytest.raises(ValueError):
                env["core.produto"].create({"sku": "RF-X", "nome": "x", k: "1"})
        # muda o grupo → os produtos acompanham
        g.write({"cbs_reducao_percentual": Decimal("40")})
        assert env["core.produto"].browse([p.id]).cbs_reducao_percentual == Decimal("40")
        # troca de grupo e "usar tributação padrão"
        p.write({"usar_tributacao_padrao": True})
        padrao = env["fiscal.grupo_tributacao"].search(Filter.eq("padrao", True), limit=1)
        p = env["core.produto"].browse([p.id])
        assert p.grupo_tributacao_id == padrao.id and p.ibs_cbs_cst == padrao.ibs_cbs_cst
        assert p.imposto_seletivo_cst == "000"
    # no formulário os campos da reforma são só leitura e o grupo trava com "usar padrão"
    with make_env("A") as env:
        from mooduo.web.renderer import FormHelper

        root = _form(env.conn)
        R = FormHelper(env, P(), root, row={"id": uuid.uuid4(), "usar_tributacao_padrao": True}, submitted=None,
                       names={}, active_company="")
        for k in REFORMA:
            assert R.readonly(root.find(f".//field[@name='{k}']"))
        assert R.readonly(root.find(".//field[@name='grupo_tributacao_id']"))
        assert "cbs_percentual" not in {e.get("name") for e in R.editable_fields()}


# --------------------------------------------------------------------------- cálculos
def test_calculos_de_custo_margem_preco_e_promocao(make_env):
    with make_env("A") as env:
        p = env["core.produto"].create({
            "sku": "CL-1", "nome": "Biscoito", "valor_compra": Decimal("10.00"), "frete_percentual": Decimal("5"),
            "custo_fixo_percentual": Decimal("10"), "icms_compra_percentual": Decimal("5"),
            "comissao_varejo_percentual": Decimal("2"), "comissao_atacado_percentual": Decimal("1"),
            "icms_st_compra_valor": Decimal("0.50"), "margem_varejo": Decimal("50")})
        # 10 × (1 + (5 + 10 + 2 − 5)/100) + 0,50 = 11,70 ; atacado: 10 × 1,11 + 0,50 = 11,60
        assert p.custo_varejo == Decimal("11.70") and p.custo_atacado == Decimal("11.60")
        assert calc_custo(p._records[0], "varejo") == Decimal("11.70")
        assert p.preco_base == Decimal("17.55")  # margem → preço
        t0 = p.preco_alterado_em
        p.write({"preco_base": Decimal("23.40")})  # preço → margem
        assert p.margem_varejo == Decimal("100.00") and p.preco_alterado_em >= t0
        p.write({"valor_compra": Decimal("20.00")})  # custo mudou → margem recalculada
        p = env["core.produto"].browse([p.id])
        assert p.custo_varejo == Decimal("22.90") and p.margem_varejo == Decimal("2.18")
        p.write({"percentual_atacado": Decimal("10")})
        assert p.preco_atacado == Decimal("21.06")
        assert p.margem_atacado is not None
        p.write({"percentual_promocao": Decimal("20")})
        assert p.preco_promocao == Decimal("18.72")
        p.write({"preco_promocao": Decimal("21.06")})
        assert p.percentual_promocao == Decimal("10.00")
        with pytest.raises(ValueError, match="termina antes"):
            p.write({"promocao_inicio": "2026-12-10", "promocao_fim": "2026-12-01"})
        with pytest.raises(ValueError, match="preço promocional"):
            env["core.produto"].create({"sku": "CL-2", "nome": "x", "em_promocao": True})
        p.write({"em_promocao": True})
        p = env["core.produto"].browse([p.id])
        assert p.promocao_vigente is True and p.preco_venda_atual == Decimal("21.06")
        # alterar só o nome não mexe na data do preço; inativar grava a data
        before = p.preco_alterado_em
        p.write({"nome": "Biscoito integral"})
        assert env["core.produto"].browse([p.id]).preco_alterado_em == before
        p.write({"inativo": True})
        p = env["core.produto"].browse([p.id])
        assert p.ativo is False and p.inativo_desde is not None
        p.write({"inativo": False})
        assert env["core.produto"].browse([p.id]).inativo_desde is None
        assert p.empresa_cadastro_id == env.company_id and p.codigo_interno > 0


def test_ibpt_sugerido_pelo_ncm_e_estoque_importado(make_env):
    from mooduo.addons.mooduo_catalogo.models import registrar_estoque

    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999999", "descricao": "Teste IBPT",
                                      "ibpt_aliquota_nacional": Decimal("13.45"), "ibpt_aliquota_importada": Decimal("15")})
        p = env["core.produto"].create({"sku": "IB-1", "nome": "x", "ncm_id": n.id})
        assert p.ibpt_aliquota_nacional == Decimal("13.45") and p.ibpt_aliquota_importada == Decimal("15")
        with pytest.raises(ValueError):
            p.write({"estoque_atual": 5})  # somente leitura na tela/API
        assert registrar_estoque(env, {p.id: "12.5"}) == 1
        p = env["core.produto"].browse([p.id])
        assert p.estoque_atual == Decimal("12.500") and p.estoque_importado_em is not None


# --------------------------------------------------------------------------- grades
def test_grades_crud_payload_e_isolamento(make_env, companies):
    with make_env("A") as env:
        forn = env["core.parceiro"].create({"nome": "Fornecedor grade"})
        p = env["core.produto"].create({
            "sku": "GR-1", "nome": "Gasolina comum",
            "reducoes_uf_ids": [{"uf": "AM", "reducao_icms_percentual": Decimal("10"), "aplica_consumidor": True}],
            "origens_combustivel_ids": [("create", {"indicador_importacao": "0", "uf": "AM",
                                                    "percentual_originario_uf": Decimal("100")})],
            "especies_pagamento_ids": [{"especie": "17"}],
            "semelhantes_ids": [{"codigo_barras": "789.1", "descricao": "Galão"}],
            "precos_filial_ids": [{"filial_id": companies["B"], "varejo_valor": Decimal("6.10")}],
            "referencias_fornecedor_ids": [{"fornecedor_id": forn.id, "referencia": "GAS-C"}]})
        p = env["core.produto"].browse([p.id])
        assert all(len(getattr(p, k)) == 1 for k in GRADES)
        sem = env["catalogo.produto_semelhante"].browse(p.semelhantes_ids)
        assert sem.codigo_barras == "7891" and sem.quantidade == Decimal("1")
        red = p.reducoes_uf_ids[0]
        p.write({"reducoes_uf_ids": [("update", red, {"reducao_icms_percentual": Decimal("20")}),
                                     ("create", {"uf": "PA"})],
                 "especies_pagamento_ids": [("delete", p.especies_pagamento_ids[0])]})
        p = env["core.produto"].browse([p.id])
        assert len(p.reducoes_uf_ids) == 2 and p.especies_pagamento_ids == []
        assert env["catalogo.produto_reducao_uf"].browse([red]).reducao_icms_percentual == Decimal("20")
        # o evento do produto leva as linhas
        ev = env["sync.outbox"].search(Filter.eq("aggregate_id", p.id), order="seq desc", limit=1)
        assert ev.event_type == "core.produto.alterado"
        assert {r["uf"] for r in ev.payload["reducoes_uf_ids"]} == {"AM", "PA"}
        assert ev.payload["referencias_fornecedor_ids"][0]["referencia"] == "GAS-C"
        # linha de outro produto não pode ser alterada por este
        outro = env["core.produto"].create({"sku": "GR-2", "nome": "outro"})
        with pytest.raises(AccessError):
            outro.write({"reducoes_uf_ids": [("delete", red)]})
        with pytest.raises(ValueError, match="cadastros não são apagados"):
            outro.unlink()
        pid = p.id
        # outra empresa não enxerga as linhas (RLS segue o produto)
        env.conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(companies["B"]) + "}",))
        assert env.conn.execute("SELECT count(*) FROM catalogo_produto_reducao_uf WHERE produto_id = %s",
                                (pid,)).fetchone()[0] == 0


# --------------------------------------------------------------------------- tabelas de apoio: empresa e outbox
def test_tabelas_de_apoio_publicam_eventos_e_respeitam_empresa(make_env, companies):
    with make_env("A") as env:
        m = env["catalogo.marca"].create({"nome": "Marca evento"})
        ev = env["sync.outbox"].search(Filter.eq("aggregate_id", m.id), limit=1)
        assert ev.event_type == "catalogo.marca.criado" and ev.company_id == companies["A"]
        with pytest.raises(AccessError):
            env["catalogo.marca"].create({"nome": "invasão", "company_id": companies["B"]})
        g = env["fiscal.grupo_tributacao"].create({"nome": "Grupo da A", "ibs_cbs_classe_tributaria": "000.001"})
        assert g.ibs_cbs_classe_tributaria == "000001"
        with pytest.raises(ValueError, match="6 números"):
            g.write({"ibs_cbs_classe_tributaria": "12"})
    with make_env("B") as env:
        assert not env["catalogo.marca"].search(Filter.eq("nome", "Marca evento"))


# --------------------------------------------------------------------------- migração do NCM em texto
def test_migracao_converte_ncm_texto_em_busca(make_env):
    sql_all = (Path(__file__).parents[1] / "mooduo/addons/mooduo_catalogo/migrations/0001_catalogo.sql").read_text()
    part = sql_all[sql_all.index("-- NCM em texto"):sql_all.index("ALTER TABLE core_produto DROP COLUMN ncm")]
    with make_env("A", allowed="ABC") as env:
        c = env.conn
        c.execute("ALTER TABLE core_produto ADD COLUMN ncm char(8)")
        p1 = env["core.produto"].create({"sku": "MG-1", "nome": "com NCM conhecido"})
        p2 = env["core.produto"].create({"sku": "MG-2", "nome": "com NCM novo"})
        c.execute("UPDATE core_produto SET ncm = '09012100' WHERE id = %s", (p1.id,))
        c.execute("UPDATE core_produto SET ncm = '11112222', ativo = false WHERE id = %s", (p2.id,))
        c.execute(part)
        r1 = c.execute("SELECT n.codigo, p.inativo FROM core_produto p JOIN fiscal_ncm n ON n.id = p.ncm_id "
                       "WHERE p.id = %s", (p1.id,)).fetchone()
        r2 = c.execute("SELECT n.codigo, n.descricao, p.inativo, p.inativo_desde IS NOT NULL FROM core_produto p "
                       "JOIN fiscal_ncm n ON n.id = p.ncm_id WHERE p.id = %s", (p2.id,)).fetchone()
        assert r1 == ("09012100", False)
        assert r2[0] == "11112222" and "revise" in r2[1] and r2[2] is True and r2[3] is True
        assert "ncm" not in P()._fields


# --------------------------------------------------------------------------- tela e PDV
@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _rid(r):
    return str(r.url).split("?")[0].rsplit("/", 1)[-1]


def test_cadastro_pela_tela_com_grades(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    page = web.get("/produtos/novo").text
    for aba in ABAS_FORM:
        assert aba in page
    assert "data-grid-template" in page and "data-dialog-open" in page and "o-collapsible" in page
    ncm = re.findall(r"/catalogo/ncm/([0-9a-f-]{36})", web.get("/catalogo/ncm?q=09012100").text)[0]
    r = web.post("/produtos", data={
        "nome": "Chá especial", "sku": "TL-CHA", "preco_base": "40,00", "ncm_id": ncm, "_tab": "grades",
        "semelhantes_ids.0.id": "", "semelhantes_ids.0.codigo_barras": "7899990000011",
        "semelhantes_ids.0.descricao": "Caixa", "semelhantes_ids.0.quantidade": "12",
        "semelhantes_ids.1.id": "", "semelhantes_ids.1.codigo_barras": "",  # linha nova em branco: ignorada
        "reducoes_uf_ids.0.id": "", "reducoes_uf_ids.0.uf": "RR", "reducoes_uf_ids.0.reducao_icms_percentual": "12,5",
        "reducoes_uf_ids.0.aplica_contribuinte": "1",
        "valor_compra": "20,00", "margem_varejo": "", "cfop_saida": "5.102"})
    assert "salvo" in r.text and "?tab=grades" in str(r.url)
    pid = _rid(r)
    assert 'value="7899990000011"' in r.text and 'value="12,5"' in r.text
    lid = re.search(r'name="semelhantes_ids\.0\.id" value="([0-9a-f-]{36})"', r.text).group(1)
    rid = re.search(r'name="reducoes_uf_ids\.0\.id" value="([0-9a-f-]{36})"', r.text).group(1)
    pdv = web.get("/api/pdv/produtos/TL-CHA").json()
    assert pdv["cfop"] == "5102" and "7899990000011" in pdv["codigos_barras"]
    assert pdv["tributacao"]["reducoes_uf"][0]["uf"] == "RR"
    # altera uma linha, remove outra, acrescenta uma
    base = {"nome": "Chá especial", "sku": "TL-CHA", "preco_base": "40,00", "ncm_id": ncm}
    r = web.post(f"/produtos/{pid}", data={**base,
        "semelhantes_ids.0.id": lid, "semelhantes_ids.0.codigo_barras": "7899990000011",
        "semelhantes_ids.0.descricao": "Caixa com 12", "semelhantes_ids.0.quantidade": "12",
        "reducoes_uf_ids.0.id": rid, "reducoes_uf_ids.0.uf": "RR", "reducoes_uf_ids.0.__del": "1",
        "especies_pagamento_ids.5.id": "", "especies_pagamento_ids.5.especie": "17"})
    assert "salvo" in r.text
    assert 'value="Caixa com 12"' in r.text and 'name="reducoes_uf_ids.0.id"' not in r.text
    assert 'value="17" selected' in r.text
    assert "Formas de pagamento aceitas" in r.text and "1 linha" in r.text  # histórico mostra a grade
    # linha obrigatória incompleta: erro claro, abre a aba da grade, nada salvo
    r = web.post(f"/produtos/{pid}", data={**base, "semelhantes_ids.0.id": lid,
        "semelhantes_ids.0.codigo_barras": "7899990000011", "semelhantes_ids.0.descricao": "Caixa com 12",
        "semelhantes_ids.0.quantidade": "12", "semelhantes_ids.9.id": "", "semelhantes_ids.9.descricao": "sem código"})
    assert "Produtos semelhantes, linha 2: preencha Código de barras" in r.text
    assert 'data-tab="grades" class="active"' in r.text
    # salvar igual não gera evento
    r = web.post(f"/produtos/{pid}", data={**base, "semelhantes_ids.0.id": lid,
        "semelhantes_ids.0.codigo_barras": "7899990000011", "semelhantes_ids.0.descricao": "Caixa com 12",
        "semelhantes_ids.0.quantidade": "12", "especies_pagamento_ids.0.id": re.search(
            r'name="especies_pagamento_ids\.0\.id" value="([0-9a-f-]{36})"', web.get(f"/produtos/{pid}").text).group(1),
        "especies_pagamento_ids.0.especie": "17"})
    assert "Nada mudou" in r.text


def test_api_pdv_compacta_e_isolada_por_loja(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    d = web.get("/api/pdv/produtos/CAFE-250").json()
    for k in ("codigo_barras", "nome", "unidade", "precos", "promocao", "estoque", "ncm", "cfop", "tributacao"):
        assert k in d
    assert d["ncm"] == "09012100" and d["cfop"] == "5102" and d["tributacao"]["cst_csosn"] == "102"
    assert d["tributacao"]["ibs_cbs"]["cst"] == "200" and d["promocao"]["preco"] == "27.90"
    assert web.get("/api/pdv/produtos/17890000000014").json()["id"] == d["id"]  # código do semelhante
    assert web.get(f"/api/pdv/produtos/{d['codigo_interno']}").json()["id"] == d["id"]
    lst = web.get("/api/pdv/produtos?q=café").json()
    assert lst["total"] >= 1 and all("precos" in x for x in lst["produtos"])
    assert web.get("/api/pdv/produtos/PF-FRANGO").status_code == 404  # produto da Cantina
    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    assert web.get("/api/pdv/produtos/PF-FRANGO").status_code == 200
    assert web.get("/api/pdv/produtos?alterados_desde=ontem").status_code == 422


def test_telas_das_tabelas_de_apoio(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    for path in ("/catalogo/tipos-produto", "/catalogo/ncm", "/catalogo/cest", "/catalogo/grupos-tributacao",
                 "/catalogo/fabricantes",
                 "/catalogo/marcas", "/catalogo/linhas", "/catalogo/sublinhas"):
        r = web.get(path)
        assert r.status_code == 200 and "Tabelas" in r.text, path
        assert web.get(path + "/novo").status_code == 200
    r = web.post("/catalogo/ncm", data={"codigo": "0402.10.10", "descricao": "Leite em pó"})
    assert "salvo" in r.text and "0402.10.10" in r.text
    r = web.post("/catalogo/ncm", data={"codigo": "0402", "descricao": "curto"})
    assert "8 números" in r.text
    r = web.post("/catalogo/marcas", data={"nome": "Marca pela tela"})
    assert "Marca pela tela salva" in r.text                     # marca é feminino (SM-39)
