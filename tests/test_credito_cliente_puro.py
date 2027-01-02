from decimal import Decimal
import pytest
from mooduo.orm.credito_cliente_lab import atualizacao, canonico, criacao

@pytest.mark.parametrize('k,v', [('credito_autorizado', True), ('limite_credito', '1200.00'),
                                ('solicitar_autorizacao_venda', True), ('carencia_dias', 4)])
def test_criacao_protegida(k,v):
    with pytest.raises(PermissionError): criacao({k:v}, 'A', False)
    with pytest.raises(PermissionError): criacao({k:v,'shared':True}, 'A', True)
    with pytest.raises(PermissionError): criacao({k:v,'company_id':'B'}, 'A', True)
    with pytest.raises(PermissionError): criacao({k:v}, 'A', True, sistema=True)
    assert criacao({k:v}, 'A', True)=={k}

@pytest.mark.parametrize('k,v', [('credito_autorizado', True), ('limite_credito', '1200.00'),
                                ('solicitar_autorizacao_venda', True), ('carencia_dias', 4)])
def test_edicao_protegida(k,v):
    a={'company_id':'A'}
    with pytest.raises(PermissionError): atualizacao(a,{k:v},'A',False)
    with pytest.raises(PermissionError): atualizacao(a,{k:v},'B',True)
    with pytest.raises(PermissionError): atualizacao({'company_id':None},{k:v},'A',True)
    with pytest.raises(PermissionError): atualizacao(a,{k:v},'A',True,sistema=True)
    with pytest.raises(PermissionError): atualizacao(a,{k:v,'company_id':'B'},'A',True)
    assert atualizacao(a,{k:v},'A',True)=={k}

def test_form_sem_mudanca_e_credito_existente():
    a={'company_id':'A','credito_autorizado':True,'limite_credito':Decimal('1200.00'),'carencia_dias':4}
    assert atualizacao(a,{'limite_credito':'1200','carencia_dias':'4','nome':'QA'},'A',False)==set()
    assert atualizacao(a,{'email':'qa@example.org'},'A',False,sistema=True)==set()
    with pytest.raises(PermissionError): atualizacao(a,{'credito_autorizado':False},'A',False)
    with pytest.raises(PermissionError): atualizacao(a,{'company_id':None},'A',True)
    with pytest.raises(PermissionError): atualizacao(a,{'company_id':'B'},'A',False)

def test_cadastro_rapido_e_automatico():
    assert criacao({'nome':'QA','pagamento_avista':True},'A',False)==set()
    assert criacao({'nome':'QA','shared':True},None,False,sistema=True)==set()
    assert criacao({'credito_autorizado':False,'limite_credito':None,'carencia_dias':None},'A',False)==set()

@pytest.mark.parametrize('k,v',[('credito_autorizado','false'),('credito_autorizado',0),('limite_credito',True),('limite_credito','NaN'),('limite_credito','Infinity'),('carencia_dias','1.5')])
def test_valores_ambiguos_falham_fechado(k,v):
    with pytest.raises(ValueError): canonico(k,v)
