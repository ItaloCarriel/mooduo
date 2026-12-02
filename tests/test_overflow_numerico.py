"""Número grande demais para a coluna (log 653, auditoria SM-47).

Antes: margem de varejo 99999999 no cadastro de produto chegava ao banco, o PostgreSQL recusava com
NumericValueOutOfRange (numeric(9,4)) e a tela mostrava "Não foi possível salvar" (erro inesperado).
Agora o ORM confere cada campo numérico contra a precisão da coluna e recusa com mensagem clara.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from psycopg import errors as pgerr

from mooduo.orm import fields as F


# --------------------------------------------------------------------------- campo (sem banco)
def _campo(cls, nome="Margem de varejo (%)", **kw):
    f = cls(nome, **kw)
    f.name = "x"
    return f


@pytest.mark.parametrize("valor", ["99999999", D("100000"), D("99999.99995"), "-100000", 1e9])
def test_percentual_9_4_recusa_valor_que_nao_cabe(valor):
    f = _campo(F.Numeric, digits=(9, 4))
    with pytest.raises(ValueError, match=r"Margem de varejo \(%\): valor grande demais \(máximo 99\.999,9999\)"):
        f.check_range(valor)


@pytest.mark.parametrize("valor", ["99999.9999", D("-99999.9999"), D("150"), "0", None, "", D("99999.99994")])
def test_percentual_9_4_aceita_valor_que_cabe(valor):
    _campo(F.Numeric, digits=(9, 4)).check_range(valor)


def test_monetario_usa_14_2_e_formata_o_maximo():
    f = _campo(F.Monetary, "Preço de varejo")
    f.check_range(D("999999999999.99"))
    with pytest.raises(ValueError, match=r"Preço de varejo: valor grande demais \(máximo 999\.999\.999\.999,99\)"):
        f.check_range(D("1000000000000"))


def test_numeric_sem_precisao_e_texto_invalido_nao_sao_conferidos():
    _campo(F.Numeric).check_range(D("1e30"))                 # numeric sem limite
    _campo(F.Numeric, digits=(9, 4)).check_range("abc")     # formato fica para o convert/banco


def test_inteiro_fora_do_bigint():
    f = _campo(F.Integer, "Quantidade")
    f.check_range(2**63 - 1)
    with pytest.raises(ValueError, match="Quantidade: número grande demais"):
        f.check_range(str(2**63))


def test_estouro_que_chega_ao_banco_vira_mensagem_amigavel():
    from mooduo.web.app import MENSAGENS_GENERICAS, _friendly_error

    msg = _friendly_error(pgerr.NumericValueOutOfRange("numeric field overflow"))
    assert msg and "grande demais" in msg and msg in MENSAGENS_GENERICAS


# --------------------------------------------------------------------------- ORM
def test_orm_recusa_margem_absurda_na_criacao_e_na_alteracao(make_env):
    with make_env("A") as env:
        P = env["core.produto"]
        with pytest.raises(ValueError, match=r"Margem de varejo \(%\): valor grande demais"):
            P.create({"sku": "OVF-1", "nome": "Margem absurda", "margem_varejo": D("99999999")})
        p = P.create({"sku": "OVF-2", "nome": "Margem ok", "margem_varejo": D("150")})
        with pytest.raises(ValueError, match="grande demais"):
            p.write({"margem_varejo": "99999999"})


def test_orm_recusa_preco_calculado_que_nao_cabe(make_env):
    """Margem válida, mas o preço calculado (custo × margem) estoura o numeric(14,2): mensagem clara, não erro 500."""
    with make_env("A") as env:
        with pytest.raises(ValueError, match="grande demais"):
            env["core.produto"].create({"sku": "OVF-3", "nome": "Preço estourado",
                                        "valor_compra": D("9000000000"), "margem_varejo": D("99999")})


# --------------------------------------------------------------------------- tela (o caso do log 653)
def test_tela_de_produto_mostra_validacao_em_vez_de_erro_inesperado():
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "ana", "senha": "mooduo"})
        r = c.post("/produtos", data={"sku": "SM47-M", "nome": "SM47 margem", "modo": "edit",
                                      "margem_varejo": "99999999"})
        assert r.status_code == 200
        assert "Não foi possível salvar" not in r.text
        assert "valor grande demais" in r.text and "99.999,9999" in r.text
        r = c.post("/produtos", data={"sku": "SM47-M", "nome": "SM47 margem", "margem_varejo": "150"})
        assert "salvo" in r.text
        pid = str(r.url).split("?")[0].rsplit("/", 1)[-1]
        r = c.post(f"/produtos/{pid}", data={"sku": "SM47-M", "nome": "SM47 margem", "margem_varejo": "99999999"})
        assert "Não foi possível salvar" not in r.text and "valor grande demais" in r.text


def test_precisao_do_banco_vale_mais_que_a_do_campo():
    f = _campo(F.Numeric, "Preço de varejo")                 # declarado sem precisão (como core.produto.preco_base)
    f.check_range(D("1e13"))
    with pytest.raises(ValueError, match=r"máximo 999\.999\.999\.999,99"):
        f.check_range(D("1e13"), (14, 2))                    # o banco diz numeric(14,2)
    with pytest.raises(ValueError, match="número grande demais"):
        _campo(F.Integer, "Dias").check_range(2**31, 32)     # coluna integer


def test_orm_le_a_precisao_real_das_colunas(make_env):
    with make_env("A") as env:
        cols = env["core.produto"]._colunas_numericas()
        assert cols["preco_base"] == (14, 2) and cols["margem_varejo"] == (9, 4)
