"""Fronteira da revisão inerte: nenhuma sessão de produção é aceita."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.ddl_intencao import IntencaoErro
from mooduo.ddl_recibo_lab import ReciboLab, criar_recibos_lab, registrar_recibo_lab


@pytest.mark.parametrize("banco,dono,erp", [
    ("mooduo", "mooduo_dono", "mooduo_erp"),
    ("mooduo_test_papeis_123", "mooduo_test_papeis_123_dono", "mooduo_test_papeis_123_erp"),
    ("mooduo_test_papeis_"+"a"*16, "outro", "mooduo_test_papeis_"+"a"*16+"_erp"),
    ("mooduo_test_papeis_"+"a"*16, "mooduo_test_papeis_"+"a"*16+"_dono", "outro"),
])
def test_estrutura_restrita_ao_lab_antes_de_qualquer_query(banco, dono, erp):
    with pytest.raises(IntencaoErro, match="laboratório"):
        criar_recibos_lab(None, banco=banco, dono=dono, erp=erp)
    with pytest.raises(IntencaoErro, match="laboratório"):
        registrar_recibo_lab(None, {}, plano_aprovado=b"", assinatura=b"", chave_operador=None,
                             banco=banco, dono=dono, erp=erp, instancia=uuid4(), ator=uuid4(),
                             release="a"*64, addons_path=None, operacoes=frozenset(),
                             nativos_permitidos=frozenset())


def test_recibo_exige_conexao_ociosa_e_nunca_afirma_execucao():
    banco = "mooduo_test_papeis_"+"a"*16
    with pytest.raises(IntencaoErro, match="ociosa"):
        criar_recibos_lab(SimpleNamespace(autocommit=False), banco=banco,
                          dono=banco+"_dono", erp=banco+"_erp")
    assert not ReciboLab(uuid4(), "a"*64, "registrado").executavel
