"""Grade de moda (MVP): o modelo reúne cores e tamanhos; cada combinação escolhida vira um produto com SKU,
estoque e venda próprios (PDV), sem módulo à parte."""

from __future__ import annotations

import re
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient


def _ref():
    return "T" + uuid.uuid4().hex[:6].upper()


def test_sugerir_sku_tira_acento_e_espaco(database):
    from mooduo.addons.mooduo_catalogo.grade_moda import sugerir_sku

    assert sugerir_sku("CAM01", "Azul Marinho", "GG") == "CAM01-AZUL-MARINHO-GG"
    assert sugerir_sku("CAM01", "Pêssego", "P") == "CAM01-PESSEGO-P"


def _modelo(env, **extra):
    vals = {"nome": "Camiseta teste", "referencia": _ref(), "cores": " Azul ,Preto", "tamanhos": "P, M,G",
            "preco_base": "49.90", **extra}
    return env["catalogo.modelo_moda"].create(vals)


def test_modelo_normaliza_e_valida_eixos(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        assert m.cores == "Azul, Preto" and m.tamanhos == "P, M, G"
        assert len(list(m.combinacoes())) == 6
        with pytest.raises(ValueError, match="repetidos"):
            _modelo(env, cores="Azul, azul")
        with pytest.raises(ValueError, match="vírgula"):
            _modelo(env, tamanhos="P,,G")
        with pytest.raises(ValueError, match="código"):
            _modelo(env, referencia="çé ref")


def test_gerar_cria_um_produto_por_combinacao(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        ref = m.referencia
        criadas = m.gerar([("Azul", "P", f"{ref}-AZUL-P"), ("Preto", "G", f"{ref.lower()}-preto-g")])
        assert len(criadas) == 2
        prods = {(p.cor, p.tamanho_moda): p for p in criadas}
        azul = prods[("Azul", "P")]
        assert azul.sku == f"{ref}-AZUL-P" and azul.nome == "Camiseta teste - Azul - P"
        assert Decimal(str(azul.preco_base)) == Decimal("49.90")
        assert prods[("Preto", "G")].sku == f"{ref}-PRETO-G"          # SKU em maiúsculas
        assert m.browse(m.id).variacoes_qtd == 2
        # estoque é por variação: cada uma é um produto
        from mooduo.addons.mooduo_catalogo.models import registrar_estoque

        registrar_estoque(env, {azul.id: 5})
        assert Decimal(str(env["core.produto"].browse(azul.id).estoque_atual)) == 5
        assert Decimal(str(env["core.produto"].browse(prods[("Preto", "G")].id).estoque_atual or 0)) == 0


def test_gerar_recusa_combinacao_fora_da_grade_ou_repetida(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        ref = m.referencia
        with pytest.raises(ValueError, match="Marque"):
            m.gerar([])
        with pytest.raises(ValueError, match="não pertence"):
            m.gerar([("Verde", "P", f"{ref}-V-P")])
        with pytest.raises(ValueError, match="repetido"):
            m.gerar([("Azul", "P", f"{ref}-X"), ("Azul", "M", f"{ref}-X")])


def test_eixos_preservam_variacoes_cadastradas(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        m.gerar([("Azul", "P", f"{m.referencia}-AZUL-P")])
        with pytest.raises(ValueError, match="Mantenha"):
            m.write({"cores": "Preto"})
        m.write({"tamanhos": "P, M, G, GG"})                           # acrescentar tamanho pode
        assert len(list(m.browse(m.id).combinacoes())) == 8


def test_variacao_nao_troca_cor_nem_tamanho(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        (p,) = m.gerar([("Azul", "P", f"{m.referencia}-AZUL-P")])
        with pytest.raises(ValueError, match="não podem mudar"):
            p.write({"tamanho_moda": "M"})
        p.write({"nome": "Camiseta azul P"})                            # o resto do produto continua editável


def test_modelo_inativo_nao_gera(make_env):
    with make_env("A") as env:
        m = _modelo(env)
        m.write({"ativo": False})
        with pytest.raises(ValueError, match="Ative"):
            m.browse(m.id).gerar([("Azul", "P", f"{m.referencia}-AZUL-P")])


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_telas_do_modelo_e_da_grade(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    lista = web.get("/catalogo/modelos-moda?f=minha")
    assert lista.status_code == 200 and "Modelos de moda" in lista.text
    assert web.get("/catalogo/modelos-moda/novo").status_code == 200
    ref = _ref()
    r = web.post("/catalogo/modelos-moda", data={"nome": "Bermuda tela", "referencia": ref, "cores": "Bege, Preto",
                                                 "tamanhos": "38, 40", "preco_base": "89,90"})
    assert r.status_code == 200
    m = re.search(r"/catalogo/modelos-moda/([0-9a-f-]{36})", str(r.url)) or \
        re.search(r"/catalogo/modelos-moda/([0-9a-f-]{36})/grade", r.text)
    assert m, "o formulário salvo leva ao modelo e mostra o botão da grade"
    rid = m.group(1)
    g = web.get(f"/catalogo/modelos-moda/{rid}/grade")
    assert g.status_code == 200 and f"{ref}-BEGE-38" in g.text and "Gerar variações marcadas" in g.text
    chave = '["Bege", "38"]'
    r = web.post(f"/catalogo/modelos-moda/{rid}/grade",
                 data={"combinacao": [chave], f"sku.{chave}": f"{ref}-BEGE-38"})
    assert r.status_code == 200 and "Variações criadas: 1" in r.text and "Cadastrada" in r.text
    # a variação já vende no PDV pelo SKU
    p = web.get(f"/api/pdv/produtos/{ref}-BEGE-38")
    assert p.status_code == 200 and p.json()["nome"] == "Bermuda tela - Bege - 38"
    # combinação repetida volta para a grade com a mensagem, sem erro 500
    r = web.post(f"/catalogo/modelos-moda/{rid}/grade", data={"combinacao": ['["Verde", "38"]'],
                                                             'sku.["Verde", "38"]': f"{ref}-V"})
    assert r.status_code == 200 and "não pertence" in r.text
    # o produto mostra de qual modelo é a variação
    pid = p.json()["id"]
    assert "Variação de moda" in web.get(f"/produtos/{pid}").text
