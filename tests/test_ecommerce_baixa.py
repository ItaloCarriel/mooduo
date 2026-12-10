"""Validação financeira com fatura real do ERP, em base descartável e sem provedor."""

import uuid
from decimal import Decimal

import pytest
from psycopg.types.json import Jsonb

from mooduo.addons.mooduo_ecommerce import online as O
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_website.servico import criar_site,site_da_empresa
from mooduo.orm import Filter
from tests.test_entrada import _produto
from tests.test_fatura import _cliente


@pytest.mark.parametrize(("mesmo_diario","esperado"),[(True,"baixada"),(False,"divergencia")])
def test_pagamento_verificado_somente_baixa_fatura_lancada_no_diario_exato(make_env,mesmo_diario,esperado):
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        cli = _cliente(env)
        produto = _produto(env,"ECOM-FIN-" + uuid.uuid4().hex[:8],valor_compra=Decimal("1"))
        pedido = env["venda.pedido"].create({"parceiro_id":cli.id,"item_ids":[("create",
            {"produto_id":produto.id,"descricao":"Loja teste","quantidade":1,"preco_unitario":150})]})
        conta = F.conta(env,"estoque")
        diario = env["fin.diario"].create({"nome":"Conta transitória da loja","codigo":"ECOF","tipo":"banco",
                                          "conta_padrao_id":conta.id})
        ecom = uuid.uuid4()
        chk = uuid.uuid4()
        env.conn.execute("""INSERT INTO ecommerce_pedido (id,company_id,site_id,chave,numero,nome,email,
            itens,subtotal,frete,entrega,pagamento,estado,venda_id,online_provedor)
            VALUES (%s,%s,%s,%s,%s,'Pessoa Teste','loja@example.invalid',%s,150,0,'Retirada','Online','pago',%s,'infinitepay')""",
            (ecom,env.company_id,site.id,uuid.uuid4(),"WEB-FIN-"+ecom.hex,Jsonb([]),pedido.id))
        env.conn.execute("""INSERT INTO ecommerce_infinitepay_checkout (id,company_id,pedido_id,config_id,
           diario_id,handle,segredo_ref,base_url,centavos,estado,expira_em,nsu,pago_em,pago_centavos)
           VALUES (%s,%s,%s,%s,%s,'loja-teste','','https://app.example.com',15000,'pago',now(),%s,now(),15000)""",
           (chk,env.company_id,ecom,uuid.uuid4(),diario.id,"SIM-"+chk.hex))

        assert O.tentar_baixa(env,ecom) == "pendente"
        fatura = F.faturar_venda(env,F.confirmar_venda(env,pedido))
        if mesmo_diario:
            fatura.write({"diario_id":diario.id})
        assert O.tentar_baixa(env,ecom) == "pendente"
        F.lancar(env,fatura)
        assert O.tentar_baixa(env,ecom) == esperado
        baixas = env.conn.execute("SELECT baixa_ids FROM ecommerce_infinitepay_checkout WHERE id=%s",(chk,)).fetchone()[0]
        if mesmo_diario:
            assert len(baixas)==1
            assert O.tentar_baixa(env,ecom) is None
            ln = env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id",fatura.id),
                                                       Filter.eq("tipo_linha","contrapartida")),limit=1)
            assert F.residual_da_linha(env,ln,fatura) == 0
        else:
            assert baixas is None
