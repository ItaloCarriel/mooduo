"""QA — clientes: validação do cadastro de pessoa, crédito, busca, consulta da venda, PDV, localidades e avulsos.

Cobre documento (CPF/CNPJ), tipo de pessoa, papéis, enquadramento fiscal, dia de pagamento, limites das grades,
contas do grupo, duplicidade, isolamento por empresa, alíquotas de ICMS por estado e as leituras para a venda e o caixa.
Os casos estão em docs/qa/clientes.md.
"""

from __future__ import annotations

from decimal import Decimal as D

import psycopg
import pytest

import mooduo.addons.mooduo_core.models  # noqa: F401  (registra core.parceiro antes do módulo de clientes)
from mooduo.addons.mooduo_clientes import aliquotas_estado as AL
from mooduo.addons.mooduo_clientes import models as C
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_settings.models import set_values
from mooduo.orm import Filter


def _pf(env, nome="Maria QA", **kw):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", **kw})


def _pj(env, razao="Empresa QA Ltda", **kw):
    return env["core.parceiro"].create({"razao_social": razao, "tipo_pessoa": "juridica", **kw})


# ------------------------------------------------------------------ funções puras
@pytest.mark.parametrize("entrada, esperado", [
    (None, None), ("", None), ("abc", None), ("123.456.789-09", "12345678909"), (12345, "12345"), ("a1b2", "12"),
])
def test_deve_extrair_somente_digitos_ou_none(entrada, esperado):
    assert C._digits(entrada) == esperado


@pytest.mark.parametrize("entrada, esperado", [
    ("7", D("7")), ("17,5", D("17.5")), ("1.234,5", None),     # 1234,5 passa de 100 → recusa abaixo
    ("12%", D("12")), (" 0 ", D("0")), (100, D("100")), ("", None), (None, None),
])
def test_deve_converter_aliquota_do_estado_em_decimal(entrada, esperado):
    vals = {"x": entrada}
    if entrada == "1.234,5":
        with pytest.raises(ValueError, match="vai de 0 a 100"):
            C._aliquota(vals, "x", "A alíquota")
        return
    C._aliquota(vals, "x", "A alíquota")
    assert vals["x"] == esperado


@pytest.mark.parametrize("entrada, mensagem", [("abc", "é um percentual"), ("-1", "vai de 0 a 100"), ("100,01", "vai de 0 a 100")])
def test_deve_recusar_aliquota_do_estado_invalida(entrada, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        C._aliquota({"x": entrada}, "x", "A alíquota")


def test_nao_deve_tocar_na_aliquota_quando_o_campo_nao_veio():
    vals = {}
    C._aliquota(vals, "x", "A alíquota")
    assert vals == {}


@pytest.mark.parametrize("row, esperado", [
    ({}, D("0.00")),                                                                          # sem crédito autorizado
    ({"credito_autorizado": True, "limite_credito": "1000"}, D("1000")),
    ({"credito_autorizado": True, "limite_credito": "1000", "duplicata_aberta": "300", "debito_cheque": "200"}, D("500")),
    ({"credito_autorizado": True, "limite_credito": "100", "duplicata_aberta": "300"}, D("0.00")),   # estourou: não fica negativo
    ({"credito_autorizado": False, "limite_credito": "1000"}, D("0.00")),
    ({"credito_autorizado": True, "limite_credito": None}, D("0.00")),
])
def test_deve_calcular_credito_restante_sem_ficar_negativo(row, esperado):
    assert C.credito_restante(row) == esperado


@pytest.mark.parametrize("row, esperado", [
    ({"solicitar_autorizacao_venda": True, "credito_autorizado": True, "limite_credito": "10"}, "Bloqueado: pede autorização"),
    ({"duplicata_vencida": "0.01", "credito_autorizado": True, "limite_credito": "10"}, "Com vencidos"),
    ({"cheque_sem_saldo": "50"}, "Com vencidos"),
    ({}, "Só à vista"),
    ({"credito_autorizado": True, "limite_credito": "100", "duplicata_aberta": "100"}, "Limite usado"),
    ({"credito_autorizado": True, "limite_credito": "100"}, "Liberado"),
])
def test_deve_classificar_a_situacao_de_credito_pela_ordem_das_regras(row, esperado):
    assert C.situacao_credito(row) == esperado


@pytest.mark.parametrize("linha, enquadramento, tipo, esperado", [
    ({"aplica_consumidor": True}, "consumidor_final", "fisica", True),
    ({"aplica_consumidor": False}, "consumidor_final", "fisica", False),
    ({"aplica_contribuinte": True}, "contribuinte_icms", "juridica", True),
    ({"aplica_produtor_rural": True}, "produtor_rural", "fisica", True),
    ({"aplica_produtor_rural": True}, "produtor_rural", "juridica", False),        # produtor rural só existe na pessoa física
    ({"aplica_consumidor": True}, None, "fisica", False),
    ({"aplica_consumidor": True}, "outro", "fisica", False),
])
def test_deve_aplicar_reducao_do_grupo_somente_ao_enquadramento_marcado(linha, enquadramento, tipo, esperado):
    assert C.reducao_vale(linha, enquadramento, tipo_pessoa=tipo) is esperado


def test_deve_somar_moeda_tratando_vazio_como_zero():
    assert C._money(None) == D("0") and C._money("1.50") == D("1.50") and C._money("") == D("0")


# ------------------------------------------------------------------ pessoa: documento
@pytest.mark.parametrize("campo, valor, mensagem", [
    ("cpf", "1234567890", "O CPF precisa ter 11 números"),
    ("cpf", "123456789012", "O CPF precisa ter 11 números"),
    ("cnpj", "1234567890123", "O CNPJ precisa ter 14 números"),
    ("conjuge_cpf", "123", "CPF do cônjuge precisa ter 11"),
    ("cpf_cnpj", "123456789012", "CPF precisa ter 11 números e CNPJ 14"),
])
def test_deve_recusar_documento_com_quantidade_de_digitos_errada(make_env, campo, valor, mensagem):
    with make_env("A") as env:
        with pytest.raises(ValueError, match=mensagem):
            _pf(env, **{campo: valor})


def test_deve_recusar_documento_do_favorecido_com_tamanho_invalido(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="favorecido precisa ter 11 ou 14 números"):
            C.preparar_pessoa(env, {"nome": "x", "documento_favorecido": "123"})
        ok = C.preparar_pessoa(env, {"nome": "x", "documento_favorecido": "123.456.789-09"})
        assert ok["documento_favorecido"] == "12345678909"


def test_deve_gravar_cpf_so_com_digitos_e_copiar_para_cpf_cnpj(make_env):
    with make_env("A") as env:
        p = _pf(env, cpf="123.456.789-09")
        assert p.cpf == "12345678909" and p.cpf_cnpj == "12345678909"
        assert p.display_name == "Maria QA — 123.456.789-09"


def test_deve_inferir_pessoa_fisica_quando_cpf_cnpj_tem_11_digitos_e_juridica_quando_14(make_env):
    with make_env("A") as env:
        fisica = env["core.parceiro"].create({"nome": "Sem tipo", "cpf_cnpj": "12345678909"})
        juridica = env["core.parceiro"].create({"nome": "Sem tipo PJ", "cpf_cnpj": "11222333000181"})
        assert fisica.tipo_pessoa == "fisica" and fisica.cpf == "12345678909"
        assert juridica.tipo_pessoa == "juridica" and juridica.cnpj == "11222333000181"


def test_deve_preencher_cnpj_cpf_cnpj_e_razao_social_na_pessoa_juridica(make_env):
    with make_env("A") as env:
        p = _pj(env, cnpj="11.222.333/0001-81")
        assert p.cnpj == p.cpf_cnpj == "11222333000181" and p.nome == "Empresa QA Ltda"


def test_deve_usar_o_nome_como_razao_social_quando_so_o_nome_foi_informado_na_pj(make_env):
    with make_env("A") as env:
        p = env["core.parceiro"].create({"nome": "Só nome", "tipo_pessoa": "juridica"})
        assert p.razao_social == "Só nome"


def test_deve_recusar_pj_sem_razao_social_nem_nome(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Preencha a razão social"):
            env["core.parceiro"].create({"nome": "  ", "tipo_pessoa": "juridica"})


def test_deve_recusar_pf_sem_nome(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Preencha o nome do cliente"):
            env["core.parceiro"].create({"nome": "   ", "tipo_pessoa": "fisica"})


def test_deve_marcar_como_cliente_quando_nenhum_papel_foi_escolhido(make_env):
    with make_env("A") as env:
        assert _pf(env).eh_cliente is True
        forcado = _pf(env, "Sem papel", eh_cliente=False)               # nenhum papel marcado: vira cliente
        assert forcado.eh_cliente is True
        forn = _pf(env, "Fornecedor QA", eh_fornecedor=True, eh_cliente=False)
        assert forn.eh_fornecedor is True and not forn.eh_cliente


def test_deve_recusar_produtor_rural_em_pessoa_juridica(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="não usa o enquadramento de produtor rural"):
            _pj(env, enquadramento_fiscal="produtor_rural")


@pytest.mark.parametrize("papel", ["eh_funcionario", "eh_vendedor", "eh_comprador", "cobrador", "tecnico", "comissionado"])
def test_deve_recusar_papel_de_pessoa_fisica_em_pessoa_juridica(make_env, papel):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="só existem na pessoa física"):
            _pj(env, **{papel: True})


def test_deve_exigir_documento_somente_quando_a_configuracao_esta_ligada(make_env):
    with make_env("A") as env:
        assert _pf(env, "Sem documento livre").cpf_cnpj is None
        set_values(env, {"contatos.exigir_documento": True})
        with pytest.raises(ValueError, match="esta empresa exige o documento"):
            _pf(env, "Sem documento bloqueado")
        assert _pf(env, "Com documento", cpf="12345678909").cpf == "12345678909"


@pytest.mark.parametrize("ie, ok", [("", False), ("1", False), ("12", True), ("12345678901234", True), ("123456789012345", False),
                                    ("ISENTO", False)])
def test_deve_conferir_inscricao_estadual_do_contribuinte_quando_a_configuracao_esta_ligada(make_env, ie, ok):
    with make_env("A") as env:
        set_values(env, {"contatos.validar_inscricao_estadual": True})
        if ok:
            assert _pj(env, enquadramento_fiscal="contribuinte_icms", inscricao_estadual=ie).inscricao_estadual == ie
        else:
            with pytest.raises(ValueError, match="inscrição estadual conferida"):
                _pj(env, enquadramento_fiscal="contribuinte_icms", inscricao_estadual=ie)


def test_nao_deve_conferir_inscricao_estadual_quando_a_configuracao_esta_desligada(make_env):
    with make_env("A") as env:
        assert _pj(env, enquadramento_fiscal="contribuinte_icms").id


@pytest.mark.parametrize("campo, valor", [("dia_pagamento", 0), ("dia_pagamento", 32), ("dia_vencimento", -1), ("dia_vencimento", 99)])
def test_deve_recusar_dia_de_pagamento_ou_vencimento_fora_de_1_a_31(make_env, campo, valor):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="fica entre 1 e 31"):
            _pf(env, **{campo: valor})


@pytest.mark.parametrize("valor", [1, 15, 31, "28"])
def test_deve_aceitar_dia_de_pagamento_nos_limites(make_env, valor):
    with make_env("A") as env:
        assert _pf(env, dia_pagamento=valor).dia_pagamento == int(valor)


def test_deve_limpar_espacos_do_telefone_e_email_e_guardar_vazio_como_none(make_env):
    with make_env("A") as env:
        p = _pf(env, telefone="  (69) 99999-0000 ", email="   ")
        assert p.telefone == "(69) 99999-0000" and p.email is None


# ------------------------------------------------------------------ grades e contas
def test_deve_recusar_mais_referencias_comerciais_que_o_limite_da_ficha(make_env):
    with make_env("A") as env:
        grade = [("create", {"nome": f"Ref {i}"}) for i in range(4)]
        with pytest.raises(ValueError, match="até 3 referências comerciais"):
            _pf(env, referencias_comerciais_ids=grade)


def test_deve_aceitar_referencias_no_limite_e_contar_as_ja_gravadas(make_env):
    with make_env("A") as env:
        p = _pf(env, referencias_comerciais_ids=[("create", {"nome": f"Ref {i}"}) for i in range(3)])
        with pytest.raises(ValueError, match="até 3 referências comerciais"):
            p.write({"referencias_comerciais_ids": [("create", {"nome": "Mais uma"})]})


def test_deve_recusar_conta_de_recebimento_fora_do_grupo_do_cliente(make_env):
    with make_env("A") as env:
        receita = F.conta(env, "receita")
        with pytest.raises(ValueError, match="conta de recebimento precisa ser uma conta do grupo 1.1.02.001"):
            _pf(env, conta_recebimento_id=receita.id)


def test_deve_aceitar_conta_de_recebimento_do_grupo_e_recusar_conta_de_pagamento_trocada(make_env):
    with make_env("A") as env:
        receber = F.conta(env, "receber")
        pagar = env["fin.conta"].create({"codigo": "2.1.01.001.901", "nome": "Fornecedor QA", "tipo": "liability_payable"})
        p = _pf(env, conta_recebimento_id=receber.id, conta_pagamento_id=pagar.id)
        assert p.conta_recebimento_id == receber.id and p.conta_pagamento_id == pagar.id
        with pytest.raises(ValueError, match="conta de pagamento precisa ser uma conta do grupo 2.1.01.001"):
            _pf(env, "Outro", conta_pagamento_id=receber.id)


# ------------------------------------------------------------------ duplicidade e isolamento
def test_deve_recusar_documento_repetido_na_mesma_empresa(make_env):
    with make_env("A") as env:
        _pf(env, "Primeiro", cpf="12345678909")
        with pytest.raises(psycopg.errors.UniqueViolation):
            _pf(env, "Segundo", cpf="12345678909")


def test_deve_aceitar_o_mesmo_documento_em_empresas_diferentes(make_env, companies, conn):
    with make_env("A", allowed="AB") as env:
        a = _pf(env, "Cliente A", cpf="12345678909")
        env2 = type(env)(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]],
                         node_id=env.node_id, node_tag=env.node_tag)
        env2.apply_db_context()
        b = _pf(env2, "Cliente B", cpf="12345678909")
        assert a.id != b.id


def test_nao_deve_enxergar_cliente_de_outra_empresa(make_env, companies):
    with make_env("A") as env_a:
        p = _pf(env_a, "Só da A", cpf="98765432100")
        env_a.conn.execute("SELECT 1")
        from mooduo.orm import Environment

        env_b = Environment(env_a.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]],
                            node_id=env_a.node_id, node_tag=env_a.node_tag)
        env_b.apply_db_context()
        assert not env_b["core.parceiro"].browse([p.id])
        assert env_b["core.parceiro"].search(Filter.eq("cpf_cnpj", "98765432100")).ids == []
        assert C.buscar_pessoas(env_b, "Só da A").ids == []


# ------------------------------------------------------------------ cidade da pessoa
def test_deve_preencher_nome_e_uf_pela_cidade_escolhida_e_recusar_cidade_de_outro_estado(make_env):
    with make_env("A") as env:
        pv = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1100205"))
        p = _pf(env, "Cidadão", cidade_id=pv.id)
        assert p.cidade == "Porto Velho" and p.estado == "RO"
        assert p.cidade_uf == "Porto Velho/RO"
        with pytest.raises(ValueError, match="A cidade não é do estado selecionado"):
            _pf(env, "Errado", cidade_id=pv.id, estado="AC")


def test_deve_recusar_cidade_inexistente_na_pessoa(make_env):
    import uuid

    with make_env("A") as env:
        with pytest.raises(ValueError, match="Escolha uma cidade da lista"):
            _pf(env, "Fantasma", cidade_id=uuid.uuid4())


def test_deve_mostrar_cidade_uf_com_o_que_houver(make_env):
    with make_env("A") as env:
        assert _pf(env, "Só cidade", cidade="Manaus").cidade_uf == "Manaus"
        assert _pf(env, "Só uf", estado="AM").cidade_uf == "AM"
        assert _pf(env, "Nada").cidade_uf is None


def test_deve_preencher_municipio_e_ibge_da_empresa_pela_cidade(make_env):
    with make_env("A") as env:
        pv = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1100205"))
        emp = env["core.company"].browse([env.company_id])
        emp.write({"cidade_id": pv.id, "uf": "RO"})
        emp = env["core.company"].browse([env.company_id])
        assert emp.municipio == "Porto Velho" and emp.municipio_ibge == "1100205" and emp.uf == "RO"


# ------------------------------------------------------------------ campos calculados
def test_deve_calcular_credito_e_situacao_na_ficha(make_env):
    with make_env("A") as env:
        p = _pf(env, credito_autorizado=True, limite_credito=D("500"), duplicata_aberta=D("200"))
        assert p.credito_restante == D("300.00") and p.situacao_credito == "Liberado"
        p.write({"duplicata_vencida": D("10")})
        assert env["core.parceiro"].browse([p.id]).situacao_credito == "Com vencidos"


# ------------------------------------------------------------------ busca e consulta na venda
def test_deve_devolver_vazio_quando_a_busca_nao_tem_texto(make_env):
    with make_env("A") as env:
        _pf(env, "Alguém")
        assert C.buscar_pessoas(env, "").ids == [] and C.buscar_pessoas(env, "   ").ids == []
        assert C.buscar_pessoas(env, None).ids == []


def test_deve_buscar_por_nome_razao_fantasia_apelido_codigo_e_documento(make_env):
    with make_env("A") as env:
        pf = _pf(env, "Beltrano Silva", cpf="12345678909", apelido="Beltra")
        pj = _pj(env, "Comercial Zeta Ltda", cnpj="11222333000181", nome_fantasia="Zetão")
        assert pf.id in C.buscar_pessoas(env, "beltrano").ids
        assert pf.id in C.buscar_pessoas(env, "BELTRA").ids
        assert pj.id in C.buscar_pessoas(env, "zeta").ids and pj.id in C.buscar_pessoas(env, "zetão").ids
        assert pf.id in C.buscar_pessoas(env, "12345678909").ids
        assert pj.id in C.buscar_pessoas(env, "11222333000181").ids
        assert pf.id in C.buscar_pessoas(env, str(pf.codigo)).ids


def test_deve_respeitar_o_limite_da_busca_e_ordenar_por_nome(make_env):
    with make_env("A") as env:
        for i in range(5):
            _pf(env, f"Zz Busca {i}")
        achados = C.buscar_pessoas(env, "Zz Busca", limit=3)
        assert [r.nome for r in achados] == ["Zz Busca 0", "Zz Busca 1", "Zz Busca 2"]


def test_deve_montar_a_consulta_de_credito_da_venda(make_env):
    with make_env("A") as env:
        p = _pj(env, "Consulta Ltda", credito_autorizado=True, limite_credito=D("1000"), duplicata_aberta=D("250"),
                debito_cheque=D("100"), duplicata_vencida=D("40"), cheque_sem_saldo=D("5"), saldo_documento_credito=D("12"))
        d = C.consulta_registro(p)
        assert d["nome"] == "Consulta Ltda" and d["id"] == str(p.id)
        assert d["limite_credito"] == D("1000") and d["duplicata_em_aberto"] == D("250")
        assert d["debito_cheque_e_duplicata"] == D("350") and d["credito_restante"] == D("650")
        assert d["duplicata_vencida"] == D("40") and d["cheque_sem_saldo"] == D("5") and d["saldo_documento_credito"] == D("12")
        assert [x["codigo"] for x in C.consulta_venda(env, "Consulta Ltda")] == [p.codigo]
        assert C.consulta_venda(env, "") == []


def test_deve_zerar_credito_restante_da_consulta_quando_nao_autorizado_ou_estourado(make_env):
    with make_env("A") as env:
        sem = _pf(env, "Sem crédito", limite_credito=D("1000"))
        estourado = _pf(env, "Estourado", credito_autorizado=True, limite_credito=D("100"), duplicata_aberta=D("500"))
        assert C.consulta_registro(sem)["credito_restante"] == D("0")
        assert C.consulta_registro(estourado)["credito_restante"] == D("0")


def test_deve_montar_a_ficha_do_caixa_com_classe_e_valores_como_texto(make_env):
    with make_env("A") as env:
        classe = env["clientes.classe"].create({"nome": "Classe QA PDV"})
        p = _pf(env, "Caixa QA", cpf="12345678909", logradouro="Rua A", numero="10", bairro="Centro", cep="69900000",
                cidade="Rio Branco", estado="AC", credito_autorizado=True, limite_credito=D("300"),
                classe_cliente_id=classe.id, placa="ABC1D23", exigir_placa_venda=True,
                senha_venda_prazo="QA-SEGREDO-DESCARTAVEL")
        d = C.pdv_pessoa(env, p)
        assert d["nome"] == "Caixa QA" and d["documento"] == "12345678909" and d["classe"] == "Classe QA PDV"
        assert d["endereco"]["cidade"] == "Rio Branco" and d["limite_credito"] == "300.00" and d["credito_autorizado"] is True
        assert d["classe_cliente_id"] == str(classe.id) and d["tipo_preco"] == "varejo"
        assert d["placa"] == "ABC1D23" and d["exigir_placa_venda"] is True and d["solicitar_autorizacao_venda"] is False
        assert d["tem_senha_venda_prazo"] is True
        assert "senha_venda_prazo" not in d and "QA-SEGREDO-DESCARTAVEL" not in str(d)


def test_deve_montar_a_ficha_do_caixa_sem_classe_e_com_razao_social_da_pj(make_env):
    with make_env("A") as env:
        p = _pj(env, "Caixa PJ Ltda")
        d = C.pdv_pessoa(env, p)
        assert d["nome"] == "Caixa PJ Ltda" and d["classe"] is None and d["classe_cliente_id"] is None
        assert d["limite_credito"] is None and d["credito_autorizado"] is False and d["tipo_preco"] == "varejo"
        assert d["tem_senha_venda_prazo"] is False and "senha_venda_prazo" not in d


# ------------------------------------------------------------------ cadastros de apoio
def test_deve_exigir_nome_nas_tabelas_de_apoio(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError):
            env["clientes.classe"].create({"nome": None})
        with pytest.raises(ValueError):
            env["clientes.grupo"].create({})


def test_deve_recusar_nome_repetido_na_classe_fiscal_e_grupo(make_env):
    with make_env("A") as env:
        env["clientes.classe_fiscal"].create({"nome": "Classe Fiscal QA"})
        with pytest.raises(psycopg.errors.UniqueViolation):
            env["clientes.classe_fiscal"].create({"nome": "Classe Fiscal QA"})


def test_deve_ligar_clientes_a_classe_e_listar_na_classe(make_env):
    with make_env("A") as env:
        classe = env["clientes.classe"].create({"nome": "Classe QA lista"})
        p = _pf(env, "Na classe", classe_cliente_id=classe.id)
        assert p.id in list(env["clientes.classe"].browse([classe.id]).clientes_ids)


# ------------------------------------------------------------------ avulso
@pytest.mark.parametrize("doc, ok", [("123.456.789-09", True), ("11.222.333/0001-81", True), ("123", False), ("123456789012", False),
                                     ("", True), (None, True)])
def test_deve_aceitar_documento_de_avulso_com_11_ou_14_digitos(make_env, doc, ok):
    with make_env("A") as env:
        if ok:
            a = env["clientes.avulso"].create({"nome": "Avulso QA", "documento": doc})
            assert a.documento in (None, "12345678909", "11222333000181")
        else:
            with pytest.raises(ValueError, match="CPF precisa ter 11 números e CNPJ 14"):
                env["clientes.avulso"].create({"nome": "Avulso QA", "documento": doc})


def test_deve_exigir_nome_no_avulso_e_aceitar_placa_e_km_no_posto(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Preencha o nome de quem está no cupom"):
            env["clientes.avulso"].create({"nome": "   "})
        a = env["clientes.avulso"].create({"nome": "Frentista QA", "contexto": "posto", "placa": "XYZ9K88",
                                           "quilometragem": 120500})
        assert a.contexto == "posto" and a.placa == "XYZ9K88" and a.quilometragem == 120500
        with pytest.raises(ValueError, match="Preencha o nome"):
            a.write({"nome": ""})


def test_deve_usar_contexto_cupom_por_padrao_no_avulso(make_env):
    with make_env("A") as env:
        assert env["clientes.avulso"].create({"nome": "Cupom QA"}).contexto == "cupom"


# ------------------------------------------------------------------ localidades (país, estado, cidade)
def test_deve_recusar_pais_sem_nome_ou_com_sigla_diferente_de_2_letras(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Preencha o nome do país"):
            env["clientes.pais"].create({"nome": "  ", "codigo": "XX"})
        for sigla in ("X", "XYZ", ""):
            with pytest.raises(ValueError, match="sigla do país tem 2 letras"):
                env["clientes.pais"].create({"nome": "País QA", "codigo": sigla})


def test_deve_gravar_sigla_do_pais_em_maiusculas_e_codigo_ibge_so_com_digitos(make_env):
    with make_env("A") as env:
        p = env["clientes.pais"].create({"nome": "País QA", "codigo": " qz ", "codigo_ibge": "1-0.5 8"})
        assert p.codigo == "QZ" and p.codigo_ibge == "1058" and p.company_id is None


def test_deve_validar_estado_sem_nome_sigla_ou_pais(make_env):
    with make_env("A") as env:
        pais = env["clientes.pais"].search(Filter.eq("codigo", "BR"))
        with pytest.raises(ValueError, match="Preencha o nome do estado"):
            env["clientes.estado"].create({"nome": "", "codigo": "ZZ", "pais_id": pais.id})
        with pytest.raises(ValueError, match="Preencha a sigla do estado"):
            env["clientes.estado"].create({"nome": "Zzz", "codigo": " ", "pais_id": pais.id})
        with pytest.raises(ValueError, match="Escolha o país do estado"):
            env["clientes.estado"].create({"nome": "Zzz", "codigo": "ZZ"})


def test_deve_gravar_estado_com_aliquotas_decimais_e_recusar_valor_fora_de_0_a_100(make_env):
    with make_env("A") as env:
        pais = env["clientes.pais"].search(Filter.eq("codigo", "BR"))
        e = env["clientes.estado"].create({"nome": "Estado QA", "codigo": "qa", "pais_id": pais.id,
                                           "aliquota_interna": "17,5", "aliquota_interestadual": "12%",
                                           "codigo_ibge": "9 9"})
        assert e.codigo == "QA" and e.aliquota_interna == D("17.50") and e.aliquota_interestadual == D("12.00")
        assert e.codigo_ibge == "99"
        with pytest.raises(ValueError, match="A alíquota interna vai de 0 a 100"):
            e.write({"aliquota_interna": "101"})
        with pytest.raises(ValueError, match="A alíquota interestadual é um percentual"):
            e.write({"aliquota_interestadual": "doze"})


def test_deve_recusar_estado_repetido_no_mesmo_pais(make_env):
    with make_env("A") as env:
        pais = env["clientes.pais"].search(Filter.eq("codigo", "BR"))
        with pytest.raises(psycopg.errors.UniqueViolation):
            env["clientes.estado"].create({"nome": "Rondônia 2", "codigo": "RO", "pais_id": pais.id})


def test_deve_validar_cidade_sem_nome_ibge_ou_estado(make_env):
    with make_env("A") as env:
        ro = env["clientes.estado"].search(Filter.eq("codigo", "RO"), limit=1)
        with pytest.raises(ValueError, match="Preencha o nome da cidade"):
            env["clientes.cidade"].create({"nome": " ", "codigo_ibge": "9999990", "estado_id": ro.id})
        with pytest.raises(ValueError, match="Preencha o código IBGE da cidade"):
            env["clientes.cidade"].create({"nome": "Cidade QA", "codigo_ibge": "abc", "estado_id": ro.id})
        with pytest.raises(ValueError, match="Escolha o estado da cidade"):
            env["clientes.cidade"].create({"nome": "Cidade QA", "codigo_ibge": "9999990"})


def test_deve_preencher_o_pais_da_cidade_pelo_estado_e_recusar_ibge_repetido(make_env):
    with make_env("A") as env:
        ro = env["clientes.estado"].search(Filter.eq("codigo", "RO"), limit=1)
        c = env["clientes.cidade"].create({"nome": "Cidade QA", "codigo_ibge": "99.99.991", "estado_id": ro.id})
        assert c.codigo_ibge == "9999991" and c.pais_id == ro.pais_id
        with pytest.raises(psycopg.errors.UniqueViolation):
            env["clientes.cidade"].create({"nome": "Outra", "codigo_ibge": "9999991", "estado_id": ro.id})


def test_deve_listar_cidades_da_uf_e_devolver_vazio_sem_sigla_valida(make_env):
    from mooduo.addons.mooduo_clientes.localidades import cidades_da_uf

    with make_env("A") as env:
        ro = cidades_da_uf(env, "ro")
        assert any(nome == "Porto Velho" and ibge == "1100205" for _id, nome, ibge in ro)
        assert [n for _i, n, _c in ro] == sorted(n for _i, n, _c in ro)
        assert cidades_da_uf(env, "") == [] and cidades_da_uf(env, "R") == [] and cidades_da_uf(env, "ZZ") == []


# ------------------------------------------------------------------ alíquotas de ICMS por estado
def test_deve_preencher_so_o_estado_que_esta_sem_aliquota_e_preservar_ajuste_manual(make_env):
    with make_env("A") as env:
        # Arrange: SP sem nada, RO ajustado à mão, AC sem a interestadual
        E = env["clientes.estado"]
        sp, ro, ac = (E.search(Filter.eq("codigo", u), limit=1) for u in ("SP", "RO", "AC"))
        env.conn.execute("UPDATE clientes_estado SET aliquota_interna = NULL, aliquota_interestadual = NULL WHERE id = %s", (sp.id,))
        env.conn.execute("UPDATE clientes_estado SET aliquota_interna = 21, aliquota_interestadual = 9 WHERE id = %s", (ro.id,))
        env.conn.execute("UPDATE clientes_estado SET aliquota_interna = 19, aliquota_interestadual = NULL WHERE id = %s", (ac.id,))
        # Act
        n = AL.aplicar(env)
        # Assert
        assert n >= 2
        sp, ro, ac = (E.browse([x.id]) for x in (sp, ro, ac))
        assert (sp.aliquota_interna, sp.aliquota_interestadual) == (D("18"), D("7"))
        assert (ro.aliquota_interna, ro.aliquota_interestadual) == (D("21"), D("9"))
        assert (ac.aliquota_interna, ac.aliquota_interestadual) == (D("19"), D("12"))
        assert AL.aplicar(env) == 0                            # segunda vez: nada a fazer


def test_deve_cobrir_os_27_estados_na_tabela_de_aliquotas():
    assert len(AL.ALIQUOTAS) == 27
    assert all(0 < i < 100 and e in (7, 12) for i, e in AL.ALIQUOTAS.values())
    assert AL.ALIQUOTAS["MG"][1] == 7 and AL.ALIQUOTAS["ES"][1] == 12 and AL.ALIQUOTAS["BA"][0] == 20.5
