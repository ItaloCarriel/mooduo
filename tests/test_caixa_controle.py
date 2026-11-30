"""Controle de caixa unificado (SM-24): tipos de caixa, abertura, sangria, suprimento, transferência, recebimento de
títulos no caixa, fechamento com diferença, lançamentos automáticos, comandas do restaurante e as telas."""

from __future__ import annotations

import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_financeiro import lancamentos_auto as L
from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.orm import Filter


def _caixa(env, tipo="pdv", nome=None):
    cod = f"T{uuid.uuid4().hex[:5].upper()}"
    return env["fin.caixa"].create({"codigo": cod, "nome": nome or f"Caixa {cod}", "tipo": tipo})


def _forma(env, tipo, nome):
    achou = env["pgto.forma"].search(Filter.and_(Filter.eq("tipo", tipo), Filter.eq("ativo", True)), limit=1)
    return achou or env["pgto.forma"].create({"nome": nome, "tipo": tipo})


def _lancamento(env, ref):
    return env["fin.movimento"].search(Filter.and_(Filter.eq("ref", ref), Filter.eq("origem", L.ORIGEM)), limit=1)


def _titulo(env, preco="150"):
    """Fatura de cliente lançada com uma parcela em aberto."""
    from mooduo.addons.mooduo_fatura import servico as F

    cli = env["core.parceiro"].create({"nome": f"Cliente caixa {uuid.uuid4().hex[:4]}", "tipo_pessoa": "fisica",
                                       "eh_cliente": True})
    prod = env["core.produto"].create({"sku": f"CX-{uuid.uuid4().hex[:6]}", "nome": "Produto do título",
                                       "preco_base": preco})
    ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D(preco)})]})
    fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
    parcela = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id), limit=1))[0]
    return fat, parcela, cli


# ------------------------------------------------------------------ tipos e segmentos
def test_tipo_padrao_e_capacidades_por_tipo(make_env):
    with make_env("A") as env:
        assert _caixa(env).tipo == "pdv"                       # caixa que já existia continua PDV
        assert C.capacidades("pdv") == {"vende": True, "recebe_titulos": False, "comandas": False}
        assert C.capacidades("recebimento")["recebe_titulos"] and not C.capacidades("recebimento")["vende"]
        assert C.capacidades("comandas")["comandas"]
        with pytest.raises(Exception):
            env["fin.caixa"].create({"codigo": "XX1", "nome": "Ruim", "tipo": "inexistente"})


def test_tipos_sugeridos_por_segmento():
    assert C.tipos_do_segmento("restaurante")[0] == "comandas"
    assert C.tipos_do_segmento("varejo")[0] == "pdv"
    assert C.tipos_do_segmento("varejo.oficina")[0] == "balcao"
    assert C.tipos_do_segmento("Varejo > Pet Shop") == C.TIPOS_POR_SEGMENTO["petshop"]
    assert C.tipos_do_segmento("servicos")[0] == "recebimento"
    assert C.tipos_do_segmento("Varejo > Loja de Roupas/Vestuário") == C.TIPOS_POR_SEGMENTO["vestuario"]
    assert C.tipos_do_segmento("Varejo > Oficina Mecânica") == C.TIPOS_POR_SEGMENTO["oficina"]
    assert C.tipos_do_segmento(None) == C.TIPOS_PADRAO


# ------------------------------------------------------------------ abertura, sangria, suprimento
def test_abertura_sangria_suprimento_e_lancamentos(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        cx = _caixa(env, "recebimento")
        s = C.abrir(env, cx.id, "100.00")
        assert s.estado == "aberta" and s.fundo_troco == D("100.00")
        with pytest.raises(ValueError, match="já tem um caixa aberto"):
            C.abrir(env, cx.id, "0")
        sup = C.suprimento(env, s.id, "50.00", "troco extra")
        san = C.sangria(env, s.id, "30.00", "cofre")
        assert sup.forma_id == din.id and san.forma_id == din.id
        with pytest.raises(ValueError, match="Disponível agora"):
            C.sangria(env, s.id, "500.00", "demais")
        assert C.sistema_por_forma(env, s)[din.id] == D("120.00")
        # lançamentos automáticos, uma vez por documento
        assert _lancamento(env, f"auto:pdv_abertura:{s.id}")
        assert _lancamento(env, f"auto:pdv_suprimento:{sup.id}")
        assert _lancamento(env, f"auto:pdv_sangria:{san.id}")
        logs = {l.tipo for l in env["pos.log"].search(Filter.eq("sessao_id", s.id))}
        assert {"sangria", "suprimento"} <= logs


def test_fechamento_com_diferenca_gera_quebra_e_recolhimento(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        pix = _forma(env, "pix", "PIX")
        cx = _caixa(env, "outros")
        s = C.abrir(env, cx.id, "100.00")
        env["fin.movimento_caixa"].create({"sessao_id": s.id, "tipo": "venda", "valor": "40.00", "forma_id": din.id})
        env["fin.movimento_caixa"].create({"sessao_id": s.id, "tipo": "venda", "valor": "25.00", "forma_id": pix.id})
        previa = {l["forma_id"]: l["valor_sistema"] for l in C.previa_fechamento(env, s.id)}
        assert previa == {din.id: D("140.00"), pix.id: D("25.00")}
        linhas = C.fechar_sessao(env, s.id, {din.id: "135.00", pix.id: "25.00"})
        dif = {l["forma_id"]: l["diferenca"] for l in linhas}
        assert dif == {din.id: D("-5.00"), pix.id: D("0.00")}
        assert env["fin.sessao_caixa"].browse([s.id]).estado == "fechada"
        conf = env["fin.sessao_forma"].search(Filter.and_(Filter.eq("sessao_id", s.id), Filter.eq("forma_id", din.id)),
                                              limit=1)
        assert conf.diferenca == D("-5.00")
        assert _lancamento(env, f"auto:pdv_quebra_falta:{conf.id}")
        assert _lancamento(env, f"auto:pdv_recolhimento_fechamento:{conf.id}")
        with pytest.raises(ValueError, match="não está aberto"):
            C.fechar_sessao(env, s.id, {})
        rel = C.relatorio(env, s.id)
        assert rel["estado"] == "fechada" and rel["diferenca_total"] == D("-5.00")
        assert rel["totais"]["venda"] == D("65.00")


# ------------------------------------------------------------------ transferência
def test_transferencia_para_outro_caixa_e_para_o_banco(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        a = C.abrir(env, _caixa(env, "pdv", "Caixa A").id, "200.00")
        b = C.abrir(env, _caixa(env, "recebimento", "Caixa B").id, "0")
        saida = C.transferir(env, a.id, "80.00", f"caixa:{b.caixa_id}", "troco")
        assert saida.tipo == "sangria" and saida.origem_id == b.id
        entrada = env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("sessao_id", b.id),
                                                                Filter.eq("tipo", "suprimento")), limit=1)
        assert entrada.valor == D("80.00") and entrada.origem_id == saida.id
        assert C.sistema_por_forma(env, a)[din.id] == D("120.00")
        assert C.sistema_por_forma(env, b)[din.id] == D("80.00")
        with pytest.raises(ValueError, match="mesmo de origem"):
            C.transferir(env, a.id, "1", f"caixa:{a.caixa_id}")
        from mooduo.addons.mooduo_fatura import servico as F

        banco = env["fin.conta_bancaria"].create({"nome": "Banco caixa", "tipo_conta": "corrente",
                                                  "conta_id": F.conta(env, "banco").id})
        dep = C.transferir(env, a.id, "100.00", f"banco:{banco.id}")
        assert dep.tipo == "sangria" and "Depósito no banco" in dep.motivo
        assert _lancamento(env, f"auto:deposito_caixa_banco:caixa:{dep.id}")
        with pytest.raises(ValueError, match="Disponível agora"):
            C.transferir(env, a.id, "100.00", f"banco:{banco.id}")


# ------------------------------------------------------------------ recebimento de títulos
def test_recebimento_de_titulo_no_caixa_baixa_a_parcela_e_entra_na_conferencia(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        pix = _forma(env, "pix", "PIX")
        fat, parcela, cli = _titulo(env, "150")
        s = C.abrir(env, _caixa(env, "recebimento").id, "0")
        achados = C.titulos_em_aberto(env, cli.nome)
        assert [t["parcela_id"] for t in achados] == [str(parcela.id)]
        r1 = C.receber_titulo(env, s.id, parcela.id, din.id, "100.00", chave="k1")
        assert r1.tipo == "recebimento" and r1.baixa_id and r1.origem_id == parcela.id
        assert C.receber_titulo(env, s.id, parcela.id, din.id, "100.00", chave="k1").id == r1.id   # clique duplo
        p = env["fin.parcela"].browse([parcela.id])
        assert p.saldo == D("50.00") and p.situacao == "aberta"
        with pytest.raises(ValueError, match="passa do saldo"):
            C.receber_titulo(env, s.id, parcela.id, pix.id, "60.00")
        C.receber_titulo(env, s.id, parcela.id, pix.id)                  # o resto, no PIX
        assert env["fin.parcela"].browse([parcela.id]).situacao == "paga"
        assert C.titulos_em_aberto(env, cli.nome) == []
        sistema = C.sistema_por_forma(env, env["fin.sessao_caixa"].browse([s.id]))
        assert sistema[din.id] == D("100.00") and sistema[pix.id] == D("50.00")
        # a baixa lança na conta da gaveta (diário de caixa do dinheiro), contra Clientes
        gaveta = L.contas(env, "pdv_recebimento_dinheiro")[0]
        linhas = env["fin.movimento_linha"].search(Filter.eq("movimento_id", r1.baixa_id))
        assert any(ln.conta_id == gaveta.id and ln.debito == D("100.00") for ln in linhas)
        # a leitura X da impressora do caixa mostra os recebimentos
        from mooduo.addons.mooduo_pos_base import impressao as IMP

        texto = IMP.texto_relatorio(env, s.id)
        assert "Recebimentos de titulos R$" in texto and "150,00" in texto


def test_caixa_de_pdv_nao_recebe_titulo_e_caixa_de_recebimento_nao_vende(make_env):
    from mooduo.addons.mooduo_pos_retail import servico as S

    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        _fat, parcela, _cli = _titulo(env, "20")
        pdv = C.abrir(env, _caixa(env, "pdv").id, "0")
        with pytest.raises(ValueError, match="não recebe títulos"):
            C.receber_titulo(env, pdv.id, parcela.id, din.id)
        rec = _caixa(env, "recebimento")
        C.abrir(env, rec.id, "0")
        with pytest.raises(ValueError, match="não faz venda no PDV"):
            S.venda_do_caixa(env, rec.id)
        balcao = _caixa(env, "balcao")
        sb = C.abrir(env, balcao.id, "0")
        assert S.venda_do_caixa(env, balcao.id)                         # balcão vende
        assert C.receber_titulo(env, sb.id, parcela.id, din.id).valor == D("20.00")   # e recebe


def test_estorno_do_recebimento_reabre_a_parcela(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        _fat, parcela, _cli = _titulo(env, "70")
        s = C.abrir(env, _caixa(env, "recebimento").id, "0")
        r = C.receber_titulo(env, s.id, parcela.id, din.id)
        assert env["fin.parcela"].browse([parcela.id]).situacao == "paga"
        with pytest.raises(ValueError, match="motivo"):
            C.estornar_recebimento(env, r.id, "x")
        est = C.estornar_recebimento(env, r.id, "cliente desistiu")
        assert est.tipo == "estorno" and est.valor == D("70.00")
        assert C.estornar_recebimento(env, r.id, "de novo").id == est.id          # uma vez só
        p = env["fin.parcela"].browse([parcela.id])
        assert p.situacao == "aberta" and p.saldo == D("70.00")
        assert C.sistema_por_forma(env, env["fin.sessao_caixa"].browse([s.id]))[din.id] == D("0.00")


# ------------------------------------------------------------------ comandas do restaurante
def test_pagamento_da_comanda_entra_no_caixa_de_comandas_e_baixa_a_fatura(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento as FB
    from mooduo.addons.mooduo_pos_restaurant import servico as R
    from tests.test_restaurante import _comanda_paga

    class _Res:
        situacao = "autorizada"

    monkeypatch.setattr(FB, "emitir_fatura", lambda *a, **k: _Res())
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        sem_caixa, _ = _comanda_paga(env, "CXA0")                      # sem caixa de comandas aberto: segue como antes
        assert not env["fin.movimento_caixa"].search(Filter.eq("origem_modelo", "rest.pagamento"), limit=1)
        s = C.abrir(env, _caixa(env, "comandas").id, "50.00")
        comanda, _ = _comanda_paga(env, "CXA1", preco="40")             # R$ 80 em dinheiro
        movs = list(env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("sessao_id", s.id),
                                                                  Filter.eq("tipo", "venda"))))
        assert len(movs) == 1 and movs[0].valor == D("80.00") and movs[0].forma_id == din.id
        R.fechar_comanda(env, comanda.id)                               # fatura ao fechar
        fat = env["rest.comanda"].browse([comanda.id]).movimento_id
        assert fat
        mov = env["fin.movimento_caixa"].browse([movs[0].id])
        assert mov.baixa_id                                             # o pagamento do caixa baixou a fatura
        parc = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat)))
        assert all(p.situacao == "paga" for p in parc)
        assert C.sistema_por_forma(env, env["fin.sessao_caixa"].browse([s.id]))[din.id] == D("130.00")
        del sem_caixa


# ------------------------------------------------------------------ telas
def _entrar(c):
    from mooduo.seed import ADMIN_PASSWORD

    for senha in ("mooduo", ADMIN_PASSWORD):
        c.post("/login", data={"login": "admin", "senha": senha})
        if c.get("/produtos", follow_redirects=False).status_code == 200:
            break
    return c


def test_telas_do_controle_de_caixa(make_env, conn, companies):
    from mooduo.web.app import app

    row = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()
    chave = next(k for k, v in companies.items() if v == row[0])
    cid = None
    try:
        with TestClient(app) as c:                                # a aplicação sobe antes (ela prepara o plano de contas)
            _entrar(c)
            with make_env(chave, rollback=False) as env:
                din = _forma(env, "dinheiro", "Dinheiro")
                cx = _caixa(env, "recebimento", "Caixa Recebe Web")
                _fat, parcela, cli = _titulo(env, "33")
                cid, pid = cx.id, parcela.id
            r = c.get("/pdv/controle")
            assert r.status_code == 200 and "Caixa Recebe Web" in r.text and "Recebimento de títulos" in r.text
            r = c.post(f"/pdv/controle/{cid}/abrir", data={"fundo": "10,00"}, follow_redirects=False)
            assert r.status_code == 303 and "/pdv/controle/sessao/" in r.headers["location"]
            sid = r.headers["location"].split("/sessao/")[1].split("?")[0]
            r = c.get(f"/pdv/controle/sessao/{sid}?q={cli.nome}")
            assert r.status_code == 200 and "Receber título" in r.text and cli.nome in r.text
            r = c.post(f"/pdv/controle/sessao/{sid}/receber",
                       data={"parcela_id": str(pid), "forma_id": str(din.id), "valor": "33,00", "chave": "web-1"},
                       follow_redirects=True)
            assert r.status_code == 200 and "Recebimento de título" in r.text
            r = c.post(f"/pdv/controle/sessao/{sid}/sangria", data={"valor": "5,00", "motivo": "cofre"},
                       follow_redirects=True)
            assert r.status_code == 200
            r = c.get(f"/pdv/controle/sessao/{sid}/fechar")
            assert r.status_code == 200 and "Contado" in r.text
            r = c.post(f"/pdv/controle/sessao/{sid}/fechar", data={f"contado_{din.id}": "38,00"},
                       follow_redirects=False)
            assert r.status_code == 303 and "/relatorio" in r.headers["location"]
            r = c.get(f"/pdv/controle/sessao/{sid}/relatorio")
            assert r.status_code == 200 and "Conferência por forma" in r.text and "Diferença total" in r.text
            # o caixa de recebimento não aparece na lista de caixas de venda do PDV
            from mooduo.web import pdv_web

            with make_env(chave) as env:
                assert str(cid) not in {x["id"] for x in pdv_web._caixas(env)}
    finally:
        if cid is None:
            return
        with make_env(chave, rollback=False) as env:
            env.conn.execute("DELETE FROM pos_log WHERE sessao_id IN (SELECT id FROM fin_sessao_caixa WHERE caixa_id = %s)", (cid,))
            env.conn.execute("DELETE FROM fin_sessao_forma WHERE sessao_id IN (SELECT id FROM fin_sessao_caixa WHERE caixa_id = %s)", (cid,))
            env.conn.execute("DELETE FROM fin_movimento_caixa WHERE sessao_id IN (SELECT id FROM fin_sessao_caixa WHERE caixa_id = %s)", (cid,))
            env.conn.execute("DELETE FROM fin_sessao_caixa WHERE caixa_id = %s", (cid,))
            env.conn.execute("DELETE FROM fin_caixa WHERE id = %s", (cid,))
