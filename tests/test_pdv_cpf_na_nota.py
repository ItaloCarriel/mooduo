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
CNPJ_OK = "11444777000161"        # CNPJ de teste com dígitos certos (11.444.777/0001-61); não é o da empresa de teste
NS = {"n": "http://www.portalfiscal.inf.br/nfe"}


def _param(env, chave, valor, ini="2026-01-01", fim=None, empresa=True, revisado="2026-12-15"):
    """Linha de fiscal_parametro: da empresa do teste (a dela vence a nacional) com a vigência pedida. Só linha
    revisada pelo Fiscal vale (``revisado=None``: linha sem revisão, que deve ser ignorada)."""
    cid = next(iter(env.company_ids)) if empresa else None
    env.conn.execute(
        "INSERT INTO fiscal_parametro (id, company_id, chave, valor, unidade, vigencia_ini, vigencia_fim, revisado_por_fiscal) "
        "VALUES (gen_random_uuid(), %s, %s, %s, 'reais', %s, %s, %s)", (cid, chave, valor, ini, fim, revisado))


def _cpf_novo() -> str:
    """CPF de teste com dígitos verificadores certos e aleatório (o cadastro por CPF não acha um de outro teste)."""
    import random

    base = [random.randint(0, 9) for _ in range(9)]
    while len(set(base)) == 1:
        base = [random.randint(0, 9) for _ in range(9)]
    for n in (10, 11):
        s = sum(d * p for d, p in zip(base, range(n, 1, -1)))
        base.append((s * 10 % 11) % 10)
    return "".join(map(str, base))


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
    ("529.982.247-25", CPF_OK), (CPF_OK, CPF_OK), ("11.444.777/0001-61", CNPJ_OK), (CNPJ_OK, CNPJ_OK)])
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
        assert v.cpf_situacao == "informado" and S.estado_cpf(env, v)["documento_formatado"] == "11.444.777/0001-61"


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
        _hoje(monkeypatch, 2017, 1, 31)
        assert P.limites_nfce(env) == {"identificacao": None, "vedada": None}
        _hoje(monkeypatch, 2017, 2, 1)                              # Ajuste SINIEF 19/16: já vale pelo ICMS
        assert P.limites_nfce(env) == {"identificacao": D("10000"), "vedada": D("200000")}


def test_sementes_revisadas_pelo_fiscal_com_vigencia_e_fonte(make_env):
    with make_env("A") as env:
        linhas = env.conn.execute(
            "SELECT chave, valor, vigencia_ini, revisado_por_fiscal, fonte FROM fiscal_parametro WHERE company_id IS NULL "
            "AND chave IN (%s, %s) ORDER BY chave", (P.CHAVE_IDENTIFICACAO, P.CHAVE_VEDADA)).fetchall()
        assert [(c, D(v)) for c, v, *_ in linhas] == [(P.CHAVE_IDENTIFICACAO, D("10000")), (P.CHAVE_VEDADA, D("200000"))]
        for _c, _v, ini, revisado, fonte in linhas:
            assert ini == dt.date(2017, 2, 1) and revisado == dt.date(2026, 12, 15)
            assert "Ajuste SINIEF 19/16 cl. 4ª VII 'a' e § 4º" in fonte and "Ato Conjunto 12/2026" in fonte
            assert "AM Dec. 34.459/14" in fonte


def test_linha_nao_revisada_pelo_fiscal_e_ignorada(make_env, monkeypatch):
    with make_env("A") as env:
        _hoje(monkeypatch, 2027, 3, 10)
        cid = next(iter(env.company_ids))
        _param(env, P.CHAVE_IDENTIFICACAO, 700, ini="2027-01-01", revisado=None)          # sem revisão: não vale
        assert P.valor(env, P.CHAVE_IDENTIFICACAO, company_id=cid) == D("10000")           # fica o nacional revisado
        _param(env, P.CHAVE_IDENTIFICACAO, 800, ini="2027-02-01")                          # revisada: vale
        assert P.valor(env, P.CHAVE_IDENTIFICACAO, company_id=cid) == D("800")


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
        _hoje(monkeypatch, 2017, 1, 15)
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
        assert nf.destinatario.nome == ""                              # A3: o nome da Maria não vai com o CPF de outro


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



# ------------------------------------------------------------------ parecer do Fiscal (PR #360) e revisão do Arquiteto
def _emissao(ano, mes, dia):
    return dt.datetime(ano, mes, dia, 10, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


def test_venda_offline_pendente_acima_do_limite_nao_gera_xml(make_env, monkeypatch):
    """Fiscal R2: a venda offline fica paga e pendente (o caixa nunca recusa), mas a NFC-e sem CPF não é montada."""
    with make_env("A") as env:
        _param(env, P.CHAVE_IDENTIFICACAO, 5)                        # a venda de teste (R$ 20) passa do limite
        venda, _r = _offline(env)
        assert venda.estado == "paga" and venda.cpf_situacao == "pendente"
        with pytest.raises(FT.DadoFiscalAusente, match="precisa do CPF ou CNPJ"):
            FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert env["pos.venda"].browse([venda.id]).estado == "paga"


def test_identificacao_na_montagem_usa_maior_ou_igual(make_env):
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        _param(env, P.CHAVE_IDENTIFICACAO, 100)                      # venda de teste: 2 × R$ 50 = R$ 100 (igual)
        with pytest.raises(FT.DadoFiscalAusente, match="R\\$ 100,00 ou mais"):
            FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)


def _cliente_com_documento_ruim(env, nome="Cliente Ruim"):
    cliente = env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True})
    env.conn.execute("UPDATE core_parceiro SET cpf_cnpj = '12345678900' WHERE id = %s", (cliente.id,))
    return cliente


def test_cadastro_com_cpf_invalido_abaixo_do_limite_nota_sai_sem_dest_e_caixa_avisa(make_env):
    """Fiscal R3: a venda já paga não fica sem NFC-e por causa do cadastro; o caixa avisa para corrigir."""
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        cliente = _cliente_com_documento_ruim(env)
        env.conn.execute("UPDATE pos_venda SET cliente_id = %s, cliente_nome = %s, cliente_documento = NULL WHERE id = %s",
                         (cliente.id, "Cliente Ruim", venda.id))
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.destinatario is None and _xml_dest(nf).find(".//n:dest", NS) is None
        aberta, _dinheiro = _venda(env)
        S.definir_cliente(env, aberta.id, cliente.id)
        estado = S.estado_cpf(env, env["pos.venda"].browse([aberta.id]))
        assert estado["cadastro_invalido"] is True and estado["documento"] == ""
        assert S.documento_da_venda(env, env["pos.venda"].browse([aberta.id])) == ""


def test_cadastro_com_cpf_invalido_acima_do_limite_vira_pendencia(make_env):
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        _param(env, P.CHAVE_IDENTIFICACAO, 50)
        cliente = _cliente_com_documento_ruim(env)
        env.conn.execute("UPDATE pos_venda SET cliente_id = %s, cliente_documento = NULL WHERE id = %s", (cliente.id, venda.id))
        with pytest.raises(FT.DadoFiscalAusente, match="precisa do CPF ou CNPJ"):
            FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)


def test_cnpj_do_emitente_no_dest_e_recusado(make_env, monkeypatch):
    """Fiscal R5: dest com o mesmo CNPJ do emitente (rejeição 220) não sai; o caixa também recusa."""
    import dataclasses

    from mooduo.addons.mooduo_fiscal_br import servico as FS

    with make_env("A") as env:
        original = FS.emitente_da_empresa
        monkeypatch.setattr(FS, "emitente_da_empresa", lambda e: dataclasses.replace(original(e), cnpj=CNPJ_OK))
        venda, _total, _prod = _venda_paga(env, cpf=CNPJ_OK)
        with pytest.raises(FT.DadoFiscalAusente, match="mesmo da loja"):
            FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        monkeypatch.setattr(S, "_cnpj_da_loja", lambda e: CNPJ_OK)
        aberta, _dinheiro = _venda(env)
        with pytest.raises(ValueError, match="própria loja"):
            S.informar_documento(env, aberta.id, "11.444.777/0001-61")
        assert not env["pos.venda"].browse([aberta.id]).cliente_documento


def test_sem_nome_xnome_omitido_em_producao_e_texto_fixo_em_homologacao(make_env):
    """Fiscal R7: sem nome, o xNome some em produção (nunca "CONSUMIDOR"); em homologação fica o texto fixo."""
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env, cpf=CPF_OK)
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.destinatario.nome == ""
        assert "HOMOLOGACAO" in _xml_dest(nf).find(".//n:dest/n:xNome", NS).text
        nf.ambiente = 1                                                # só o XML em memória: nada é transmitido
        dest = _xml_dest(nf).find(".//n:dest", NS)
        assert dest.find("n:CPF", NS).text == CPF_OK and dest.find("n:xNome", NS) is None
        assert "CONSUMIDOR" not in "".join(dest.itertext())
        env.conn.execute("UPDATE pos_venda SET cliente_nome = 'Joana Silva' WHERE id = %s", (venda.id,))
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        nf.ambiente = 1
        assert _xml_dest(nf).find(".//n:dest/n:xNome", NS).text == "Joana Silva"


def test_nome_so_acompanha_o_documento_do_proprio_cliente(make_env):
    """Arquiteto A3: CPF digitado de outra pessoa não leva o nome do cliente escolhido; o do próprio cliente leva."""
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        outro = _cpf_novo()
        maria = env["core.parceiro"].create({"nome": "Maria", "tipo_pessoa": "fisica", "eh_cliente": True, "cpf_cnpj": outro})
        env.conn.execute("UPDATE pos_venda SET cliente_id = %s, cliente_nome = 'Maria', cliente_documento = %s WHERE id = %s",
                         (maria.id, CPF_OK, venda.id))
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.destinatario.documento == CPF_OK and nf.destinatario.nome == ""
        env.conn.execute("UPDATE pos_venda SET cliente_documento = %s WHERE id = %s", (outro, venda.id))
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        assert nf.destinatario.documento == outro and nf.destinatario.nome == "Maria"


def test_reenvio_de_contingencia_e_venda_cancelada_nao_caem_nas_barreiras_novas(make_env):
    """Arquiteto A2: a nota que já existe (contingência rejeitada, venda cancelada regerada) é corrigida e reenviada."""
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        _param(env, P.CHAVE_VEDADA, 50)
        _param(env, P.CHAVE_IDENTIFICACAO, 50)
        env.conn.execute("UPDATE pos_venda SET cliente_documento = '12345678900' WHERE id = %s", (venda.id,))
        with pytest.raises(FT.DadoFiscalAusente):
            FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1, reenvio_contingencia=True)
        assert nf.destinatario is None
        env.conn.execute("UPDATE pos_venda SET estado = 'cancelada', cancelada_em = now(), "
                         "justificativa = 'Cancelada no teste do CPF-1 (reenvio)' WHERE id = %s", (venda.id,))
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1, regerar_cancelada=True)
        assert nf.destinatario is None


def test_limite_lido_na_data_da_emissao(make_env):
    """Arquiteto A2: o limite é o vigente no dhEmi da nota, não o de hoje."""
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        _param(env, P.CHAVE_IDENTIFICACAO, 50, ini="2026-12-01")
        FT.montar_nota_do_pdv(env, venda.id, emissao=_emissao(2026, 11, 24), serie=1, numero=1)   # antes da vigência
        with pytest.raises(FT.DadoFiscalAusente, match="precisa do CPF ou CNPJ"):
            FT.montar_nota_do_pdv(env, venda.id, emissao=_emissao(2026, 12, 10), serie=1, numero=1)


def test_cliente_criado_pelo_cpf_do_caixa_nao_leva_o_cpf_no_nome(make_env):
    """Arquiteto B1 (LGPD): o cadastro automático guarda o número só em cpf_cnpj; o nome (listas e MCP) leva a máscara."""
    from mooduo.addons.mooduo_mcp.consultas import VIEWS

    with make_env("A") as env:
        cpf = _cpf_novo()
        venda, dinheiro = _venda(env)
        S.informar_documento(env, venda.id, cpf)
        _pagar(env, venda, dinheiro, perguntar_cpf=True)
        cliente = env["core.parceiro"].search(Filter.eq("cpf_cnpj", cpf), limit=1)
        assert cliente, "o fechamento cria o cadastro do consumidor pelo CPF"
        assert cpf not in cliente.nome and S.formatar_documento(cpf) not in cliente.nome
        assert cliente.nome == f"Consumidor ***.***.**{cpf[8]}-{cpf[9:]}"
        _slug, _rotulo, modelo, _busca, campos = VIEWS["mooduo_clientes"][0]
        assert modelo == "core.parceiro" and "cpf_cnpj" not in campos
        visao = " ".join(str(getattr(cliente, c)) for c in campos)
        assert cpf not in visao and S.formatar_documento(cpf) not in visao


def test_pedir_cpf_desligado_acima_do_limite_forca_a_pergunta(make_env):
    """Arquiteto B2/A9: com pdv.pedir_cpf desligado, a partir do limite o caixa mostra o campo, sem "Sem CPF"."""
    with make_env("A") as env:
        venda, dinheiro = _venda(env)                                # R$ 10
        set_values(env, {"pdv.pedir_cpf": False})
        assert S.estado_cpf(env, venda)["pedir"] is False
        _param(env, P.CHAVE_IDENTIFICACAO, 10)
        estado = S.estado_cpf(env, venda)
        assert estado["pedir"] is True and estado["exige"] is True and estado["decidir"] is True
        assert estado["limite_formatado"] == "R$ 10,00"
        S.marcar_sem_cpf(env, venda.id)                              # "Sem CPF" não decide quando o valor exige
        estado = S.estado_cpf(env, env["pos.venda"].browse([venda.id]))
        assert estado["decidir"] is True and estado["sem_cpf"] is False
        with pytest.raises(ValueError, match="precisa do CPF ou CNPJ"):
            _pagar(env, venda, dinheiro, perguntar_cpf=True)


def test_vendas_com_cpf_pendente_aparecem_no_fechamento(make_env):
    """Arquiteto A4: a marca 'pendente' tem onde aparecer (tela de fechamento do caixa)."""
    with make_env("A") as env:
        venda, _r = _offline(env)
        lista = S.vendas_cpf_pendente(env, venda.sessao_id)
        assert [v["id"] for v in lista] == [str(venda.id)]
        assert CPF_OK not in str(lista)


# ------------------------------------------------------------------ A5: RLS, reverso, outra empresa e log
def test_rls_do_fiscal_parametro(make_env, companies):
    import psycopg

    a, b = companies["A"], companies["B"]
    with make_env("A") as env:
        conn = env.conn
        _param(env, P.CHAVE_IDENTIFICACAO, 700)                     # da própria empresa: grava
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                _param(env, P.CHAVE_IDENTIFICACAO, 1, ini="2026-02-01", empresa=False)    # nacional: só por migração
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute("INSERT INTO fiscal_parametro (id, company_id, chave, valor, unidade, vigencia_ini) "
                             "VALUES (gen_random_uuid(), %s, 'x', 1, 'reais', '2026-01-01')", (b,))
        assert conn.execute("UPDATE fiscal_parametro SET valor = 1 WHERE company_id IS NULL").rowcount == 0
        assert conn.execute("DELETE FROM fiscal_parametro WHERE company_id IS NULL").rowcount == 0
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(b) + "}",))
        empresas = {r[0] for r in conn.execute("SELECT company_id FROM fiscal_parametro")}
        assert a not in empresas and None in empresas               # B vê o nacional e não vê o da A


def test_migracao_0013_duas_vezes_e_reverso(make_env):
    from pathlib import Path

    from tests.contabil_asserts import rodar_sql

    pasta = Path(P.__file__).parent
    with make_env("A") as env:
        rodar_sql(env.conn, pasta / "migrations" / "0013_parametro.sql")
        rodar_sql(env.conn, pasta / "migrations" / "0013_parametro.sql")
        assert env.conn.execute("SELECT count(*) FROM fiscal_parametro WHERE company_id IS NULL").fetchone()[0] == 2
        rodar_sql(env.conn, pasta / "migrations_reverso" / "0013_reverso.sql")
        assert env.conn.execute("SELECT to_regclass('fiscal_parametro')").fetchone()[0] is None
        assert P.valor(env, P.CHAVE_IDENTIFICACAO) is None          # sem tabela: nada é exigido


def test_outra_empresa_nao_informa_cpf_na_venda(make_env, companies):
    with make_env("A") as env:
        venda, _dinheiro = _venda(env)
        env.conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(companies["B"]) + "}",))
        with pytest.raises(Exception):
            with env.conn.transaction():
                S.informar_documento(env, venda.id, CPF_OK)
        env.conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(companies["A"]) + "}",))
        assert not env.conn.execute("SELECT cliente_documento FROM pos_venda WHERE id = %s", (venda.id,)).fetchone()[0]


def test_cpf_nunca_vai_para_o_log_nem_para_as_mensagens(make_env, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    mensagens = []
    with make_env("A") as env:
        venda, dinheiro = _venda(env)
        for ruim in ("123.456.789-00", "11.222.333/0001-00"):
            with pytest.raises(ValueError) as erro:
                S.informar_documento(env, venda.id, ruim)
            mensagens.append(str(erro.value))
            assert "123" not in str(erro.value) and "11222333" not in str(erro.value)
        S.informar_documento(env, venda.id, CPF_OK)
        _pagar(env, venda, dinheiro, perguntar_cpf=True)
        paga, _total, _prod = _venda_paga(env, cpf=CPF_OK)
        FT.montar_nota_do_pdv(env, paga.id, emissao=EMISSAO, serie=1, numero=1)
    texto = caplog.text + " ".join(mensagens)
    assert CPF_OK not in texto and "529.982.247-25" not in texto
