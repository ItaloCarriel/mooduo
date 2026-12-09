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
                   "Tela cheia", "Balcão e delivery", "Nova comanda", "restaurante_mapa.js?v=",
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
    for trecho in (prato, "4×", "Ana Souza", "4 lugares", "aberta ", "R$ 164,00", "Gerenciar comanda", f'href="/restaurante/{rid}"', f'data-salao-dividir="{rid}"', "Fechar conta",
                   f'data-salao-fechar="{rid}"', 'data-aba="pedidos"', 'data-aba="fechados"', "Enviar à cozinha"):
        assert trecho in p.text, trecho
    assert web.get(f"/restaurante/mapa/painel?comanda={rid}").text.count(prato) == 1
    vazia = web.get(f"/restaurante/mapa/painel?mesa={livre}").text
    assert "Abrir comanda" in vazia and f'action="/restaurante/mapa/mesa/{livre}/abrir"' in vazia and "Livre" in vazia
    assert "Escolha uma mesa" in web.get("/restaurante/mapa/painel").text
    erro = web.get("/restaurante/mapa/painel?mesa=00000000-0000-0000-0000-000000000000").text
    assert "não encontrada" in erro


@pytest.fixture()
def formas_modal(web):
    """O modal usa o catálogo ativo quando há formas cadastradas; não dependa de outros testes."""
    cid = _empresa_admin()
    formas = (("dinheiro", "Dinheiro"), ("cartao_credito", "Crédito"), ("cartao_debito", "Débito"))
    sufixo = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        ids = [env["pgto.forma"].create({"nome": f"{nome} salão {sufixo}", "tipo": tipo, "ativo": True}).id
               for tipo, nome in formas]
    try:
        yield
    finally:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            env["pgto.forma"].browse(ids).write({"ativo": False})


def test_modal_fechar_tem_formas_taxa_conferencia_e_so_finaliza_quitado(web, formas_modal):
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


# ---------------------------------------------------------------- redesenho (SM-50): filtros, chamado, entregar prontos, formas
def _chamar(cid, mesa_id, motivo="conta", horas=0):
    from mooduo import clock

    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        env["rest.mesa"].browse([mesa_id]).write({"chamado_em": clock.now() - dt.timedelta(hours=horas), "chamado_motivo": motivo})


def test_mapa_tem_filtros_com_contagem_e_chamado_com_atendido(web):
    cid = _empresa_admin()
    mid, rid, livre, _p, nome = _mesa_com_comanda(cid)
    _chamar(cid, mid, "conta")                                   # pediu a conta agora: vermelho, piscando
    _chamar(cid, livre, "conta", horas=13)                       # chamado velho numa mesa livre: discreto
    h = web.get("/restaurante/mapa").text
    for trecho in ('data-filtro="todas"', 'data-filtro="livre"', 'data-filtro="ocupada"', 'data-filtro="conta"', 'data-filtro="chamado"',
                   "Em aberto", 'class="sm-card', "sm-atendido", "Pediu a conta", "is-antigo", "13 h", 'data-atender'):
        assert trecho in h, trecho
    cartao = h.split(f'data-mesa="{mid}"')[0].rsplit('<div class="sm-card', 1)[1]
    assert "sm-conta" in cartao and "sm-chamando" in cartao and 'data-estado="conta"' in cartao
    velho = h.split(f'data-mesa="{livre}"')[0].rsplit('<div class="sm-card', 1)[1]
    assert "sm-livre" in velho and "sm-chamando" not in velho                                  # livre não fica vermelha
    assert f'/restaurante/mapa/mesa/{mid}/mover' in h and "Mover, juntar ou trocar" in h      # mover é botão de 44 px com nome
    web.post(f"/restaurante/mapa/mesa/{livre}/atendido")
    web.post(f"/restaurante/mapa/mesa/{mid}/atendido")                                      # não deixa chamado para os outros testes
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        assert env["rest.mesa"].browse([livre]).chamado_em is None
    css = web.get("/static/restaurante.css").text
    assert ".sm-atendido" in css and "justify-content: center" in css.split(".salao-pdv .sm-atendido {")[1].split("}")[0]


def test_painel_entrega_todos_os_prontos_e_botao_claro(web):
    cid = _empresa_admin()
    mid, rid, _l, prato, _n = _mesa_com_comanda(cid)
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        item = env["rest.item"].search(Filter.eq("nome", prato), limit=1)
        R.adicionar_item(env, rid, item.id, quantidade=1, observacao="sem sal")
    web.post(f"/restaurante/mapa/comanda/{rid}/enviar")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        lids = [i.id for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", rid), limit=10)]
    for lid in lids:
        assert web.post(f"/restaurante/kds/item/{lid}/pronto").json()["ok"]
    p = web.get(f"/restaurante/mapa/painel?comanda={rid}").text
    assert "Marcar como entregue" in p and "Entregar os 2 prontos" in p and "2 prontos para servir" in p
    assert "Nenhum item pronto" in web.post(f"/restaurante/mapa/comanda/{_mesa_com_comanda(cid)[1]}/entregar-prontos").text
    r = web.post(f"/restaurante/mapa/comanda/{rid}/entregar-prontos").text
    assert "Itens prontos entregues" in r and "2 entregues" in r and "Marcar como entregue" not in r
    assert f'o-btn-primary o-btn-lg" data-salao-fechar="{rid}"' in r                         # sem pendência: fechar vira a ação principal


def test_modal_usa_formas_cadastradas_e_explica_por_que_nao_finaliza(web, sem_nota):
    cid = _empresa_admin()
    mid, rid, _l, _p, _n = _mesa_com_comanda(cid)
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        stone = env["pgto.forma"].create({"nome": f"Crédito Stone {suf}", "tipo": "cartao_credito", "ativo": True})
        boleto = env["pgto.forma"].create({"nome": f"Boleto {suf}", "tipo": "boleto", "ativo": True})
    try:
        m = web.get(f"/restaurante/mapa/comanda/{rid}/fechar").text
        assert f"Crédito Stone {suf}" in m and f"Boleto {suf}" not in m                         # só o que a conta sabe receber
        assert 'value="cartao_credito"' in m and "Valor exato" in m and "Falta receber R$ 164,00 · 1 item a entregar" in m
        assert "Conferir" in m and 'aria-current="step"' in m
        d = web.get(f"/restaurante/mapa/comanda/{rid}/fechar?dividir=2").text
        assert f"Crédito Stone {suf}</option>" in d
    finally:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            env["pgto.forma"].browse([stone.id]).write({"ativo": False})
            env["pgto.forma"].browse([boleto.id]).write({"ativo": False})


def test_finalizar_atende_o_pediu_a_conta_e_caixa_abre_o_modal(web, sem_nota):
    cid = _empresa_admin()
    mid, rid, _l, _p, _n = _mesa_com_comanda(cid, preco="10", qtd=1)
    web.post(f"/restaurante/mapa/comanda/{rid}/enviar")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        lid = env["rest.comanda_item"].search(Filter.eq("comanda_id", rid), limit=1).id
    web.post(f"/restaurante/kds/item/{lid}/pronto")
    web.post(f"/restaurante/mapa/item/{lid}/entregar")
    _chamar(cid, mid, "conta")
    assert f"/restaurante/mapa?fechar={rid}" in web.get("/restaurante/caixa").text           # caixa recebe no mesmo modal
    web.post(f"/restaurante/mapa/comanda/{rid}/pagar", data={"forma": "dinheiro", "valor": "10,00", "recebido": "20", "chave": f"fin-{rid}"})
    assert "Conta fechada" in web.post(f"/restaurante/mapa/comanda/{rid}/finalizar").text
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        assert env["rest.mesa"].browse([mid]).chamado_em is None                             # não sobra "Pediu a conta" na mesa livre


def test_tela_no_estilo_takeat_faixa_busca_icones_e_rodape_de_botoes(web):
    cid = _empresa_admin()
    mid, rid, livre, _p, nome = _mesa_com_comanda(cid)
    h = web.get("/restaurante/mapa").text
    for trecho in ('class="salao-rail"', 'href="/restaurante/kds"', 'href="/restaurante/caixa"', 'href="/restaurante/delivery"', 'aria-current="page"',
                   'id="salao-busca"', "Buscar mesa ou comanda", 'id="salao-sino"', "Configurar o salão", "Gerar mesas", "QR das mesas",
                   'id="salao-ver-comandas"', 'id="salao-ver-mesas"', 'id="salao-sem-divisao"', 'id="salao-tela-cheia"', "Tirar divisão",
                   'class="sm-tempo"', 'data-busca="', nome.lower()):
        assert trecho in h, trecho
    rodape = h.split('class="salao-rodape"')[1].split("</div>")[0]
    assert "<button" in rodape and 'type="checkbox"' not in rodape and "o-switch" not in rodape        # botões, não toggles
    assert rodape.count("Tela cheia") == 1 and rodape.count("Exibir comandas") == 1                    # nenhum botão duplicado
    assert h.count(">Nova comanda<") == 1 and h.count('data-dialog-open="dlg-gerar-mesas"') == 1
    livre_html = h.split(f'data-mesa="{livre}"')[0].rsplit('<div class="sm-card', 1)[1] + h.split(f'data-mesa="{livre}"')[1].split("</button>")[0]
    assert "Livre" in livre_html and "Em andamento" not in livre_html                                  # mesa livre nunca diz "Em andamento"
    js = web.get("/static/restaurante_mapa.js").text
    for trecho in ("requestFullscreen", "sem-divisao", "salao-busca", "sem-comandas", "sem-mesas"):
        assert trecho in js, trecho
    css = web.get("/static/restaurante.css").text
    assert ".salao-rail" in css and ".sem-divisao" in css and ".sm-livre" in css
    p = web.get(f"/restaurante/mapa/painel?mesa={mid}").text
    assert p.count("Gerenciar comanda") == 1 and p.count(">Fechar conta") == 1


def test_proporcao_altura_total_cartao_com_faixa_e_grade_fluida(web):
    cid = _empresa_admin()
    mid, rid, livre, _p, nome = _mesa_com_comanda(cid)
    h = web.get("/restaurante/mapa").text
    assert h.count('class="sm-faixa"') >= 2 and h.count('class="sm-corpo"') >= 2                      # cartão = faixa na cor da situação + corpo
    assert 'class="salao-topo"' in h and h.index('id="salao-sino"') > h.index('id="salao-busca"')       # sino e engrenagem na mesma barra da busca
    assert h.index('class="salao-rodape"') > h.index('id="salao-mapa"')                                 # rodapé depois da lista que rola
    css = web.get("/static/restaurante.css").text
    for trecho in ("minmax(clamp(150px, 14vw, 200px), 1fr)", "clamp(300px, 28vw, 420px)", "100dvh - var(--salao-topo)", ".sm-faixa", "max-width: 900px"):
        assert trecho in css, trecho
    js = web.get("/static/restaurante_mapa.js").text
    assert "medirAltura" in js and "--salao-topo" in js and "max-width: 1100px" not in js
    p = web.get(f"/restaurante/mapa/painel?mesa={mid}").text
    assert p.index('class="salao-links"') < p.index('class="salao-painel-pe"')                         # atalhos rolam com a lista; total e botões ficam presos
