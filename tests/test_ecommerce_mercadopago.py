from __future__ import annotations

import hashlib
import hmac
import sys
import time
import uuid
from types import SimpleNamespace
from decimal import Decimal

import pytest

from mooduo.addons.mooduo_ecommerce import mercadopago as M
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, site_da_empresa


TOKEN = "APP_USR-sintetico-sem-uso"
SECRETO = "assinatura-teste-mercado-pago"
MEIOS = [{"id":"pix","payment_type_id":"bank_transfer","status":"active"},
         {"id":"outro","payment_type_id":"bank_transfer","status":"active"},
         {"id":"master","payment_type_id":"credit_card","status":"active"}]


def _assinar(pid,req,segredo=SECRETO):
    ts = str(int(time.time()))
    mac = hmac.new(segredo.encode(),f"id:{pid};request-id:{req};ts:{ts};".encode(),hashlib.sha256).hexdigest()
    return f"ts={ts},v1={mac}"


def test_assinatura_e_hosts():
    mac = _assinar("12345","request-id")
    assert M.assinatura_valida(SECRETO,mac,"request-id","12345")
    assert not M.assinatura_valida(SECRETO,mac,"request-id","12346")
    assert not M.assinatura_valida(SECRETO,mac,"request-id","12345",agora=0)
    assert not M.assinatura_valida(SECRETO,mac+",ts=123","request-id","12345")
    assert M.url_checkout("https://www.mercadopago.com.br/checkout/v1/redirect?pref_id=teste")
    assert M.url_checkout("https://www.mercadopago.com/mlb/checkout/start?pref_id=teste")
    for u in ("https://www.mercadopago.com.br.evil.invalid/checkout/teste", "https://mercadopago.com.br@evil.invalid/checkout/teste",
              "http://mercadopago.com.br/checkout/teste","https://mercadopago.com.br/outro"):
        assert M.url_checkout(u) is None
    for u in ("https://127.0.0.1","http://loja.exemplo.com","https://x.local","https://exemplo.com/qualquer"):
        with pytest.raises(M.ErroMercadoPago):
            M.origem_publica(u)


def test_checkout_mercado_pago_isola_empresa_e_confere_pagamento(make_env,monkeypatch):
    classe = M.ClienteMP
    observados = []
    status = {"status":"approved","status_detail":"accredited","live_mode":True,"currency_id":"BRL",
              "collector_id":7777,"transaction_amount":"27.50","payment_method_id":"pix","payment_type_id":"bank_transfer",
              "id":12345}

    class Fake:
        def __init__(self, acesso):
            assert acesso == TOKEN

        def vendedor(self):
            return "7777"

        def meios(self):
            return MEIOS

        def criar(self, dados):
            observados.append(dados)
            return {"id":"pref-mock","external_reference":dados["external_reference"],"collector_id":7777,
                    "init_point":"https://www.mercadopago.com.br/checkout/v1/redirect?pref_id=pref-mock"}

        def consultar(self, pid):
            assert pid == "12345"
            return status.copy()

    monkeypatch.setattr(M,"ClienteMP",Fake)
    monkeypatch.setattr(M.settings,"scheduler_interval_seconds",30)
    pedido = uuid.uuid4()
    with make_env("A",rollback=False) as env:
        cid = env.company_id
        site = site_da_empresa(env) or criar_site(env)
        publicar_site(env)
        M.configurar(env,ativo=True,pix=True,cartao=False,origem="https://app.exemplo.com.br",acesso=TOKEN,assinatura=SECRETO)
        cfg = M._ativa(env)
        assert TOKEN not in cfg["acesso_cifrado"] and SECRETO not in cfg["assinatura_cifrada"]
        env.conn.execute("""INSERT INTO ecommerce_pedido
            (id,company_id,site_id,chave,numero,nome,email,itens,subtotal,frete,entrega,pagamento)
            VALUES (%s,%s,%s,%s,'WEB-MP-TESTE','Cliente fictício','teste@example.invalid','[]',25,2.50,'Motoboy','Mercado Pago')""",
            (pedido,cid,site.id,uuid.uuid4()))
        from mooduo import clock
        from mooduo.addons.mooduo_catalogo.promocoes import Contexto, Item
        from mooduo.addons.mooduo_catalogo.promocoes_uso import reservar
        from tests.test_promocoes_cadastro import criar
        campanha, _, produto = criar(env, tipo="valor", valor=Decimal(5))
        campanha.transicionar("liberada")
        reservar(env, str(pedido), [Item("1", str(produto.id), "", Decimal(1), Decimal(30))],
                 Contexto(str(cid), "ecommerce", clock.now()), total_esperado=25)
        assert [x["id"] for x in M.opcoes(env,Decimal("27.50"))] == [M.PIX]
        with pytest.raises(M.ErroMercadoPago):
            M.reservar(env,pedido,Decimal("27.50"),M.CARTAO)
        M.reservar(env,pedido,Decimal("27.50"),M.PIX)
        ch = M.para_pedido(env,pedido)["id"]
        status["external_reference"] = str(ch)
    assert M.gerar_um(cid)
    assert not M.gerar_um(cid)
    [payload] = observados
    assert payload["items"][0]["unit_price"] == 27.5
    assert payload["items"][0]["currency_id"] == "BRL"
    assert payload["expires"] and payload["expiration_date_from"] < payload["expiration_date_to"]
    assert payload["payment_methods"]["default_payment_method_id"] == "pix"
    assert {"id":"outro"} in payload["payment_methods"]["excluded_payment_methods"]
    assinatura = _assinar("12345","pedido-123")
    with make_env("B",allowed="AB") as env:
        assert M.para_pedido(env,pedido) is None
        assert not M.avisar(env,ch,assinatura,"pedido-123","12345")
    with make_env("A") as env:
        assert M.para_pedido(env,pedido)["url"].startswith("https://www.mercadopago.com.br/checkout/")
        assert not M.avisar(env,ch,"ruim","pedido-123","12345")
        assert M.avisar(env,ch,assinatura,"pedido-123","12345")
        assert M.avisar(env,ch,assinatura,"pedido-123","12345")
        assert env.conn.execute("SELECT count(*) FROM ecommerce_mp_evento WHERE checkout_id=%s",(ch,)).fetchone()[0]==1
        assert M.confirmar_um(env)
        assert M.para_pedido(env,pedido)["estado"] == "pago"
        assert env.conn.execute("SELECT estado FROM ecommerce_pedido WHERE id=%s",(pedido,)).fetchone()[0]=="pago"
        assert env.conn.execute("SELECT estado,liquido FROM catalogo_promocao_uso WHERE referencia=%s",
                                (str(pedido),)).fetchone() == ("confirmado", Decimal(25))
        assert not M.confirmar_um(env)
        assert M.tentar_baixa(env,pedido) is None  # não há diário nem pedido de venda
        diario = env["fin.diario"].create({"company_id":env.company_id,"codigo":"MP-TESTE","nome":"Diário teste MP","tipo":"banco"})
        venda = env["venda.pedido"].create({"company_id":env.company_id,"nome":"Rascunho teste MP"})
        env.conn.execute("UPDATE ecommerce_pedido SET venda_id=%s WHERE id=%s",(venda.id,pedido))
        env.conn.execute("UPDATE ecommerce_mp_checkout SET diario_id=%s WHERE id=%s",(diario.id,ch))
        chamadas = []

        def baixar(env_pag,ch_pag):
            chamadas.append((env_pag.company_id,ch_pag["diario_id"],ch_pag["centavos"]))
            return "baixada",["pagamento-simulado"]

        monkeypatch.setitem(sys.modules,"mooduo.addons.mooduo_ecommerce.online",SimpleNamespace(_baixa=baixar))
        assert M.tentar_baixa(env) is None  # não há adesão a baixa automática
        assert M.tentar_baixa(env,pedido) == "baixada"
        assert M.tentar_baixa(env,pedido) is None
        assert chamadas == [(env.company_id,diario.id,2750)]
        assert M.para_pedido(env,pedido)["financeiro"] == "baixada"
        status["status"] = "refunded"
        assert M.avisar(env,ch,_assinar("12345","estorno-123"),"estorno-123","12345")
        assert M.confirmar_um(env)
        assert M.para_pedido(env,pedido)["estado"] == "divergencia"
        assert env.conn.execute("SELECT estado FROM ecommerce_pedido WHERE id=%s",(pedido,)).fetchone()[0]=="pago"
    # Preserve o pedido da etapa do worker até a limpeza, sem gravar o diário de teste.
    with make_env("A",rollback=False) as env:
        env.conn.execute("DELETE FROM ecommerce_pedido WHERE id=%s",(pedido,))
        env.conn.execute("DELETE FROM ecommerce_mp_config WHERE id=%s",(cfg["id"],))
        from mooduo.addons.mooduo_website.servico import remover_site
        remover_site(env)
    monkeypatch.setattr(M,"ClienteMP",classe)


def test_verificacao_nao_trata_retorno_ou_valor_diferente_como_pagamento():
    ref = uuid.uuid4()
    ch = {"id":ref,"vendedor":"7","centavos":100,"metodo":"cartao"}
    data = {"id":1,"external_reference":str(ref),"collector_id":7,"live_mode":True,"currency_id":"BRL",
            "transaction_amount":"1.00","payment_type_id":"credit_card"}
    assert M._valida_pagamento(data,ch,"1")
    for campo,valor in (("transaction_amount","1.01"),("currency_id","USD"),("collector_id",8),
                        ("external_reference","outro"),("live_mode",False),("id",2),
                        ("payment_type_id","debit_card"),("transaction_amount_refunded","0.01")):
        assert not M._valida_pagamento({**data,campo:valor},ch,"1")


def test_reembolso_exige_pagamento_original_e_valor_exato():
    ref = uuid.uuid4()
    ch = {"id":ref,"vendedor":"7","centavos":1000,"metodo":"cartao","pago_em":True,"pagamento_id":"1"}
    data = {"id":1,"external_reference":str(ref),"collector_id":7,"live_mode":True,"currency_id":"BRL",
            "transaction_amount":"10.00","payment_type_id":"credit_card","status":"refunded",
            "transaction_amount_refunded":"10.00"}
    assert M._reembolso_verificado(data,ch,"1") == 1000
    assert M._reembolso_verificado({**data,"status":"approved","status_detail":"partially_refunded",
                                    "transaction_amount_refunded":"2.50"},ch,"1") == 250
    for campo, valor in (("id",2),("collector_id",8),("external_reference","outro"),
                         ("live_mode",False),("currency_id","USD"),("transaction_amount","10.01"),
                         ("payment_type_id","debit_card"),("status","charged_back"),
                         ("transaction_amount_refunded","9.99"),("transaction_amount_refunded","10.01"),
                         ("transaction_amount_refunded","NaN"),("transaction_amount_refunded","0.001")):
        assert M._reembolso_verificado({**data,campo:valor},ch,"1") == 0
    assert not M._reembolso_verificado(data,{**ch,"pagamento_id":"2"},"1")
    assert not M._reembolso_verificado(data,{**ch,"pago_em":None},"1")


@pytest.mark.parametrize("vinculado", [None, "rascunho", "confirmado", "entregue", "baixada"])
def test_reembolso_promocional_comprovado_no_worker(make_env, monkeypatch, vinculado):
    from mooduo import clock
    from mooduo.addons.mooduo_catalogo.promocoes import Contexto, Item
    from mooduo.addons.mooduo_catalogo.promocoes_uso import reservar
    from mooduo.addons.mooduo_ecommerce import servico as S
    from mooduo.addons.mooduo_fatura import servico as F
    from mooduo.orm import Filter
    from psycopg.types.json import Jsonb
    from tests.test_ecommerce_vinculo_comercial import como_admin
    from tests.test_promocoes_cadastro import criar

    resposta = {"status":"approved","status_detail":"accredited","live_mode":True,"currency_id":"BRL",
                "collector_id":7777,"transaction_amount":"27.50","payment_method_id":"pix",
                "payment_type_id":"bank_transfer","id":12345}

    class Fake:
        def __init__(self, acesso):
            assert acesso == TOKEN

        def vendedor(self):
            return "7777"

        def meios(self):
            return MEIOS

        def consultar(self, pid):
            assert pid == "12345"
            return resposta.copy()

    monkeypatch.setattr(M,"ClienteMP",Fake)
    monkeypatch.setattr(M.settings,"scheduler_interval_seconds",30)
    with make_env("A") as env:
        cid = env.company_id
        site = site_da_empresa(env) or criar_site(env)
        M.configurar(env,ativo=True,pix=True,cartao=False,origem="https://app.exemplo.com.br",
                     acesso=TOKEN,assinatura=SECRETO)
        pedido = uuid.uuid4()
        env.conn.execute("""INSERT INTO ecommerce_pedido
            (id,company_id,site_id,chave,numero,nome,email,itens,subtotal,frete,entrega,pagamento)
            VALUES (%s,%s,%s,%s,%s,'Cliente fictício','teste@example.invalid','[]',25,2.50,'Retirada','Mercado Pago')""",
            (pedido,cid,site.id,uuid.uuid4(),"WEB-MP-"+pedido.hex[:12]))
        campanha, _, produto = criar(env,tipo="valor",valor=Decimal(5))
        campanha.transicionar("liberada")
        reservar(env,str(pedido),[Item("1",str(produto.id),"",Decimal(1),Decimal(30))],
                 Contexto(str(cid),"ecommerce",clock.now()),total_esperado=25)
        M.reservar(env,pedido,Decimal("27.50"),M.PIX)
        ch = M.para_pedido(env,pedido)["id"]
        resposta["external_reference"] = str(ch)
        # Simula somente o checkout já aberto para executar o worker, sem HTTP real.
        env.conn.execute("UPDATE ecommerce_mp_checkout SET estado='aberto' WHERE id=%s",(ch,))
        def evento():
            req = uuid.uuid4().hex
            assert M.avisar(env,ch,_assinar("12345",req),req,"12345")
            assert M.confirmar_um(env)
        evento()
        if vinculado:
            S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="Sintético")
            env.conn.execute("UPDATE ecommerce_pedido SET itens=%s WHERE id=%s",
                             (Jsonb([{"id":str(produto.id),"nome":"Sintético","quantidade":1,"preco":"25","total":"25"}]),pedido))
            venda = env["venda.pedido"].browse(S.encaminhar(env,site,pedido))
            if vinculado in ("confirmado","entregue"):
                venda = F.confirmar_venda(env,venda)
                fat = F.faturar_venda(env,venda)
                if vinculado == "entregue":
                    car = env["ped.carrinho"].search(Filter.eq("venda_id",venda.id),limit=1)
                    F.concluir_carrinho(env,car)
                    F.cancelar(env,fat)
            elif vinculado == "baixada":
                env.conn.execute("UPDATE ecommerce_mp_checkout SET financeiro='baixada',baixa_ids='[]'::jsonb WHERE id=%s",(ch,))
        def estado_uso():
            return env.conn.execute("SELECT estado FROM catalogo_promocao_uso WHERE referencia=%s",
                                    (str(pedido),)).fetchone()[0]
        assert estado_uso() == "confirmado"
        resposta.update(status="approved",status_detail="partially_refunded",transaction_amount_refunded="2.50")
        evento()
        assert M.para_pedido(env,pedido)["reembolsado_centavos"] == 250
        assert estado_uso() == "confirmado"
        assert M.tentar_baixa(env,pedido) is None
        if not vinculado:
            with pytest.raises(S.LojaErro,match="reembolsado"):
                S.encaminhar(env,site,pedido)
        # Um valor integral incorreto e um evento antigo de aprovação não liberam cota.
        resposta.update(status="refunded",transaction_amount_refunded="27.49")
        evento()
        assert M.para_pedido(env,pedido)["reembolsado_centavos"] == 250
        resposta.update(status="approved",status_detail="accredited",transaction_amount_refunded="0")
        evento()
        assert estado_uso() == "confirmado" and M.para_pedido(env,pedido)["estado"] == "divergencia"
        resposta.update(status="refunded",transaction_amount_refunded="27.50")
        evento()
        evento()
        assert M.para_pedido(env,pedido)["reembolsado_centavos"] == 2750
        bloqueado = vinculado in ("confirmado","entregue","baixada")
        assert estado_uso() == ("confirmado" if bloqueado else "estornado")
        assert S.ficha(env,site,pedido)["estado"] == ("pago" if bloqueado else "cancelado")
        assert M.tentar_baixa(env,pedido) is None
        if vinculado:
            assert env["venda.pedido"].browse(venda.id).estado == (venda.estado if bloqueado else "cancelado")
        if vinculado == "confirmado":
            with pytest.raises(S.LojaErro,match="administrador"):
                S.conciliar_reembolso(env,site,pedido)
            admin = como_admin(env)
            with pytest.raises(S.LojaErro,match="Cancele primeiro a fatura"):
                S.conciliar_reembolso(admin,site,pedido)
            assert estado_uso() == "confirmado"
            F.cancelar(admin,admin["fin.movimento"].browse(fat.id))
            with pytest.raises(F.FaturaErro,match="reembolso"):
                F.faturar_venda(admin,admin["venda.pedido"].browse(venda.id))
            S.conciliar_reembolso(admin,site,pedido)
            S.conciliar_reembolso(admin,site,pedido)
            assert estado_uso() == "estornado"
            assert S.ficha(admin,site,pedido)["estado"] == "cancelado"
            assert admin["venda.pedido"].browse(venda.id).estado == "cancelado"
            assert admin["ped.carrinho"].search(Filter.eq("venda_id",venda.id),limit=1).estado == "cancelado"
        elif bloqueado:
            admin = como_admin(env)
            with pytest.raises(S.LojaErro,match="entrega registrada" if vinculado == "entregue" else "sem baixa"):
                S.conciliar_reembolso(admin,site,pedido)
            assert estado_uso() == "confirmado"
