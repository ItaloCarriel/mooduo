import pytest

from mooduo.addons.mooduo_ponto.apuracao_store import motivos_dos_ajustes
from mooduo.orm import DomainError


def test_justificativa_referenciada_sem_alterar_a_entrada():
    dados = {"rev-a": "  Batida duplicada  ", "rev-b": "Esquecimento confirmado"}
    assert motivos_dos_ajustes(iter(dados), dados) == {
        "rev-a": "Batida duplicada", "rev-b": "Esquecimento confirmado",
    }
    assert dados["rev-a"].startswith("  ")
    assert motivos_dos_ajustes((), None) == {}


@pytest.mark.parametrize("motivos", [
    None, {}, {"referencia": " "}, {"referencia": 1}, {"referencia": "x" * 501},
    {"referencia": "Válido", "outra": "Ajuste diferente"}, {"outra": "Ajuste diferente"},
])
def test_ajuste_sem_justificativa_exata_e_recusado(motivos):
    with pytest.raises(DomainError):
        motivos_dos_ajustes(("referencia",), motivos)
