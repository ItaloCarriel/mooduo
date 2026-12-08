"""SM-44: relatórios das listas abrem numa página de impressão (Imprimir + Baixar PDF), com o registro por modelo."""

from __future__ import annotations

import uuid
from decimal import Decimal as D

from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)


def _rl():
    import mooduo.web.app  # noqa: F401  (carrega o app antes dos módulos web)
    from mooduo.web import relatorios_listas as RL

    return RL


def _produtos(cid, *skus):
    with env_commit(cid) as env:
        return [str(env["core.produto"].create({"sku": s, "nome": f"Produto {s}", "preco_base": D("10")}).id)
                for s in skus]


def test_registrar_acrescenta_e_troca_pela_chave():
    RL = _rl()
    antes = list(RL.RELATORIOS.get("x_teste_sm44", []))
    try:
        RL.registrar("x_teste_sm44", "a", "Primeiro", lambda env, ids: ("<table></table>", 0))
        RL.registrar("x_teste_sm44", "a", "Trocado", lambda env, ids: ("<table></table>", 0))
        RL.registrar("x_teste_sm44", "b", "Segundo", lambda env, ids: ("<table></table>", 0))
        assert [(c, r) for c, r, _f in RL.RELATORIOS["x_teste_sm44"]] == [("a", "Trocado"), ("b", "Segundo")]
        assert RL.opcoes_lista("x_teste_sm44")[0] == ("/relatorios/lista/x_teste_sm44/a", "Trocado")
    finally:
        RL.RELATORIOS.pop("x_teste_sm44", None)
        if antes:
            RL.RELATORIOS["x_teste_sm44"] = antes


def test_selecao_explicita_vazia_nao_vira_o_cadastro_inteiro(make_env):
    RL = _rl()
    with make_env("A") as env:
        env["core.produto"].create({"sku": "SEL-1", "nome": "Produto SEL-1"})
        assert RL._registros(env, "core.produto", RL.Selecao((), "filtro")) == []
        assert len(RL._registros(env, "core.produto", RL.Selecao((), "cadastro"))) >= 1
        assert RL._marcado(RL.Selecao((), "filtro")) == "conforme o filtro da lista"


def test_imprimir_selecionados_abre_a_pagina_com_baixar_pdf(web_qa):
    p1, _p2 = _produtos(web_qa.empresa.id, "IMP-A", "IMP-B")
    r = web_qa.post("/relatorios/lista/core.produto/precos", data={"ids": [p1], "back": "/produtos?q=IMP"})
    assert r.status_code == 200, r.text[:300]
    t = r.text
    assert "Baixar PDF" in t and "window.print()" in t and "Tabela de preços" in t
    assert "Produto IMP-A" in t and "Produto IMP-B" not in t and "selecionados na lista" in t
    assert f'name="ids" value="{p1}"' in t and 'action="/relatorios/lista/core.produto/precos.pdf"' in t
    assert 'href="/produtos?q=IMP"' in t                                   # voltar para a lista de onde veio


def test_baixar_pdf_dos_selecionados_vem_como_anexo(web_qa):
    (p1,) = _produtos(web_qa.empresa.id, "PDF-A")
    r = web_qa.post("/relatorios/lista/core.produto/precos.pdf", data={"ids": [p1]})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert "attachment" in r.headers["content-disposition"] and r.content[:4] == b"%PDF"


def test_id_de_outra_empresa_ou_inexistente_nao_imprime(web_qa):
    r = web_qa.post("/relatorios/lista/core.produto/precos", data={"ids": [str(uuid.uuid4())]},
                    follow_redirects=False)
    assert r.status_code == 303


def test_relatorio_ou_modelo_desconhecido_responde_404(web_qa):
    assert web_qa.post("/relatorios/lista/core.produto/nao_existe", data={}).status_code == 404
    assert web_qa.get("/relatorios/lista/modelo.inexistente/precos").status_code == 404


def test_estoque_tambem_abre_a_pagina_de_impressao(web_qa):
    r = web_qa.get("/relatorios/estoque/inventario")
    assert r.status_code == 200 and "Baixar PDF" in r.text and "Inventário" in r.text
    pdf = web_qa.get("/relatorios/estoque/inventario.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_volta_so_aceita_caminho_interno():
    RL = _rl()
    assert RL._volta("/vendas?f=x", "/b") == "/vendas?f=x"
    assert RL._volta("//evil.example", "/b") == "/b" and RL._volta("https://x", "/b") == "/b"


# ------------------------------------------------------------------ PR 2: sem seleção, o filtro atual da lista
def test_sem_selecao_imprime_o_que_o_filtro_da_lista_mostra(web_qa):
    _produtos(web_qa.empresa.id, "FILTROSM44-A", "OUTROSM44-B")
    r = web_qa.post("/relatorios/lista/core.produto/precos?q=FILTROSM44", data={"back": "/produtos?q=FILTROSM44"})
    assert r.status_code == 200, r.text[:300]
    assert "Produto FILTROSM44-A" in r.text and "Produto OUTROSM44-B" not in r.text
    assert "conforme o filtro da lista" in r.text
    assert 'action="/relatorios/lista/core.produto/precos.pdf?q=FILTROSM44"' in r.text
    pdf = web_qa.post("/relatorios/lista/core.produto/precos.pdf?q=FILTROSM44", data={})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_filtro_sem_resultado_nao_imprime_o_cadastro_inteiro(web_qa):
    _produtos(web_qa.empresa.id, "NADA-SM44")
    r = web_qa.get("/relatorios/lista/core.produto/precos?q=zzzz-nao-existe-sm44")
    assert r.status_code == 200 and "Nenhum registro." in r.text and "Produto NADA-SM44" not in r.text


def test_lista_tem_imprimir_fora_da_barra_com_a_query_da_tela(web_qa):
    _produtos(web_qa.empresa.id, "LISTA-SM44")
    t = web_qa.get("/produtos?q=LISTA-SM44").text
    assert "data-imprimir-filtro" in t
    assert 'formaction="/relatorios/lista/core.produto/precos?q=LISTA-SM44"' in t
    assert 'form="bulk-form"' in t                    # com linhas marcadas, o mesmo menu imprime as marcadas


# ------------------------------------------------------------------ PR 3: Imprimir no formulário
def test_formulario_tem_imprimir_que_abre_a_ficha_do_registro(web_qa):
    (pid,) = _produtos(web_qa.empresa.id, "FICHA-SM44")
    form = web_qa.get(f"/produtos/{pid}").text
    assert f'href="/relatorios/registro/core.produto/{pid}"' in form
    r = web_qa.get(f"/relatorios/registro/core.produto/{pid}")
    assert r.status_code == 200, r.text[:300]
    t = r.text
    assert "Produto FICHA-SM44" in t and "FICHA-SM44" in t and "Baixar PDF" in t and "este registro" in t
    assert f'action="/relatorios/registro/core.produto/{pid}/ficha.pdf"' in t
    assert f'href="/relatorios/registro/core.produto/{pid}/precos"' in t        # outros relatórios do modelo
    assert f'href="/produtos/{pid}"' in t                                    # volta para o formulário


def test_relatorio_do_modelo_a_partir_do_registro_e_pdf(web_qa):
    pid, _outro = _produtos(web_qa.empresa.id, "REG-SM44-A", "REG-SM44-B")
    r = web_qa.get(f"/relatorios/registro/core.produto/{pid}/precos")
    assert r.status_code == 200 and "Produto REG-SM44-A" in r.text and "Produto REG-SM44-B" not in r.text
    pdf = web_qa.post(f"/relatorios/registro/core.produto/{pid}/ficha.pdf", data={})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_registro_inexistente_volta_para_a_lista(web_qa):
    r = web_qa.get(f"/relatorios/registro/core.produto/{uuid.uuid4()}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/produtos"
    assert web_qa.get("/relatorios/registro/core.produto/nao-e-uuid").status_code == 404


def test_quem_ja_tem_imprimir_proprio_fica_com_ele():
    RL = _rl()
    rec = type("R", (), {"id": uuid.uuid4()})()
    proprio = [{"url": "/vendas/x/pdf", "label": "Imprimir", "method": "get"}]
    assert RL.botao_imprimir_registro("venda.pedido", rec, proprio) == proprio
    novo = RL.botao_imprimir_registro("core.parceiro", rec, [])
    assert novo == [{"url": f"/relatorios/registro/core.parceiro/{rec.id}", "label": "Imprimir", "method": "get"}]
