"""mooduo_entrada: telas — lista, nota (ficha), item, confirmação, conferência e contas a pagar."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_dfe import servico as S
from mooduo.addons.mooduo_dfe.sefaz import resposta
from tests.test_entrada import CHAVE, nfe_xml


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _env(conn, companies):
    return db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]])


def test_fluxo_pelas_telas(web, conn, companies):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    with _env(conn, companies) as env:
        S.gravar_documento(env, "nfe", resposta.Documento("000000000009001", "procNFe_v4.00.xsd", nfe_xml().encode()))
        did = env.conn.execute("SELECT id FROM dfe_documento WHERE nsu = %s", ("000000000009001",)).fetchone()[0]
    try:
        # o app não tem ícone na grade (abre por Compras › Entrada de mercadoria); a lista abre vazia, com o botão
        # de entrar pela nota recebida
        assert 'data-app="entrada"' not in web.get("/").text
        tabela = web.get("/entrada/tabelas/cfops?q=1.102").text
        assert "1102" in tabela and "Compra para comercialização" in tabela
        t = web.get("/entrada").text
        assert "Dar entrada" in t and "/dfe?aba=nfe" in t

        r = web.post("/entrada/iniciar", data={"documento_id": str(did)}, follow_redirects=False)
        assert r.status_code in (302, 303)
        nota = web.get(r.headers["location"]).text
        for esperado in ("NF-e 1234", "FORNECEDOR LTDA", CHAVE, "Racao Premium 25kg", "Sem produto", "Falta resolver para confirmar",
                         "Opções da entrada", "Conferência", "Contas a pagar"):
            assert esperado in nota, esperado
        assert "disabled" in nota  # confirmar bloqueado por pendências

        # chave já em rascunho: iniciar de novo reabre a mesma nota
        assert web.post("/entrada/iniciar", data={"documento_id": str(did)}, follow_redirects=False).headers["location"] == r.headers["location"]

        base = r.headers["location"]
        assert "Cadastrar produto" in web.get(f"{base}/item/1").text
        # o item vem como fragmento para a modal, sem a moldura da página
        frag = web.get(f"{base}/item/1?modal=1").text
        assert "Cadastrar produto" in frag and "<html" not in frag and "o-item-modal" in frag
        assert 'data-modal-url="' in nota and "Cadastrar todos os produtos" in nota
        # janelas pequenas de converter e de preço, e o cadastro do item editável (sem mexer nos valores da nota)
        assert "Unidades por" in web.get(f"{base}/item/1/converter?modal=1&volta=nota").text
        assert "Formação de preço" in web.get(f"{base}/item/1/preco?modal=1").text
        assert 'data-sub-url' in nota
        r3 = web.post(f"{base}/item/1/dados", data={"cfop_entrada": "1102", "gtin": "7891000100103", "ncm": "23091000", "cest": "", "_volta": "nota"}, follow_redirects=False)
        assert r3.status_code == 303 and r3.headers["location"] == base
        assert "1102" in web.get(f"{base}/item/1?modal=1").text
        # fornecedor cadastrado sozinho ao abrir a entrada; sem CNPJ/IE/endereço na tela
        assert "Sem cadastro" not in nota and "/clientes/" in nota and "Cadastrar este fornecedor" not in nota
        # um clique cadastra todos os produtos; não cria duplicado se repetir
        r2 = web.post(f"{base}/produtos/cadastrar-todos", follow_redirects=False)
        assert r2.status_code in (302, 303)
        assert "Cadastrar todos os produtos" not in web.get(base).text
        web.post(f"{base}/produtos/cadastrar-todos", follow_redirects=False)
        assert web.get(f"{base}/item/99", follow_redirects=False).status_code in (404, 303, 302)
        assert "Entradas de NF-e" in web.get("/entrada").text
        assert web.get("/entrada/conferencias/lista").status_code == 200
        assert web.get("/entrada/parcelas/lista").status_code == 200
    finally:
        with _env(conn, companies) as env:
            env.conn.execute("DELETE FROM entrada_nota WHERE chave = %s", (CHAVE,))
            env.conn.execute("DELETE FROM dfe_documento WHERE nsu = %s", ("000000000009001",))
            # o fornecedor e os produtos cadastrados sozinhos pela entrada não podem vazar para os outros testes
            env.conn.execute("WITH r AS (DELETE FROM catalogo_produto_referencia_fornecedor WHERE referencia IN ('RC25', 'SAL1') "
                             "RETURNING produto_id) DELETE FROM core_produto WHERE id IN (SELECT produto_id FROM r) "
                             "OR sku IN ('RC25', 'SAL1')")
            env.conn.execute("DELETE FROM core_parceiro WHERE cpf_cnpj IN ('12345678000195', '12.345.678/0001-95')")
            env.conn.execute("DELETE FROM fiscal_cest WHERE codigo = '1700100'")
            env.conn.execute("DELETE FROM fiscal_ncm WHERE codigo IN ('23099090', '25010020')")
