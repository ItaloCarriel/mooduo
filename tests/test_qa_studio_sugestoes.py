"""Sugestões das edições do Studio levadas às visões dos arquivos (28/11/2026).

* Listas de venda, compra e OS: a situação usa o widget badge.
* Busca de vendas: campos Cliente, Vendedor e Data, com os rótulos Número e Referência;
  o filtro "De hoje" e o agrupamento "Data" permanecem.
* A lista de OS continua com as 9 colunas (incluindo Placa). Endereço, NF e Tipo ficaram
  de fora: o renderer ainda não tem colunas opcionais, e não criamos esse recurso aqui.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import mooduo.addons.mooduo_fatura  # noqa: F401  (registra venda.pedido / compra.pedido)
from mooduo import views as V
from mooduo.orm import registry
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from mooduo.web.renderer import SearchSpec

ADDONS = Path(__file__).resolve().parents[1] / "mooduo" / "addons"


def _arquitetura(model: str, vtype: str):
    views = V.file_views(ADDONS)
    raiz, _p, _e = V.resolve(None, model, vtype, views=views)
    return raiz


def _titulos(html: str) -> list[str]:
    titulos = []
    for bloco in re.findall(r"<th\b[^>]*>(.*?)</th>", html, re.S | re.I):
        texto = re.sub(r"<[^>]+>", "", bloco)
        texto = re.sub(r"\s+", " ", texto).strip()
        if texto:
            titulos.append(texto)
    return titulos


def test_situacao_das_listas_de_venda_compra_e_os_usa_badge():
    for model, campo in (("venda.pedido", "estado"), ("compra.pedido", "estado"), ("svc.ordem", "situacao_id")):
        el = next(c for c in _arquitetura(model, "list") if c.tag == "field" and c.get("name") == campo)
        assert el.get("widget") == "badge", model


def test_lista_de_os_mantem_nove_colunas_com_placa():
    cols = [c.get("name") for c in _arquitetura("svc.ordem", "list") if c.tag == "field"]
    assert cols == ["nome", "cliente_nome", "equipamento", "placa", "data_entrada",
                    "previsao_entrega", "situacao_id", "funcionario_id", "total"]
    assert {"endereco", "nf_numero", "tipo"}.isdisjoint(cols)


def test_busca_de_vendas_tem_cliente_vendedor_data_e_filtro_de_hoje():
    root = _arquitetura("venda.pedido", "search")
    assert [(f.get("name"), f.get("string")) for f in root if f.tag == "field"] == [
        ("nome", "Número"), ("ref", "Referência"), ("parceiro_id", "Cliente"),
        ("vendedor_id", "Vendedor"), ("data", "Data"),
    ]
    spec = SearchSpec(root, registry.get("venda.pedido"))
    assert spec.campos == [
        ("nome", "Número", False), ("ref", "Referência", False), ("parceiro_id", "Cliente", False),
        ("vendedor_id", "Vendedor", False), ("data", "Data", False),
    ]
    assert spec.filters["hoje"][1] == "De hoje"
    assert "faturado" in spec.filters and "cancelado" in spec.filters
    assert spec.groups["data"] == "Data"
    assert spec.groups["parceiro_id"] == "Cliente"
    assert spec.groups["vendedor_id"] == "Vendedor"


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_telas_de_venda_compra_e_os_abrem(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    vendas = web.get("/vendas?view=list")
    compras = web.get("/compras?view=list")
    servicos = web.get("/servicos?view=list")
    assert vendas.status_code == 200 and compras.status_code == 200 and servicos.status_code == 200
    assert "De hoje" in vendas.text and "Faturados" in vendas.text and "Cancelados" in vendas.text
    assert all(rotulo in vendas.text for rotulo in ("Número", "Referência", "Cliente", "Vendedor", "Data"))
    # Há pedidos na base de demonstração: a situação aparece como etiqueta.
    assert "o-badge" in vendas.text
    assert "o-badge" in compras.text
    # A lista de OS da demonstração pode vir vazia (aí não há <th>); as 9 colunas
    # com Placa já são conferidas em test_lista_de_os_mantem_nove_colunas_com_placa.
    titulos = _titulos(servicos.text)
    if titulos:
        assert "Placa" in titulos
        assert "Endereço" not in titulos and "Tipo" not in titulos
        assert "o-badge" in servicos.text
