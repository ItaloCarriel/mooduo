"""CPF/CNPJ na nota do PDV varejo (CPF-1): pergunta, "Sem CPF", dígito verificador, limites com vigência, NFC-e em
homologação e venda offline pendente.

Nenhuma nota real: a NFC-e só é montada (XML em homologação); nada vai à SEFAZ.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import parametros as P
from mooduo.addons.mooduo_pos_base.models import _documento
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.addons.mooduo_settings.models import set_values
from mooduo.orm import Filter

from tests.test_pdv_fluxo import _forma, _loja, _produto, _venda_com_itens
from tests.test_pdv_nfce import B_montar, EMISSAO, _venda_paga
from tests.test_pdv_offline import _payload

CPF_OK = "52998224725"            # CPF de teste com dígitos verificadores certos (529.982.247-25)
CNPJ_OK = "11222333000181"        # CNPJ de teste com dígitos verificadores certos (11.222.333/0001-81)
NS = {"n": "http://www.portalfiscal.inf.br/nfe"}


def _param(env, chave, valor, ini="2026-01-01", fim=None, empresa=True):
    """Linha de fiscal_parametro: da empresa do teste (a dela vence a nacional) com a vigência pedida."""
    cid = next(iter(env.company_ids)) if empresa else None
    env.conn.execute(
        "INSERT INTO fiscal_parametro (id, company_id, chave, valor, unidade, vigencia_ini, vigencia_fim) "
        "VALUES (gen_random_uuid(), %s, %s, %s, 'reais', %s, %s)", (cid, chave, valor, ini, fim))


def _hoje(monkeypatch, ano, mes, dia):
    monkeypatch.setattr(P.clock, "hoje", lambda env=None: dt.date(ano, mes, dia))


def _venda(env, preco="10.00", qtd=1):
    set_values(env, {"pdv.pedir_cpf": True})        # o padrão; outros testes do caixa podem ter deixado desligado no banco
    arroz = _produto(env, preco=preco)
    caixa, _s, _p = _loja(env)
    return _venda_com_itens(env, caixa, (arroz, qtd)), _forma(env, "dinheiro", "Dinheiro")


def _pagar(env, venda, forma, **kw):
    total = S.totais(env, venda.id)["total_liquido"]
    return S.finalizar(env, venda.id, [{"forma_id": forma.id, "valor": str(total)}], **kw)


# ------------------------------------------------------------------ dígito verificador (CPF e CNPJ)
@pytest.mark.parametrize("valor,esperado", [
    ("529.982.247-25", CPF_OK), (CPF_OK, CPF_OK), ("11.222.333/0001-81", CNPJ_OK), (CNPJ_OK, CNPJ_OK)])
def test_documento_valido_passa_e_sai_so_com_digitos(valor, esperado):
    assert _documento(valor) == esperado


@pytest.mark.parametrize("valor,trecho", [
    ("529.982.247-24", "CPF inválido"), ("12345678900", "CPF inválido"), ("111.111.111-11", "CPF inválido"),
    ("000.000.000-00", "CPF inválido"), ("11.222.333/0001-82", "CNPJ inválido"), ("00000000000000", "CNPJ inválido"),
    ("1234567", "11 dígitos"), ("", "11 dígitos")])
def test_documento_invalido_e_recusado(valor, trecho):
    with pytest.raises(ValueError, match=trecho):
        _documento(valor)


def test_cpf_invalido_no_caixa_e_recusado_e_nao_grava(make_env):
    with make_env("A") as env:
        venda, _forma_ = _venda(env)
        with pytest.raises(ValueError, match="CPF inválido"):
            S.informar_documento(env, venda.id, "123.456.789-00")
        assert not env["pos.venda"].browse([venda.id]).cliente_documento
        with pytest.raises(ValueError, match="Digite o CPF"):
            S.informar_documento(env, venda.id, "  ")
        S.informar_documento(env, venda.id, "529.982.247-25")
        v = env["pos.venda"].browse([venda.id])
        assert v.cliente_documento == CPF_OK and v.cpf_situacao == "informado"


# ------------------------------------------------------------------ a pergunta e o "Sem CPF"
def test_sem_decisao_a_venda_volta_pedindo_o_cpf_e_nada_e_gravado(make_env):
    with make_env("A") as env:
        venda, dinheiro = _venda(env)
        with pytest.raises(S.CpfNaoDecidido, match="CPF/CNPJ na nota"):
            _pagar(env, venda, dinheiro, perguntar_cpf=True)
        v = env["pos.venda"].browse([venda.id])
        assert v.estado == "rascunho" and not v.cpf_situacao      # a venda segue aberta, sem pagamento


def test_sem_cpf_fecha_a_venda_e_nao_trava(make_env):
    with make_env("A") as env:
        venda, dinheiro = _venda(env)
        _pagar(env, venda, dinheiro, perguntar_cpf=True, sem_cpf=True)
        v = env["pos.venda"].browse([venda.id])
        assert v.estado == "paga" and v.cpf_situacao == "sem_cpf" and not v.cliente_documento


def test_sem_cpf_marcado_antes_vale_no_finalizar(make_env):
    with make_env("A") as env:
        venda, dinheiro = _venda(env)
        S.marcar_sem_cpf(env, venda.id)
        assert S.estado_cpf(env, env["pos.venda"].browse([venda.id]))["decidir"] is False
        _pagar(env, venda, dinheiro, perguntar_cpf=True)
        assert env["pos.venda"].browse([venda.id]).cpf_situacao == "sem_cpf"


def test_cpf_informado_fecha_como_informado(make_env):
    with make_env("A") as env:
        venda, dinheiro = _venda(env)
        S.informar_documento(env, venda.id, CPF_OK)
        _pagar(env, venda, dinheiro, perguntar_cpf=True)
        v = env["pos.venda"].browse([venda.id])
        assert v.estado == "paga" and v.cpf_situacao == "informado" and v.cliente_documento == CPF_OK


def test_informar_depois_de_sem_cpf_troca_a_decisao(make_env):
    with make_env("A") as env:
        venda, _dinheiro = _venda(env)
        S.marcar_sem_cpf(env, venda.id)
        S.informar_documento(env, venda.id, CNPJ_OK)
        v = env["pos.venda"].browse([venda.id])
        assert v.cpf_situacao == "informado" and S.estado_cpf(env, v)["documento_formatado"] == "11.222.333/0001-81"


def test_pedir_cpf_desligado_mantem_o_comportamento_atual(make_env):
    with make_env("A") as env:
        venda, dinheiro = _venda(env)
        set_values(env, {"pdv.pedir_cpf": False})
        assert S.estado_cpf(env, venda)["decidir"] is False
        _pagar(env, venda, dinheiro, perguntar_cpf=True)         # não pergunta
        v = env["pos.venda"].browse([venda.id])
        assert v.estado == "paga" and not v.cpf_situacao


def test_quem_nao_participa_da_pergunta_nao_e_perguntado(make_env):
    with make_env("A") as env:                                   # rotinas e testes antigos: sem perguntar_cpf
        venda, dinheiro = _venda(env)
        _pagar(env, venda, dinheiro)
        assert env["pos.venda"].browse([venda.id]).estado == "paga"


def test_sem_cpf_com_cliente_que_tem_cpf_no_cadastro_e_recusado(make_env):
    with make_env("A") as env:
        venda, _d = _venda(env)
        cliente = env["core.parceiro"].create({"nome": "Maria", "tipo_pessoa": "fisica", "eh_cliente": True,
                                               "cpf_cnpj": CPF_OK})
        S.definir_cliente(env, venda.id, cliente.id)
        with pytest.raises(ValueError, match="Tire o cliente"):
            S.marcar_sem_cpf(env, venda.id)
        assert S.estado_cpf(env, env["pos.venda"].browse([venda.id]))["documento"] == CPF_OK   # o do cadastro vai na nota


# ------------------------------------------------------------------ limites: vêm de fiscal_parametro, com vigência
def test_sementes_nacionais_existem_e_so_valem_a_partir_da_vigencia(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2026, 12, 31)
        assert P.limites_nfce(env) == {"identificacao": None, "vedada": None}
        _hoje(monkeypatch, 2027, 1, 1)
        assert P.limites_nfce(env) == {"identificacao": D("10000"), "vedada": D("200000")}


def test_identificacao_a_partir_do_limite_exige_documento_mesmo_com_sem_cpf(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2027, 1, 2)                           # semente nacional de R$ 10.000 já vigente
        venda, dinheiro = _venda(env, preco="10000.00")
        with pytest.raises(ValueError, match="R\\$ 10.000,00 ou mais precisa do CPF ou CNPJ"):
            _pagar(env, venda, dinheiro, perguntar_cpf=True, sem_cpf=True)
        with pytest.raises(ValueError, match="precisa do CPF ou CNPJ"):
            _pagar(env, venda, dinheiro)                          # vale também sem perguntar (limite é regra, não pergunta)
        S.informar_documento(env, venda.id, CPF_OK)
        _pagar(env, venda, dinheiro, perguntar_cpf=True)
        assert env["pos.venda"].browse([venda.id]).estado == "paga"


def test_abaixo_do_limite_o_sem_cpf_passa(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2027, 1, 2)
        venda, dinheiro = _venda(env, preco="9999.99")
        _pagar(env, venda, dinheiro, perguntar_cpf=True, sem_cpf=True)
        assert env["pos.venda"].browse([venda.id]).cpf_situacao == "sem_cpf"


def test_antes_da_vigencia_o_limite_nao_se_aplica(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2026, 12, 15)
        venda, dinheiro = _venda(env, preco="10000.00")
        _pagar(env, venda, dinheiro, perguntar_cpf=True, sem_cpf=True)
        assert env["pos.venda"].browse([venda.id]).estado == "paga"


def test_limite_da_empresa_vence_o_nacional_e_a_vigencia_manda(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2027, 3, 10)
        _param(env, P.CHAVE_IDENTIFICACAO, 500, ini="2027-01-01", fim="2027-02-28")     # venceu
        _param(env, P.CHAVE_IDENTIFICACAO, 700, ini="2027-03-01")                       # vigente
        _param(env, P.CHAVE_IDENTIFICACAO, 900, ini="2027-06-01")                       # ainda não
        assert P.valor(env, P.CHAVE_IDENTIFICACAO, company_id=next(iter(env.company_ids))) == D("700")
        assert P.valor(env, P.CHAVE_IDENTIFICACAO) == D("10000")                         # sem empresa: o nacional
        venda, dinheiro = _venda(env, preco="950.00")
        with pytest.raises(ValueError, match="R\\$ 700,00 ou mais"):
            _pagar(env, venda, dinheiro, perguntar_cpf=True, sem_cpf=True)
        _hoje(monkeypatch, 2027, 6, 1)                                                    # muda a vigência: muda a regra
        with pytest.raises(ValueError, match="R\\$ 900,00 ou mais"):
            _pagar(env, venda, dinheiro, perguntar_cpf=True, sem_cpf=True)


def test_sem_tabela_de_parametros_nada_e_exigido(make_env, monkeypatch):
    with make_env("A") as env:
        monkeypatch.setattr(P, "_tabela_existe", lambda env: False)
        venda, dinheiro = _venda(env, preco="999999.00")
        _pagar(env, venda, dinheiro, perguntar_cpf=True, sem_cpf=True, nfce_automatica=True)
        assert env["pos.venda"].browse([venda.id]).estado == "paga"


def test_nfce_vedada_acima_do_limite_bloqueia_com_mensagem(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2027, 1, 2)
        _param(env, P.CHAVE_VEDADA, 300)
        venda, dinheiro = _venda(env, preco="300.00")
        S.informar_documento(env, venda.id, CPF_OK)
        with pytest.raises(ValueError, match="NFC-e não pode ser usada em venda de R\\$ 300,00 ou mais"):
            _pagar(env, venda, dinheiro, perguntar_cpf=True, nfce_automatica=True)
        _pagar(env, venda, dinheiro, perguntar_cpf=True, nfce_automatica=False)           # sem NFC-e sozinha, a venda fecha
        assert env["pos.venda"].browse([venda.id]).estado == "paga"


def test_nota_nfce_da_venda_acima_do_limite_de_vedacao_nao_e_montada(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2027, 1, 2)
        _param(env, P.CHAVE_VEDADA, 50)
        venda, _total, _prod = _venda_paga(env, cpf=CPF_OK)          # 2 × R$ 50 = R$ 100
        with pytest.raises(FT.DadoFiscalAusente, match="NFC-e não pode ser usada"):
            FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)


# ------------------------------------------------------------------ NFC-e em homologação: dest
def _xml_dest(nf):
    return B_montar(nf)


def test_cpf_valido_sai_no_dest_da_nfce_em_homologacao(make_env):
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env, cpf=CPF_OK)
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.ambiente == 2                                       # homologação: nenhuma nota real
        raiz = _xml_dest(nf)
        dest = raiz.find(".//n:dest", NS)
        assert dest.find("n:CPF", NS).text == CPF_OK and dest.find("n:CNPJ", NS) is None
        assert "HOMOLOGACAO" in dest.find("n:xNome", NS).text         # em homologação o nome é o texto fixo da SEFAZ
        assert dest.find("n:indIEDest", NS).text == "9" and dest.find("n:enderDest", NS) is None


def test_cnpj_valido_sai_no_dest_como_cnpj(make_env):
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env, cpf=CNPJ_OK)
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        dest = _xml_dest(nf).find(".//n:dest", NS)
        assert dest.find("n:CNPJ", NS).text == CNPJ_OK and dest.find("n:CPF", NS) is None


def test_sem_cpf_e_consumidor_padrao_saem_sem_dest(make_env):
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)                       # sem CPF: cliente "Consumidor final" 000.000.000-00
        assert env["core.parceiro"].browse([venda.cliente_id]).cpf_cnpj == "00000000000"
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.destinatario is None and _xml_dest(nf).find(".//n:dest", NS) is None


def test_cpf_digitado_vai_na_nota_mesmo_com_cliente_escolhido(make_env):
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        cliente = env["core.parceiro"].create({"nome": "Maria", "tipo_pessoa": "fisica", "eh_cliente": True})
        env["pos.venda"].browse([venda.id]).write({"cliente_id": cliente.id, "cliente_nome": "Maria"})
        env.conn.execute("UPDATE pos_venda SET cliente_documento = %s WHERE id = %s", (CPF_OK, venda.id))
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.destinatario.documento == CPF_OK


def test_documento_invalido_nunca_vai_para_a_nota(make_env):
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        env.conn.execute("UPDATE pos_venda SET cliente_documento = '12345678900' WHERE id = %s", (venda.id,))
        with pytest.raises(FT.DadoFiscalAusente, match="inválido"):
            FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)


# ------------------------------------------------------------------ venda offline: pendência
def _offline(env, **extra):
    dinheiro = _forma(env, "dinheiro", "Dinheiro")
    arroz = _produto(env)
    caixa, sessao, ponto = _loja(env)
    env["estoque.movimento"].create({"ponto_id": ponto.id, "produto_id": arroz.id, "tipo": "entrada",
                                     "quantidade": D("10"), "origem": "teste"})
    dados = {**_payload(caixa, sessao, arroz, dinheiro), **extra}
    r = S.sincronizar_venda(env, dados)
    return env["pos.venda"].search(Filter.eq("uuid_local", uuid.UUID(dados["uuid"])), limit=1), r


def test_venda_offline_sem_documento_fica_com_o_cpf_pendente(make_env):
    with make_env("A") as env:
        venda, r = _offline(env)
        assert venda.estado == "paga" and venda.cpf_situacao == "pendente"
        assert not venda.aviso_sincronizacao                       # a pendência é a marca cpf_situacao, sem ruído no aviso


def test_venda_offline_com_documento_valido_vai_na_nota(make_env):
    with make_env("A") as env:
        venda, _r = _offline(env, documento="529.982.247-25")
        assert venda.cpf_situacao == "informado" and venda.cliente_documento == CPF_OK
        assert not venda.aviso_sincronizacao


def test_venda_offline_com_documento_invalido_e_aceita_e_fica_pendente(make_env):
    with make_env("A") as env:
        venda, _r = _offline(env, documento="123.456.789-00")
        assert venda.estado == "paga" and venda.cpf_situacao == "pendente" and not venda.cliente_documento
        assert "inválido" in venda.aviso_sincronizacao and "pendente" in venda.aviso_sincronizacao


def test_venda_offline_com_sem_cpf_do_operador_nao_fica_pendente(make_env):
    with make_env("A") as env:
        venda, _r = _offline(env, sem_cpf=True)
        assert venda.cpf_situacao == "sem_cpf"
        assert not venda.aviso_sincronizacao or "pendente" not in venda.aviso_sincronizacao


def test_venda_offline_acima_do_limite_nunca_e_recusada_so_pendente(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2027, 1, 2)
        _param(env, P.CHAVE_IDENTIFICACAO, 5)                        # a venda de teste (R$ 20) passa do limite
        venda, _r = _offline(env, sem_cpf=True)
        assert venda.estado == "paga" and venda.cpf_situacao == "pendente"

