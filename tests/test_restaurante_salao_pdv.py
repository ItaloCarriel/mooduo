"""Salão em PDV (/restaurante/mapa): grade, painel lateral sem recarregar, modal "Fechar conta" e o fechamento com pagamento.

O painel e o modal só colam as telas: as regras continuam em conta.py e servico.py (taxa, pagamento, divisão, fechar).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_pos_restaurant import servico as R
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        yield c


@pytest.fixture()
def sem_nota(monkeypatch):
    """Nenhuma NFC-e de verdade: o emissor é trocado por um falso que só anota a chamada."""
    from mooduo.addons.mooduo_fiscal_br import faturamento as FB

    chamadas = []

    class _Res:
        situacao = "autorizada"

    monkeypatch.setattr(FB, "emitir_fatura", lambda env, mid, *, documento, permitir_producao: chamadas.append(documento) or _Res())
    return chamadas


def _empresa_admin():
    with db.init_pool().connection() as conn:
        return conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]


def _mesa_com_comanda(cid, preco="41", qtd=4, cliente="Ana Souza"):
    """Mesa ocupada com 1 prato (qtd unidades). Devolve (mesa_id, comanda_id, nomes)."""
    from mooduo.addons.mooduo_pos_restaurant import salao as SL

    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        prod = env["core.produto"].create({"sku": f"SPDV-{suf}", "nome": f"Picanha na chapa {suf}", "preco_base": preco})
        item = env["rest.item"].create({"nome": f"Picanha na chapa {suf}", "preco": preco, "produto_id": prod.id})
        mesa = env["rest.mesa"].create({"nome": f"MP{suf}", "lugares": 4})
        livre = env["rest.mesa"].create({"nome": f"ML{suf}", "lugares": 2})
        cmd = SL.abrir_mesa(env, mesa.id)
        env["rest.comanda"].browse([cmd.id]).write({"cliente_nome": cliente, "taxa_servico_pct": 0})
        R.adicionar_item(env, cmd.id, item.id, quantidade=qtd)
        return mesa.id, cmd.id, livre.id, f"Picanha na chapa {suf}", f"MP{suf}"


def test_tela_tem_grade_painel_rodape_e_modal(web):
    cid = _empresa_admin()
    mid, rid, livre, _prato, nome = _mesa_com_comanda(cid)
    h = web.get("/restaurante/mapa").text
    for trecho in ('id="salao-pdv"', 'id="salao-painel"', 'id="salao-modal"', "Exibir comandas", "Exibir mesas",
                   'id="salao-dividir"', "Tela cheia", "Balcão e delivery", "Nova comanda", "restaurante_mapa.js?v=",
                   f'data-mesa="{mid}"', f'data-comanda="{rid}"', f"/restaurante/mapa/mesa/{livre}/abrir", "Em andamento", "Livre"):
        assert trecho in h, trecho
    assert nome in h and "R$ 164,00" in h and "1 item" in h                          # 1 linha (4 unidades)
    css = web.get("/static/restaurante.css").text
    assert ".salao-painel" in css and "max-width: 1100px" in css and "max-width: 480px" in css     # gaveta no tablet e no celular


def test_painel_da_mesa_ocupada_e_da_livre(web):
    cid = _empresa_admin()
    mid, rid, livre, prato, nome = _mesa_com_comanda(cid)
    p = web.get(f"/restaurante/mapa/painel?mesa={mid}")
    assert p.status_code == 200 and "<html" not in p.text.lower()                       # pedaço de tela, sem o layout
    for trecho in (prato, "4x", "Ana Souza", "4 lugares", "aberta ", "R$ 164,00", "Gerenciar comanda", f'href="/restaurante/{rid}"',
                   f'data-salao-fechar="{rid}"', 'data-aba="pedidos"', 'data-aba="fechados"', "Enviar à cozinha"):
        assert trecho in p.text, trecho
    assert web.get(f"/restaurante/mapa/painel?comanda={rid}").text.count(prato) == 1
    vazia = web.get(f"/restaurante/mapa/painel?mesa={livre}").text
    assert "Abrir comanda" in vazia and f'action="/restaurante/mapa/mesa/{livre}/abrir"' in vazia and "Livre" in vazia
    assert "Escolha uma mesa" in web.get("/restaurante/mapa/painel").text
    erro = web.get("/restaurante/mapa/painel?mesa=00000000-0000-0000-0000-000000000000").text
    assert "não encontrada" in erro


def test_modal_fechar_tem_formas_taxa_conferencia_e_so_finaliza_quitado(web):
    cid = _empresa_admin()
    _mid, rid, _l, _p, _n = _mesa_com_comanda(cid)
    m = web.get(f"/restaurante/mapa/comanda/{rid}/fechar").text
    for trecho in ('value="dinheiro"', 'value="cartao_credito"', 'value="cartao_debito"', "Recebido", "Troco", "Taxa de serviço",
                   f"/restaurante/{rid}/conferencia?auto=1", "Emitir conferência", "Finalizar e fechar", "Dividir a conta",
                   "Falta pagar", "164,00", "ainda não foi entregue"):
        assert trecho in m, trecho
    assert 'disabled' in m.split("Finalizar e fechar")[0].rsplit("<button", 1)[1]       # conta em aberto: não finaliza
    d = web.get(f"/restaurante/mapa/comanda/{rid}/fechar?dividir=3").text
    assert "Pessoa 3" in d and "R$ 54,67" in d and "R$ 54,66" in d                       # a regra de divisão de sempre
    t = web.post(f"/restaurante/mapa/comanda/{rid}/taxa", data={"taxa": "10"}).text
    assert "Taxa de serviço atualizada" in t and "R$ 180,40" in t
    assert web.get(f"/restaurante/{rid}/conferencia").status_code == 200                  # a pré-conta que já existe


def test_fechamento_com_pagamento_misto_troco_e_finalizacao(web, sem_nota):
    cid = _empresa_admin()
    mid, rid, _l, prato, _n = _mesa_com_comanda(cid)
    # cozinha: enviar pelo painel, preparar na tela da cozinha e marcar entregue pelo painel
    assert "Itens enviados à cozinha" in web.post(f"/restaurante/mapa/comanda/{rid}/enviar").text
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        lid = env["rest.comanda_item"].search(Filter.eq("comanda_id", rid), limit=1).id
    assert web.post(f"/restaurante/kds/item/{lid}/pronto").json()["ok"]
    p = web.post(f"/restaurante/mapa/item/{lid}/entregar").text
    assert "Item entregue" in p and "Entregue" in p
    # pagamento acima do que falta é recusado (regra da conta) e recebido menor que o valor também
    assert "passa do que falta" in web.post(f"/restaurante/mapa/comanda/{rid}/pagar", data={"forma": "cartao_credito", "valor": "200,00"}).text
    assert "menor que o valor" in web.post(f"/restaurante/mapa/comanda/{rid}/pagar",
                                            data={"forma": "dinheiro", "valor": "64,00", "recebido": "50"}).text
    r1 = web.post(f"/restaurante/mapa/comanda/{rid}/pagar", data={"forma": "cartao_debito", "valor": "100,00", "chave": "spdv-1"}).text
    assert "Pagamento registrado" in r1 and "R$ 64,00" in r1
    web.post(f"/restaurante/mapa/comanda/{rid}/pagar", data={"forma": "cartao_debito", "valor": "100,00", "chave": "spdv-1"})  # repetido
    r2 = web.post(f"/restaurante/mapa/comanda/{rid}/pagar",
                  data={"forma": "dinheiro", "valor": "64,00", "recebido": "100,00", "pessoa": "Ana", "chave": "spdv-2"}).text
    assert "Troco: R$ 36,00" in r2
    assert 'disabled' not in r2.split("Finalizar e fechar")[0].rsplit("<button", 1)[1]
    fim = web.post(f"/restaurante/mapa/comanda/{rid}/finalizar").text
    assert "Conta fechada" in fim and "Abrir comanda" in fim
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        c = env["rest.comanda"].browse([rid])
        pags = env["rest.pagamento"].search(Filter.eq("comanda_id", rid), limit=10)
        assert c.estado == "fechada" and c.movimento_id                                   # fatura do fluxo de sempre (ao_fechar)
        assert sorted(D(str(p.valor)) for p in pags) == [D("64.00"), D("100.00")]       # a chave repetida não pagou duas vezes
    assert sem_nota == ["nfce"]                                                           # NFC-e pelo fluxo atual (emissor falso)
    livre = web.get(f"/restaurante/mapa/painel?mesa={mid}").text
    assert "Abrir comanda" in livre and "Fechadas hoje nesta mesa" in livre and "R$ 164,00" in livre
    assert "não está aberta" in web.post(f"/restaurante/mapa/comanda/{rid}/pagar", data={"forma": "dinheiro", "valor": "1"}).text


def test_valor_digitado_aceita_virgula_e_ponto():
    from mooduo.web.restaurante_web import _num

    assert _num("1.234,56") == D("1234.56") and _num("164,00") == D("164.00") and _num("164.00") == D("164.00")
    assert _num("R$ 12") == D("12") and _num("") == D("0")
    with pytest.raises(ValueError):
        _num("abc")
