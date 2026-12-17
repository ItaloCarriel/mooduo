"""Testes da tela do caixa de varejo pelo navegador (rotas web): item, quantidade, remoção, pagamento,
suspensão, descarte, sangria e fechamento.

Diferente de test_pdv_fluxo (que testa o serviço direto), aqui as ações passam pelas rotas e pelos
redirecionamentos que a tela usa. Os dados são gravados de verdade (rollback=False) porque o cliente web
abre a própria conexão; por isso cada teste cria produto e caixa com nomes únicos.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_settings.models import set_values
from mooduo.orm import Filter

from tests.test_pdv_fluxo import _forma, _produto


@pytest.fixture()
def web_admin():
    from mooduo import seed
    from mooduo.web.app import app

    senha = getattr(seed, "ADMIN_PASSWORD", None) or "mooduo"
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/login", data={"login": "admin", "senha": senha})
        if "/login" in str(r.url):
            r = c.post("/login", data={"login": "admin", "senha": "mooduo"})
        assert r.status_code == 200 and "/login" not in str(r.url), r.url
        yield c


@pytest.fixture()
def cenario(web_admin, make_env, companies):
    """Caixa aberto na empresa A (a do admin), produto e forma dinheiro, gravados na base de teste."""
    codigo = f"T{uuid.uuid4().hex[:6].upper()}"
    r = web_admin.post("/pdv/caixa", data={"codigo": codigo, "nome": "Caixa teste", "fundo": "100"},
                       follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        caixa = list(env["fin.caixa"].search(Filter.eq("codigo", codigo), limit=1))[0]
        ponto = env["estoque.ponto"].create({"nome": f"Loja {codigo}", "padrao": False, "ativo": True})
        caixa.write({"ponto_estoque_id": ponto.id})
        produto = _produto(env, nome=f"Arroz teste {codigo}", preco="10.00")
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        # Estes testes tratam de venda, troco e nota, não de CPF: a pergunta "CPF/CNPJ na nota?" (pdv.pedir_cpf, padrão
        # ligado) é testada em test_pdv_tela_cpf_na_nota.py.
        set_values(env, {"pdv.pedir_cpf": False})
        info = {"caixa_id": str(caixa.id), "produto_id": str(produto.id), "produto": produto.nome,
                "dinheiro_id": str(dinheiro.id)}
    return info


def _venda_do_caixa(make_env, caixa_id):
    with make_env("A", rollback=False) as env:
        return list(env["pos.venda"].search(Filter.and_(Filter.eq("caixa_id", uuid.UUID(caixa_id)),
                                                        Filter.eq("estado", "rascunho")), limit=1))[0]


def _item(make_env, produto_nome):
    with make_env("A", rollback=False) as env:
        return list(env["pos.venda_item"].search(Filter.eq("descricao", produto_nome), order="id desc", limit=1))


def test_tela_do_caixa_tem_cabecalho_identidade_e_atalhos(web_admin, cenario):
    r = web_admin.get(f"/pdv/caixa/{cenario['caixa_id']}")
    assert r.status_code == 200
    for trecho in ('class="pc-topo"', 'pc-tela-cheia', 'id="pdv-btn-tela-cheia"', 'id="pdv-btn-fechar"',
                   'href="/pdv/?lista=1"', "F12 Fechar caixa", "F4 Finalizar", 'id="pdv-btn-consulta"'):
        assert trecho in r.text, trecho


def test_item_por_codigo_quantidade_e_remocao(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    r = web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"},
                       follow_redirects=False)
    assert r.status_code == 303
    itens = _item(make_env, cenario["produto"])
    assert len(itens) == 1 and itens[0].quantidade == Decimal("2")
    item_id = str(itens[0].id)

    r = web_admin.post(f"/pdv/item/{item_id}/quantidade", data={"caixa_id": caixa, "quantidade": "3"},
                       follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        assert env["pos.venda_item"].browse([uuid.UUID(item_id)]).quantidade == Decimal("3")

    r = web_admin.post(f"/pdv/item/{item_id}/tirar", data={"caixa_id": caixa}, follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        assert not env["pos.venda_item"].search(Filter.eq("id", uuid.UUID(item_id)), limit=1)


def test_venda_em_dinheiro_com_troco_vai_para_o_cupom(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"})
    r = web_admin.post(f"/pdv/caixa/{caixa}/finalizar",
                       data={"forma_1": cenario["dinheiro_id"], "valor_1": "20,00", "recebido_1": "50,00"},
                       follow_redirects=False)
    assert r.status_code == 303 and "/cupom" in r.headers["location"], r.headers.get("location")
    cupom = web_admin.get(r.headers["location"])
    assert cupom.status_code == 200
    assert "30,00" in cupom.text  # troco
    with make_env("A", rollback=False) as env:
        venda = env["pos.venda"].browse([uuid.UUID(r.headers["location"].split("/")[3])])
        assert venda.estado == "paga"


def test_pagamento_insuficiente_nao_fecha_a_venda(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"})
    venda = _venda_do_caixa(make_env, caixa)
    r = web_admin.post(f"/pdv/caixa/{caixa}/finalizar",
                       data={"forma_1": cenario["dinheiro_id"], "valor_1": "5,00", "recebido_1": "5,00"},
                       follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/pdv/caixa/{caixa}"
    with make_env("A", rollback=False) as env:
        assert env["pos.venda"].browse([venda.id]).estado == "rascunho"


def test_suspender_aparece_na_lista_e_retomar_volta_ao_caixa(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"})
    venda = _venda_do_caixa(make_env, caixa)
    web_admin.post(f"/pdv/caixa/{caixa}/suspender", follow_redirects=False)
    with make_env("A", rollback=False) as env:
        assert env["pos.venda"].browse([venda.id]).estado == "suspensa"
    tela = web_admin.get(f"/pdv/caixa/{caixa}")
    assert f"/pdv/venda/{venda.id}/retomar" in tela.text
    r = web_admin.post(f"/pdv/venda/{venda.id}/retomar", data={"caixa_id": caixa}, follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        assert env["pos.venda"].browse([venda.id]).estado == "rascunho"


def test_descartar_limpa_a_venda_em_andamento(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"})
    venda = _venda_do_caixa(make_env, caixa)
    r = web_admin.post(f"/pdv/caixa/{caixa}/descartar", follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        assert env["pos.venda"].browse([venda.id]).estado == "descartada"


def test_sangria_com_motivo_curto_e_recusada(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]

    def sangrias():
        with make_env("A", rollback=False) as env:
            sessao = list(env["fin.sessao_caixa"].search(Filter.and_(
                Filter.eq("caixa_id", uuid.UUID(caixa)), Filter.eq("estado", "aberta")), limit=1))[0]
            return env["fin.movimento_caixa"].search_count(Filter.and_(
                Filter.eq("tipo", "sangria"), Filter.eq("sessao_id", sessao.id)))

    antes = sangrias()
    web_admin.post(f"/pdv/caixa/{caixa}/sangria", data={"valor": "10", "motivo": "a"}, follow_redirects=False)
    assert sangrias() == antes
    r = web_admin.post(f"/pdv/caixa/{caixa}/sangria", data={"valor": "10", "motivo": "Troco do cofre"},
                       follow_redirects=False)
    assert r.status_code == 303
    assert sangrias() == antes + 1


def test_pagina_de_fechamento_abre(web_admin, cenario):
    r = web_admin.get(f"/pdv/caixa/{cenario['caixa_id']}/fechamento")
    assert r.status_code == 200


def test_desconto_no_item_muda_o_total_pela_tela(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"})
    item = _item(make_env, cenario["produto"])[0]
    r = web_admin.post(f"/pdv/item/{item.id}/desconto", data={"caixa_id": caixa, "tipo": "percentual", "valor": "10"},
                       follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        from mooduo.addons.mooduo_pos_retail import servico as S

        assert S.totais(env, item.venda_id)["total_liquido"] == Decimal("18.00")


def test_cliente_entra_na_venda_e_sai(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"})
    venda = _venda_do_caixa(make_env, caixa)
    with make_env("A", rollback=False) as env:
        pessoa = [env["core.parceiro"].create({"nome": f"Cliente teste {uuid.uuid4().hex[:6]}"})]
    r = web_admin.post(f"/pdv/caixa/{caixa}/cliente", data={"cliente_id": str(pessoa[0].id)}, follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        assert env["pos.venda"].browse([venda.id]).cliente_id == pessoa[0].id
    web_admin.post(f"/pdv/caixa/{caixa}/cliente", data={"cliente_id": ""}, follow_redirects=False)
    with make_env("A", rollback=False) as env:
        assert env["pos.venda"].browse([venda.id]).cliente_id is None


def test_venda_paga_no_cartao_nao_gera_troco(web_admin, cenario, make_env):
    with make_env("A", rollback=False) as env:
        cartao = _forma(env, "cartao_credito", "Cartão de crédito")
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"})
    r = web_admin.post(f"/pdv/caixa/{caixa}/finalizar",
                       data={"forma_1": str(cartao.id), "valor_1": "20,00", "recebido_1": "20,00"},
                       follow_redirects=False)
    assert r.status_code == 303 and "/cupom" in r.headers["location"], r.headers.get("location")
    cupom = web_admin.get(r.headers["location"])
    assert cupom.status_code == 200 and "Cartão de crédito" in cupom.text


def test_cancelar_venda_paga_pela_tela_estorna(web_admin, cenario, make_env, monkeypatch):
    from mooduo.addons.mooduo_pos_retail import servico as S

    monkeypatch.setattr(S, "_pode", lambda env, perm: perm == "pode_cancelar")
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"})
    r = web_admin.post(f"/pdv/caixa/{caixa}/finalizar",
                       data={"forma_1": cenario["dinheiro_id"], "valor_1": "10,00", "recebido_1": "10,00"},
                       follow_redirects=False)
    venda_id = r.headers["location"].split("/")[3]
    r = web_admin.post(f"/pdv/venda/{venda_id}/cancelar", data={"caixa_id": caixa, "justificativa": "Teste automático"},
                       follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        assert env["pos.venda"].browse([uuid.UUID(venda_id)]).estado == "cancelada"


def test_balanca_pode_ser_ligada_e_configurada_pela_tela(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    r = web_admin.post(f"/pdv/caixa/{caixa}/balanca",
                       data={"balanca": "1", "protocolo": "toledo", "porta": "COM3", "velocidade": "9600"},
                       follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        c = env["fin.caixa"].browse([uuid.UUID(caixa)])
        assert c.balanca_ativa is True and c.balanca_protocolo == "toledo"
        assert c.balanca_porta == "COM3" and int(c.balanca_velocidade) == 9600
    web_admin.post(f"/pdv/caixa/{caixa}/balanca", data={"protocolo": "manual"}, follow_redirects=False)
    with make_env("A", rollback=False) as env:
        assert env["fin.caixa"].browse([uuid.UUID(caixa)]).balanca_ativa is False


def test_balanca_ligada_sem_protocolo_e_recusada(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/balanca", data={"protocolo": "toledo", "porta": "COM4"}, follow_redirects=False)
    web_admin.post(f"/pdv/caixa/{caixa}/balanca", data={"balanca": "1", "protocolo": "manual"}, follow_redirects=False)
    with make_env("A", rollback=False) as env:
        c = env["fin.caixa"].browse([uuid.UUID(caixa)])
        assert c.balanca_ativa is False and c.balanca_protocolo == "toledo"


def test_venda_paga_leva_o_cupom_para_impressao_automatica(web_admin, cenario):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"})
    r = web_admin.post(f"/pdv/caixa/{caixa}/finalizar",
                       data={"forma_1": cenario["dinheiro_id"], "valor_1": "10,00", "recebido_1": "10,00"},
                       follow_redirects=False)
    assert r.status_code == 303 and "/cupom?imprimir=1" in r.headers["location"], r.headers["location"]   # + emitir=1: a NFC-e sai sozinha
    cupom = web_admin.get(r.headers["location"])
    assert cupom.status_code == 200 and "imprimir" in cupom.text and "window.print()" in cupom.text


def test_x_do_topo_volta_a_lista_sem_reabrir_nem_fechar_o_caixa(web_admin, cenario, make_env):
    """O X do cabeçalho precisa ir a /pdv/?lista=1: /pdv e /pdv/ sozinhos devolvem o operador à tela de venda
    quando este computador já opera um caixa aberto, e o botão parece não fazer nada."""
    caixa = cenario["caixa_id"]
    html = web_admin.get(f"/pdv/caixa/{caixa}").text
    assert 'id="pdv-btn-fechar"' in html
    assert 'href="/pdv/?lista=1"' in html
    assert 'data-spa="off"' in html
    assert "function sairDaTela()" in html
    assert "function fecharJanelaOuLista()" in html
    assert "window.opener" in html
    assert "Há uma venda em andamento" in html
    assert "Esc Fecha janela" in html

    web_admin.get("/pdv/?lista=1")
    web_admin.post("/pdv/terminal/vincular-este", data={"caixa_id": caixa})
    try:
        direto = web_admin.get("/pdv", follow_redirects=False)
        assert direto.status_code == 303 and direto.headers["location"] == f"/pdv/caixa/{caixa}"
        direto_barra = web_admin.get("/pdv/", follow_redirects=False)
        assert direto_barra.status_code == 303 and direto_barra.headers["location"] == f"/pdv/caixa/{caixa}"
        lista = web_admin.get("/pdv/?lista=1", follow_redirects=False)
        assert lista.status_code == 200
        assert f"/pdv/caixa/{caixa}" in lista.text
        assert "data-pdv-caixa" not in lista.text
        volta = web_admin.get(f"/pdv/caixa/{caixa}")
        assert volta.status_code == 200 and "data-pdv-caixa" in volta.text
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("UPDATE fin_caixa SET terminal_id = NULL WHERE id = %s", (uuid.UUID(caixa),))


def test_botoes_e_atalhos_de_fechar_do_pdv_existem_e_item_atualiza_itens(web_admin, cenario):
    caixa = cenario["caixa_id"]
    html = web_admin.get(f"/pdv/caixa/{caixa}").text
    for trecho in (
        'id="dlg-pagamento"',
        'id="dlg-sangria"',
        'id="dlg-suprimento"',
        'id="dlg-desconto-venda"',
        "data-fechar>Voltar",
        "data-fechar>Cancelar",
        "function sairDaTela()",
        "if (document.fullscreenElement) return",
        "k === 'F10'",
        "pdv-suspender",
        'data-itens="0"',
    ):
        assert trecho in html, trecho

    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"})
    com_item = web_admin.get(f"/pdv/caixa/{caixa}").text
    assert 'data-itens="1"' in com_item
    assert 'class="pc-remover"' in com_item
    assert "/tirar" in com_item

    fechamento = web_admin.get(f"/pdv/caixa/{caixa}/fechamento")
    assert fechamento.status_code == 200
    assert "Voltar ao caixa" in fechamento.text
    assert f'href="/pdv/caixa/{caixa}"' in fechamento.text

    terminais = web_admin.get("/pdv/terminais")
    assert terminais.status_code == 200
    assert 'href="/pdv/caixas"' in terminais.text

    controle = web_admin.get("/pdv/controle")
    assert controle.status_code == 200
