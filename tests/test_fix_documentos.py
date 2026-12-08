"""Dígito verificador de CPF, CNPJ e GTIN ao salvar (clientes, fornecedores, empresa e código de barras do produto)."""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_core import models as core  # noqa: I001  (registra core.parceiro antes dos clientes)
from mooduo.addons.mooduo_clientes import models as CM
from mooduo.addons.mooduo_core.documentos import cnpj_valido, cpf_valido, gtin_valido

CPF_OK = "52998224725"
CPF_RUIM = "52998224726"
CNPJ_OK = "11222333000181"
CNPJ_RUIM = "11222333000182"
EAN_OK = "7891000100103"
EAN_RUIM = "7891000100104"


def test_cpf_com_e_sem_mascara_e_sequencia_repetida():
    assert cpf_valido(CPF_OK) and cpf_valido("529.982.247-25")
    assert not cpf_valido(CPF_RUIM) and not cpf_valido("11111111111") and not cpf_valido("123") and not cpf_valido("")


def test_cnpj_igual_ao_do_cadastro_da_empresa():
    assert cnpj_valido(CNPJ_OK) and not cnpj_valido(CNPJ_RUIM) and not cnpj_valido("11111111111111")
    for v in (CNPJ_OK, CNPJ_RUIM, "123", "11.222.333/0001-81"):
        assert cnpj_valido(v) == core.cnpj_valido(v)


@pytest.mark.parametrize("codigo,esperado", [
    (EAN_OK, True), (EAN_RUIM, False),                       # EAN-13
    ("96385074", True), ("96385075", False),                 # GTIN-8
    ("036000291452", True), ("036000291453", False),         # UPC-A (12)
    ("00036000291452", True),                                # GTIN-14 (o UPC-A com zeros)
    ("123", False), ("78910001001031", False), ("789100010010", False),     # tamanhos fora de 8/12/13/14
    ("SEM GTIN", False), ("78910001001O3", False), ("", False), (None, False),
])
def test_gtin(codigo, esperado):
    assert gtin_valido(codigo) is esperado


# ------------------------------------------------------------------ clientes e fornecedores
def _cliente(env, **kw):
    return env["core.parceiro"].create({"nome": f"Pessoa {uuid.uuid4().hex[:6]}", **kw})


def _cpf_novo() -> tuple[str, str]:
    """(CPF certo, CPF com o último dígito errado) que ainda não existem no banco de testes."""
    base = [int(c) for c in str(uuid.uuid4().int)[:9]]
    for _ in (0, 1):
        soma = sum(d * p for d, p in zip(base, range(len(base) + 1, 1, -1)))
        base.append((soma * 10) % 11 % 10)
    certo = "".join(map(str, base))
    return certo, certo[:-1] + str((int(certo[-1]) + 1) % 10)


def test_cliente_com_cpf_errado_e_recusado_e_certo_grava(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="CPF inválido"):
            _cliente(env, tipo_pessoa="fisica", cpf=CPF_RUIM)
        with pytest.raises(ValueError, match="CPF/CNPJ inválido"):
            _cliente(env, cpf_cnpj=CPF_RUIM)
        certo, _ruim = _cpf_novo()
        mascara = f"{certo[:3]}.{certo[3:6]}.{certo[6:9]}-{certo[9:]}"
        c = _cliente(env, tipo_pessoa="fisica", cpf=mascara)
        assert c.cpf_cnpj == certo and cpf_valido(certo)


def test_fornecedor_com_cnpj_errado_e_recusado_e_certo_grava(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="CNPJ inválido"):
            _cliente(env, tipo_pessoa="juridica", cnpj=CNPJ_RUIM, razao_social="Forn", eh_fornecedor=True)
        f = _cliente(env, tipo_pessoa="juridica", cnpj="11.222.333/0001-81", razao_social="Forn", eh_fornecedor=True)
        assert f.cpf_cnpj == CNPJ_OK


def test_documento_em_branco_e_consumidor_final_do_caixa_passam(make_env):
    with make_env("A") as env:
        assert _cliente(env).id
        assert _cliente(env, tipo_pessoa="fisica", cpf_cnpj="00000000000").cpf_cnpj == "00000000000"


def test_tamanho_errado_continua_com_a_mensagem_de_tamanho(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="11 números"):
            _cliente(env, cpf_cnpj="1234567")


def test_cadastro_antigo_com_documento_ruim_nao_e_mexido_e_so_a_mudanca_e_conferida(make_env):
    with make_env("A") as env:
        certo, ruim = _cpf_novo()
        token = CM.AUTOMATICO.set(True)                          # simula o dado que já estava no banco (sem conferência)
        try:
            antigo = _cliente(env, tipo_pessoa="fisica", cpf=ruim)
        finally:
            CM.AUTOMATICO.reset(token)
        assert antigo.cpf == ruim
        antigo.write({"nome": "Nome novo", "telefone": "9233334444"})            # outros campos: grava
        antigo.write({"cpf": ruim, "nome": "Outro nome"})                        # o mesmo CPF digitado igual: não conta
        assert antigo.nome == "Outro nome" and antigo.cpf == ruim
        with pytest.raises(ValueError, match="CPF inválido"):
            antigo.write({"cpf": ruim[:-1] + str((int(ruim[-1]) + 2) % 10)})     # CPF novo e errado: recusa
        antigo.write({"cpf": certo})                                             # corrigir vale
        assert antigo.cpf == certo


def test_fornecedor_da_nfe_importada_nao_trava_pelo_documento_da_nota(make_env):
    with make_env("A") as env:
        token = CM.DOCUMENTO_DE_FONTE_FISCAL.set(True)
        try:
            f = _cliente(env, tipo_pessoa="juridica", cnpj=CNPJ_RUIM, razao_social="Forn da nota", eh_fornecedor=True)
        finally:
            CM.DOCUMENTO_DE_FONTE_FISCAL.reset(token)
        assert f.cnpj == CNPJ_RUIM
        with pytest.raises(ValueError, match="CNPJ inválido"):                   # fora da importação, a regra volta
            _cliente(env, tipo_pessoa="juridica", cnpj=CNPJ_RUIM, razao_social="Forn à mão")


# ------------------------------------------------------------------ código de barras do produto
def _produto(env, **kw):
    return env["core.produto"].create({"sku": f"G{uuid.uuid4().hex[:8].upper()}", "nome": "Produto GTIN", **kw})


def test_produto_com_gtin_errado_e_recusado_e_certo_ou_vazio_grava(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Código de barras inválido"):
            _produto(env, gtin=EAN_RUIM)
        with pytest.raises(ValueError, match="Código de barras inválido"):
            _produto(env, gtin="123")
        assert _produto(env, gtin=EAN_OK).gtin == EAN_OK
        assert _produto(env, gtin="7891.234.567.895").gtin == "7891234567895"
        assert _produto(env, gtin="  ").gtin is None
        assert _produto(env).gtin is None


def test_produto_marcado_nao_valida_gtin_aceita_qualquer_codigo(make_env):
    with make_env("A") as env:
        p = _produto(env, gtin="COD-INTERNO-1", nao_valida_gtin=True)
        assert p.gtin == "COD-INTERNO-1"


def test_produto_antigo_com_gtin_ruim_nao_e_mexido_e_so_a_mudanca_e_conferida(make_env):
    with make_env("A") as env:
        p = _produto(env, gtin="123", nao_valida_gtin=True)                      # dado antigo, gravado sem conferência
        p.write({"nao_valida_gtin": False})
        p.write({"nome": "Renomeado", "gtin": "123"})                            # gtin igual: não conta
        assert p.nome == "Renomeado" and p.gtin == "123"
        with pytest.raises(ValueError, match="Código de barras inválido"):
            p.write({"gtin": EAN_RUIM})
        p.write({"gtin": EAN_OK})
        assert p.gtin == EAN_OK
