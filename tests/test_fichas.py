"""Fichas de cliente (PF/PJ) e de produto redesenhadas: topo estratégico, abas por tarefa,
foto/imagem do registro, situação de crédito e listas com as colunas que importam."""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from mooduo import views as V

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")
# Fora da ficha de propósito (a coluna continua no banco)
REMOVIDOS = {"tipo_pessoa": "a ficha já é de pessoa física ou jurídica (aparece como selo no título)"}
TOPO = {"duplicata_aberta", "duplicata_vencida", "credito_restante", "situacao_credito", "foto", "telefone",
        "telefone_2", "email", "cidade_uf", "vendedor_id", "limite_credito", "credito_autorizado",
        "solicitar_autorizacao_venda", "eh_cliente", "eh_fornecedor", "eh_funcionario", "eh_transporte",
        "eh_representante"}


def _form(conn, xml_id):
    return V.resolve(conn, "core.parceiro", "form", xml_id=xml_id)[0]


@pytest.mark.parametrize("tipo,xml_id,doc,titulo", [
    ("pf", None, "cpf", "nome"),
    ("pj", "mooduo_clientes.pessoa_juridica_form", "cnpj", "razao_social"),
])
def test_ficha_do_cliente_tem_topo_estrategico_e_cada_campo_uma_vez(conn, tipo, xml_id, doc, titulo):
    from mooduo.addons.mooduo_clientes.campos import CAMPOS

    root = _form(conn, xml_id)
    assert V.validate_tree("core.parceiro", "form", root) == []
    dentro_de_grade = {id(c) for g in root.iter("list") for c in g.iter("field")}
    nomes = [fe.get("name") for fe in root.iter("field") if id(fe) not in dentro_de_grade]
    assert len(nomes) == len(set(nomes)), sorted({n for n in nomes if nomes.count(n) > 1})
    for _item, nome, _f, pf, pj in CAMPOS:
        if (pf if tipo == "pf" else pj) and nome not in REMOVIDOS:
            assert nome in nomes, f"{nome} sumiu da ficha {tipo}"
    assert nomes.count("tipo_pessoa") == 1                      # radio Pessoa física x jurídica na ficha
    nb = root.find(".//notebook")
    nas_abas = {fe.get("name") for fe in nb.iter("field") if id(fe) not in dentro_de_grade}
    assert TOPO | {doc, titulo} <= set(nomes) and not ((TOPO | {doc, titulo}) & nas_abas)
    assert [p.get("string") for p in nb.findall("page")][0] == "Endereço"
    assert root.find(f".//group[@name='contato']/field[@name='{doc}']") is not None
    assert root.find(".//div[@name='title']/field[@name='foto']").get("widget") == "image"
    assert root.find(".//group[@name='papeis']").get("class") == "o-flags"
    for g in root.iter("group"):  # no máximo 5 campos por bloco
        if not any(c.tag == "group" for c in g):
            assert len([c for c in g if c.tag == "field"]) <= 5, g.get("name")


def test_situacao_e_credito_disponivel(conn):
    from mooduo.addons.mooduo_clientes.models import credito_restante, situacao_credito

    base = {"credito_autorizado": True, "limite_credito": Decimal("1000"), "duplicata_aberta": Decimal("300"),
            "debito_cheque": Decimal("100")}
    assert credito_restante(base) == Decimal("600") and situacao_credito(base) == "Liberado"
    assert situacao_credito({**base, "duplicata_aberta": Decimal("950")}) == "Limite usado"
    assert credito_restante({**base, "duplicata_aberta": Decimal("2000")}) == Decimal("0.00")
    assert situacao_credito({**base, "duplicata_vencida": Decimal("1")}) == "Com vencidos"
    assert situacao_credito({**base, "solicitar_autorizacao_venda": True}).startswith("Bloqueado")
    assert situacao_credito({}) == "Só à vista" and credito_restante({}) == Decimal("0.00")


def test_tipo_da_imagem_pela_assinatura():
    from mooduo.web.renderer import image_type

    assert image_type(PNG) == "image/png" and image_type(b"\xff\xd8\xff\xe0xx") == "image/jpeg"
    assert image_type(b"GIF89a...") == "image/gif" and image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert image_type(b"<svg onload=alert(1)>") is None and image_type(b"") is None


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_imagem_do_produto_sobe_aparece_e_respeita_a_empresa(web):
    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    pid = web.get("/api/pdv/produtos/PF-FRANGO").json()["id"]
    page = web.get(f"/produtos/{pid}").text
    assert 'class="o-button-box"' in page and "Em estoque" in page and "data-image-input" in page
    assert 'enctype="multipart/form-data"' in page
    vals = dict(re.findall(r'<input id="f-(nome|sku)" name="\1" value="([^"]*)"', page))
    base = {"nome": vals.get("nome") or "Frango", "sku": "PF-FRANGO", "preco_base": "10,00"}
    r = web.post(f"/produtos/{pid}", data=base, files={"imagem": ("x.svg", b"<svg/>", "image/svg+xml")})
    assert "PNG, JPG, WEBP ou GIF" in r.text
    r = web.post(f"/produtos/{pid}", data=base, files={"imagem": ("f.png", PNG, "image/png")})
    assert "Não foi salvo" not in r.text and f"/imagem/core.produto/{pid}/imagem" in r.text
    img = web.get(f"/imagem/core.produto/{pid}/imagem")
    assert img.status_code == 200 and img.content == PNG and img.headers["content-type"] == "image/png"
    assert img.headers["x-content-type-options"] == "nosniff"
    # salvar de novo sem escolher arquivo mantém a imagem
    web.post(f"/produtos/{pid}", data=base)
    assert web.get(f"/imagem/core.produto/{pid}/imagem").content == PNG
    # outra empresa não enxerga; campo fora da lista não é servido
    assert web.get(f"/imagem/core.produto/{pid}/nome").status_code == 404
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    assert web.get(f"/imagem/core.produto/{pid}/imagem").status_code == 404
    assert web.get("/imagem/core.produto/nao-e-uuid/imagem").status_code == 404


def test_listas_mostram_colunas_estrategicas(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    prod = web.get("/produtos?view=list").text
    for col in ("Categoria", "Estoque", "Margem", "Preço"):
        assert f">{col}<" in prod, col
    cli = web.get("/clientes?view=list").text
    for col in ("Código", "CPF/CNPJ", "Cidade", "Limite", "Em aberto"):
        assert f">{col}<" in cli, col
    assert ">E-mail<" not in cli


def _cpf() -> str:
    import random

    d = [random.randint(0, 9) for _ in range(9)]
    for n in (10, 11):
        s = sum(v * (n - i) for i, v in enumerate(d)) % 11
        d.append(0 if s < 2 else 11 - s)
    return "".join(map(str, d))


def test_ficha_pf_pela_tela_mostra_situacao_e_papeis(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    novo = web.get("/clientes/novo?tipo=fisica").text
    assert "Pessoa física" in novo and 'class="o-button-box"' not in novo  # sem números antes de salvar
    r = web.post("/clientes", data={"nome": "Maria Teste Ficha", "cpf": _cpf(), "eh_cliente": "1",
                                    "cidade": "Manaus", "estado": "AM", "credito_autorizado": "1",
                                    "limite_credito": "500,00"})
    assert "Não foi salvo" not in r.text and re.search(r"/clientes/[0-9a-f-]{36}", str(r.url))
    assert "Manaus/AM" in r.text and "Crédito disponível" in r.text and "Liberado" in r.text
    assert "R$ 500,00" in r.text
