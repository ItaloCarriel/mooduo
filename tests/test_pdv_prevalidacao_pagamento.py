"""PDV: não pedir pagamento quando a fatura não pode aceitar item sem valor líquido."""
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest

from mooduo.addons.mooduo_pos_retail import servico as S
from tests.test_pdv_tela_web import cenario, web_admin  # noqa: F401  (fixtures)


def item(codigo, subtotal, desconto="0", quantidade="1"):
    return NS(codigo=codigo, descricao=f"Produto {codigo}", produto_id=codigo,
              quantidade=D(quantidade), subtotal=D(subtotal), desconto=D(desconto))


def env_itens(itens):
    return {"pos.venda_item": NS(search=lambda *args, **kwargs: itens)}


@pytest.mark.parametrize("itens,desconto,esperado", [
    ([item("165", "0"), item("2", "29.18")], "0", "165"),
    ([item("A", "0", "10"), item("B", "20")], "10", "A"),
    ([item("A", "1"), item("B", "2")], "3", "A"),
    ([item("A", "8"), item("B", "21.18")], "0", ""),
    ([item("A", "8"), item("B", "21.18")], "5", ""),
    ([item("A", "8", "2"), item("B", "21.18")], "2", ""),
])
def test_motivo_antecipado_do_pagamento(itens, desconto, esperado):
    venda = NS(id="v", desconto=D("0"))
    motivo = S.motivo_bloqueio_pagamento(env_itens(itens), venda, {"desconto": D(desconto)})
    if esperado:
        assert esperado in motivo and "antes de cobrar" in motivo
    else:
        assert not motivo


def test_finalizar_nao_chega_a_pagamentos_ou_estoque_quando_item_zero(monkeypatch):
    venda = NS(id="v", estado="rascunho", desconto=D("0"))
    env = env_itens([item("165", "0"), item("2", "29.18")])
    env["pos.venda"] = NS(browse=lambda *a: venda)
    monkeypatch.setattr(S, "_travar", lambda *a: None)
    monkeypatch.setattr(S, "totais", lambda *a: {"itens": 2, "total_liquido": D("29.18"), "desconto": D("0")})
    def nao_pode(*a):
        pytest.fail("Tentou processar pagamento antes da validação.")
    monkeypatch.setattr(S, "_pagamento_valido", nao_pode)
    with pytest.raises(ValueError, match="Item 165"):
        S.finalizar(env, venda.id, [{"forma_id": "pix", "valor": "29.18"}])


def test_incluir_produto_sem_preco_nao_cria_item(monkeypatch):
    produto = NS(id="p", sku="165", nome="Produto teste", uom="un", preco_base=D("0"))
    venda = NS(id="v")
    env = {"core.produto": NS(browse=lambda *a: produto)}
    monkeypatch.setattr(S, "_venda_editavel", lambda *a: venda)
    with pytest.raises(ValueError, match="165"):
        S.incluir_item(env, venda.id, produto.id, 1, ignorar_bloqueio=True)


def test_pix_com_item_zerado_e_nova_tentativa_sem_duplicacao(make_env):
    """Banco isolado: reproduce o rascunho legado, depois o operador corrige e paga apenas uma vez."""
    from tests.test_pdv_fluxo import _forma, _loja, _produto
    from mooduo.orm import Filter

    with make_env("A") as env:
        caixa, sessao, _ = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        pix = _forma(env, "pix", "Pix")
        sem_preco = _produto(env, "Sem preço", preco="0")
        valido = _produto(env, "Produto pago", preco="29.18")
        # Simula rascunho já aberto antes da correção, sem passar pelo novo guard.
        legado = env["pos.venda_item"].create({"venda_id": venda.id, "produto_id": sem_preco.id,
                                               "descricao": sem_preco.nome, "codigo": sem_preco.sku,
                                               "quantidade": D("1"), "preco_unitario": D("0")})
        S.incluir_item(env, venda.id, valido.id, 1)
        dados = [{"forma_id": pix.id, "valor": "29.18", "valor_recebido": "29.18"}]
        with pytest.raises(ValueError, match="sem valor líquido positivo"):
            S.finalizar(env, venda.id, dados)
        assert env["pos.pagamento"].search_count(Filter.eq("venda_id", venda.id)) == 0
        assert env["fin.movimento_caixa"].search_count(Filter.and_(Filter.eq("sessao_id", sessao.id), Filter.eq("tipo", "venda"))) == 0
        assert env["pos.venda"].browse([venda.id]).estado == "rascunho"
        S.tirar_item(env, legado.id)
        S.finalizar(env, venda.id, dados)
        assert env["pos.venda"].browse([venda.id]).estado == "paga"
        assert env["pos.pagamento"].search_count(Filter.eq("venda_id", venda.id)) == 1
        with pytest.raises(ValueError, match="não está em andamento"):
            S.finalizar(env, venda.id, dados)


def test_web_recusa_preco_zero_antes_de_abrir_pagamento(web_admin, cenario, make_env):  # noqa: F811
    from tests.test_pdv_fluxo import _produto, _forma
    from tests.test_pdv_tela_web import _venda_do_caixa

    caixa = cenario["caixa_id"]
    cab = {"X-PDV-Ajax": "1"}
    web_admin.get(f"/pdv/caixa/{caixa}")
    venda = _venda_do_caixa(make_env, caixa)
    with make_env("A", rollback=False) as env:
        zero = _produto(env, "Produto sem preço", preco="0")
        pid = str(zero.id)
        # Esta fixture é persistente, pois a rota usa outra conexão. Use o
        # nome canônico do cadastro, não um segundo Pix com capitalização diferente.
        forma_pix = _forma(env, "pix", "PIX")
        assert forma_pix.nome == "PIX"
        pix = str(forma_pix.id)
    r = web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": pid, "quantidade": "1"}, headers=cab).json()
    assert not r["ok"] and "sem valor de venda positivo" in r["aviso"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"}, headers=cab)
    with make_env("A", rollback=False) as env:
        from uuid import UUID
        zero = env["core.produto"].browse([UUID(pid)])
        legado = env["pos.venda_item"].create({"venda_id": venda.id, "produto_id": zero.id,
            "descricao": zero.nome, "codigo": zero.sku, "quantidade": D("1"), "preco_unitario": D("0")})
        item_id = str(legado.id)
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel").text
    assert 'data-bloqueio-pagamento="Item ' in painel
    dados = {"forma_1": pix, "valor_1": "10.00", "recebido_1": "10.00"}
    r = web_admin.post(f"/pdv/caixa/{caixa}/finalizar", data=dados, headers=cab).json()
    assert not r["ok"] and "antes de cobrar" in r["aviso"]
    web_admin.post(f"/pdv/item/{item_id}/tirar", data={"caixa_id": caixa}, headers=cab)
    r = web_admin.post(f"/pdv/caixa/{caixa}/finalizar", data=dados, headers=cab).json()
    assert r["ok"] and "/cupom" in r["url"]
