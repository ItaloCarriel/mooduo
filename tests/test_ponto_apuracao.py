from datetime import date, datetime, timedelta, timezone

import pytest

from mooduo.addons.mooduo_ponto.apuracao import (
    DesconsideracaoAprovada,
    EscalaEfetiva,
    InclusaoAprovada,
    Intervalo,
    Original,
    apurar_dia,
)

DIA = date(2026, 12, 17)


def hora(h: int) -> datetime:
    return datetime(2026, 12, 17 + h // 24, h % 24, tzinfo=timezone(timedelta(hours=-4)))


RECORTE = Intervalo(hora(0), hora(24))
ESCALA = EscalaEfetiva(DIA, (Intervalo(hora(8), hora(12)), Intervalo(hora(13), hora(17))))


def apurar(escala=ESCALA, agora=None, **kw):
    return apurar_dia(dia=DIA, recorte=RECORTE, escala=escala, agora=agora or hora(25), **kw)


@pytest.mark.parametrize(("escala", "kw", "estado", "previstas"), [
    (None, {}, "sem_escala", None),
    (ESCALA, {}, "sem_marcacoes", timedelta(hours=8)),
    (ESCALA, {"agora": hora(12)}, "em_aberto", timedelta(hours=8)),
    (EscalaEfetiva(DIA, ()), {}, "folga", timedelta()),
    (ESCALA, {"ausencia_integral_aprovada": True}, "ausencia_justificada", timedelta(hours=8)),
])
def test_sem_marcacoes_nao_vira_falta(escala, kw, estado, previstas):
    r = apurar(escala, **kw)
    assert (r.estado, r.previstas, r.trabalhadas) == (estado, previstas, None)


@pytest.mark.parametrize("batidas", [
    (Original(1, hora(8), None), Original(2, hora(17), "saida")),
    (Original(1, hora(8), "entrada"),),
    (Original(1, hora(8), "entrada"), Original(2, hora(8), "saida")),
    (Original(1, hora(8), "entrada"), Original(2, hora(12), "entrada")),
])
def test_nao_inventa_tipo_ou_horas(batidas):
    r = apurar(originais=batidas)
    assert (r.estado, r.trabalhadas) == ("inconsistente", None)


def test_ajustes_tem_referencia_e_nao_reescrevem_original():
    m = Original(1, hora(7), None)
    exclusao = DesconsideracaoAprovada("ajuste-1", 1)
    r = apurar(originais=(m, Original(2, hora(17), "saida")), desconsideracoes=(exclusao,),
               inclusoes=(InclusaoAprovada("ajuste-2", hora(8), "entrada"),))
    assert (r.estado, r.trabalhadas) == ("completo", timedelta(hours=9))
    assert [(b.nsr, b.ajuste) for b in r.batidas] == [(None, "ajuste-2"), (2, None)]
    assert r.desconsideradas == (exclusao,)
    assert (m.instante, m.tipo) == (hora(7), None)


def test_janela_noturna_e_horarios_no_fuso():
    inicio, fim = hora(22), hora(30)
    r = apurar_dia(dia=DIA, recorte=Intervalo(hora(21), hora(34)), agora=hora(34),
                   escala=EscalaEfetiva(DIA, (Intervalo(inicio, fim),)),
                   originais=(Original(1, inicio, "entrada"), Original(2, fim.astimezone(timezone.utc), "saida")))
    assert r.previstas == r.trabalhadas == timedelta(hours=8)


def test_rejeita_limites_e_referencias_invalidos():
    with pytest.raises(ValueError, match="fora do recorte"):
        apurar(originais=(Original(1, hora(24), "saida"),))
    with pytest.raises(ValueError, match="sem origem"):
        apurar(desconsideracoes=(DesconsideracaoAprovada("invalida", 99),))
    with pytest.raises(ValueError, match="sobrepor"):
        EscalaEfetiva(DIA, (Intervalo(hora(8), hora(12)), Intervalo(hora(11), hora(15))))
    with pytest.raises(ValueError, match="fuso"):
        Intervalo(hora(8).replace(tzinfo=None), hora(12))
