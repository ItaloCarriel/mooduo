"""Erro 304: a tela da devolução manda campos de frete vazios ('') e o banco recusava '' em coluna numérica."""

from __future__ import annotations

from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import nfe_devolucao as ND
from tests.test_devolucao_modulos import _linha, _venda

# exatamente o que o formulário da devolução envia quando o frete fica "sem frete" (modFrete 9)
FORM_VAZIO = {
    "frete_modalidade": "9", "transportadora_id": None, "frete_veiculo_id": None, "frete_placa": "",
    "frete_uf": "", "frete_rntc": "", "vol_quantidade": "1", "vol_especie": "", "vol_marca": "",
    "vol_numeracao": "", "peso_liquido": "", "peso_bruto": "",
}


def test_devolucao_com_campos_de_frete_vazios_lanca_sem_erro_de_banco(make_env):
    with make_env("A") as env:
        fat, _prod, _cli = _venda(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "1"}, "Produto com defeito", frete=dict(FORM_VAZIO))
        assert dev.estado == "lancado" and dev.frete_modalidade == "9"
        assert dev.frete_uf is None and dev.frete_placa is None and dev.vol_especie is None
        assert dev.vol_quantidade == 1
        assert dev.peso_liquido is None or isinstance(dev.peso_liquido, D)
        assert dev.peso_bruto is None or isinstance(dev.peso_bruto, D)


def test_validar_frete_normaliza_vazios_fora_do_transporte():
    f = ND.validar_frete(dict(FORM_VAZIO))
    assert f["peso_liquido"] is None and f["peso_bruto"] is None
    assert f["frete_uf"] is None and f["vol_especie"] is None
    assert f["vol_quantidade"] == 1
    f = ND.validar_frete({**FORM_VAZIO, "vol_quantidade": "", "peso_liquido": "1,5", "peso_bruto": "2"})
    assert f["vol_quantidade"] is None and f["peso_liquido"] == D("1.500") and f["peso_bruto"] == D("2.000")


def test_orm_grava_texto_vazio_como_nulo_em_campo_numerico_inteiro_e_relacao(make_env):
    with make_env("A") as env:
        fat, _prod, _cli = _venda(env)
        mov = env["fin.movimento"].browse([fat.id])
        mov.write({"peso_bruto": "", "vol_quantidade": "", "transportadora_id": ""})
        mov = env["fin.movimento"].browse([fat.id])
        assert mov.peso_bruto is None and mov.vol_quantidade is None and mov.transportadora_id is None
