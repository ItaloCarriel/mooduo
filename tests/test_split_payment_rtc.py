"""Prova pura de conferência, sem PSP, banco, credenciais ou emissão real."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest

from mooduo.integrations.split_payment_rtc import (
    EstadoConferencia,
    EstornoEvidencia,
    EvidenciaInvalida,
    LiquidacaoEvidencia,
    ReferenciaPagamento,
    conferir,
)

AGORA = datetime(2027, 3, 2, 12, tzinfo=timezone.utc)


def referencia():
    return ReferenciaPagamento(UUID(int=1), UUID(int=2), "pagamento-sintetico", "psp-ficticio",
                              UUID(int=3), 10_000)


def liquidacao(ref, *, valor=5_000, id="parcela-1", sha="a" * 64):
    return LiquidacaoEvidencia(ref, id, AGORA, sha, valor, 10, 250, 100, valor - 360)


def test_sem_evidencia_nao_inventa_segregacao():
    res = conferir(referencia())
    assert res.estado is EstadoConferencia.AGUARDANDO_EVIDENCIA
    assert res.bruto_pendente_centavos == 10_000
    assert res.eventos_liquidacao == ()
    # Zero agregado sem eventos não afirma retenção zero, estado ainda aguarda.
    assert res.ibs_segregado_centavos == res.cbs_segregada_centavos == 0


def test_parcelas_explicitas_sem_rateio_arbitrario_e_replay():
    ref = referencia()
    p1 = liquidacao(ref, valor=4_000)
    p2 = replace(liquidacao(ref, valor=6_000, id="parcela-2", sha="b" * 64),
                 ibs_segregado_centavos=12, cbs_segregada_centavos=0,
                 liquido_centavos=5_888)
    parcial = conferir(ref, (p1, p1))
    assert parcial.estado is EstadoConferencia.PARCIAL
    assert parcial.bruto_pendente_centavos == 6_000
    total = conferir(ref, (p2, p1, p2))
    assert total.estado is EstadoConferencia.VALORES_CONFERIDOS
    assert total.liquido_centavos == 9_528
    assert (total.ibs_segregado_centavos, total.cbs_segregada_centavos, total.tarifa_centavos) == (22, 250, 200)
    assert total.eventos_liquidacao == ("parcela-1", "parcela-2")
    assert total == conferir(ref, (p1, p2))


@pytest.mark.parametrize("alteracao", [
    {"empresa_id": UUID(int=9)}, {"documento_id": UUID(int=9)},
    {"conta_psp_id": UUID(int=9)}, {"pagamento_id": "outro"},
    {"provedor": "outro"}, {"bruto_centavos": 20_000},
])
def test_nao_mistura_conta_empresa_documento_ou_pagamento(alteracao):
    ref = referencia()
    with pytest.raises(EvidenciaInvalida):
        conferir(ref, (liquidacao(replace(ref, **alteracao)),))


@pytest.mark.parametrize("alteracao", [
    {"bruto_centavos": 5001}, {"ibs_segregado_centavos": -1},
    {"cbs_segregada_centavos": True}, {"tarifa_centavos": 1.5},
    {"liquido_centavos": 0}, {"sha256": "sem-hash"},
    {"ocorrido_em": datetime(2027, 3, 2)}, {"evento_id": "https://url-indevida"},
])
def test_evidencia_inconsistente_rejeitada(alteracao):
    with pytest.raises(EvidenciaInvalida):
        replace(liquidacao(referencia()), **alteracao)


def test_recusa_replay_conflitante_e_soma_superior_ao_esperado():
    ref = referencia()
    p1 = liquidacao(ref, valor=6_000)
    with pytest.raises(EvidenciaInvalida, match="Colisão"):
        conferir(ref, (p1, replace(p1, sha256="b" * 64)))
    with pytest.raises(EvidenciaInvalida, match="somam mais"):
        conferir(ref, (p1, liquidacao(ref, id="p2", valor=6_000)))


def test_estorno_nao_e_pagamento_a_menor_nem_reversao_fiscal_automatica():
    ref = referencia()
    p1 = liquidacao(ref, valor=10_000)
    estorno = EstornoEvidencia(ref, "estorno-1", p1.evento_id, AGORA + timedelta(days=1), "c" * 64)
    res = conferir(ref, (p1,), (estorno, estorno))
    assert res.estado is EstadoConferencia.REVISAO_ESTORNO
    assert res.ibs_segregado_centavos == 10
    assert res.cbs_segregada_centavos == 250
    assert res.eventos_estorno == ("estorno-1",)
    with pytest.raises(EvidenciaInvalida):
        conferir(ref, (), (estorno,))
    with pytest.raises(EvidenciaInvalida):
        conferir(ref, (p1,), (replace(estorno, referencia=replace(ref, empresa_id=UUID(int=8))),))
    with pytest.raises(EvidenciaInvalida):
        conferir(ref, (p1,), (replace(estorno, ocorrido_em=AGORA - timedelta(seconds=1)),))
    with pytest.raises(EvidenciaInvalida):
        conferir(ref, (p1,), (replace(estorno, evento_id=p1.evento_id),))
    with pytest.raises(EvidenciaInvalida):
        conferir(ref, (p1,), (estorno, replace(estorno, sha256="d" * 64)))
