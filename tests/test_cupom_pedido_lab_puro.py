from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from mooduo.orm.cupom_pedido_lab import origem_servico, validar_criacao, validar_mutacao


def test_snapshot_nao_pode_nascer_junto_ao_pedido():
    validar_criacao({"cupom_codigo": None, "cupom_desconto_valor": 0})
    for vals in ({"cupom_codigo": "TESTE"}, {"cupom_desconto_valor": D("1")}):
        with pytest.raises(PermissionError):
            validar_criacao(vals)


def test_origem_exata_e_sem_reuso():
    env = SimpleNamespace(company_id="A")
    rec = SimpleNamespace(_name="venda.pedido", ids=["p1"], company_id="A", env=env)
    antigo = {"company_id":"A", "cupom_codigo":None, "cupom_desconto_valor":None, "estado":"rascunho"}
    vals = {"cupom_codigo":"CUPOM", "cupom_desconto_valor":D("15.00")}
    with pytest.raises(PermissionError):
        validar_mutacao(rec, vals, antigo, "write", "alterado")
    with origem_servico(rec, vals):
        validar_mutacao(rec, {"cupom_codigo":"CUPOM", "cupom_desconto_valor":D("15")}, antigo, "write", "alterado")
        for alterado in ({**vals,"ref":"outro"}, {**vals,"cupom_desconto_valor":D("16")}):
            with pytest.raises(PermissionError):
                validar_mutacao(rec, alterado, antigo, "write", "alterado")
        with pytest.raises(PermissionError):
            validar_mutacao(rec, vals, {**antigo,"estado":"confirmado"}, "write", "alterado")
        with pytest.raises(PermissionError):
            validar_mutacao(SimpleNamespace(env=env, ids=["p2"]), vals, antigo, "write", "alterado")
        with pytest.raises(PermissionError):
            with origem_servico(rec, vals):
                pytest.fail("escopo aninhado")
    with pytest.raises(PermissionError):
        validar_mutacao(rec, vals, antigo, "write", "alterado")
    validar_mutacao(rec, vals, {**antigo,**vals}, "write", "alterado")
    with pytest.raises(PermissionError):
        validar_mutacao(rec, {"company_id":"B"}, {**antigo,**vals}, "write", "alterado")
