"""Apuração diária pura. A escala efetiva, o recorte e os ajustes vêm do chamador autorizado."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal

Tipo = Literal["entrada", "saida"]


def _utc(valor: datetime) -> datetime:
    if valor.utcoffset() is None:
        raise ValueError("O horário precisa incluir o fuso.")
    return valor.astimezone(timezone.utc)


@dataclass(frozen=True)
class Intervalo:
    inicio: datetime
    fim: datetime

    def __post_init__(self):
        if _utc(self.inicio) >= _utc(self.fim):
            raise ValueError("O fim deve ser posterior ao início.")

    def contem(self, instante: datetime) -> bool:
        return _utc(self.inicio) <= _utc(instante) < _utc(self.fim)


@dataclass(frozen=True)
class EscalaEfetiva:
    dia: date
    janelas: tuple[Intervalo, ...]  # Vazia somente quando há folga explícita.

    def __post_init__(self):
        if any(_utc(a.fim) > _utc(b.inicio) for a, b in zip(self.janelas, self.janelas[1:])):
            raise ValueError("Os intervalos da escala devem estar ordenados e não podem se sobrepor.")


@dataclass(frozen=True)
class Original:
    nsr: int
    instante: datetime
    tipo: Tipo | None


@dataclass(frozen=True)
class InclusaoAprovada:
    referencia: str
    instante: datetime
    tipo: Tipo


@dataclass(frozen=True)
class DesconsideracaoAprovada:
    referencia: str
    nsr: int


@dataclass(frozen=True)
class BatidaTratada:
    instante: datetime
    tipo: Tipo | None
    nsr: int | None
    ajuste: str | None


@dataclass(frozen=True)
class ApuracaoDia:
    estado: Literal["sem_escala", "em_aberto", "folga", "ausencia_justificada", "sem_marcacoes",
                    "inconsistente", "completo"]
    previstas: timedelta | None
    trabalhadas: timedelta | None
    batidas: tuple[BatidaTratada, ...]
    desconsideradas: tuple[DesconsideracaoAprovada, ...]


def apurar_dia(
    *,
    dia: date,
    recorte: Intervalo,
    agora: datetime,
    escala: EscalaEfetiva | None,
    originais: Iterable[Original] = (),
    inclusoes: Iterable[InclusaoAprovada] = (),
    desconsideracoes: Iterable[DesconsideracaoAprovada] = (),
    ausencia_integral_aprovada: bool = False,
) -> ApuracaoDia:
    """Não presume falta, banco, hora extra nem status de jornada em andamento."""
    termino = _utc(recorte.fim)
    if escala is not None and (
        escala.dia != dia
        or any(not recorte.contem(j.inicio) or _utc(j.fim) > termino for j in escala.janelas)
    ):
        raise ValueError("A escala não corresponde ao dia e ao recorte de apuração.")
    marcas, novas, excluidas = tuple(originais), tuple(inclusoes), tuple(desconsideracoes)
    origens, ignoradas = {m.nsr for m in marcas}, {m.nsr for m in excluidas}
    refs = [m.referencia for m in novas] + [m.referencia for m in excluidas]
    if (len(origens) != len(marcas) or len(ignoradas) != len(excluidas)
            or ignoradas - origens or not all(refs) or len(set(refs)) != len(refs)):
        raise ValueError("Há marcação ou ajuste duplicado, ou ajuste sem origem identificável.")
    if any(not recorte.contem(m.instante) for m in (*marcas, *novas)):
        raise ValueError("Marcação fora do recorte de apuração.")
    batidas = tuple(sorted(
        [BatidaTratada(m.instante, m.tipo, m.nsr, None) for m in marcas if m.nsr not in ignoradas]
        + [BatidaTratada(m.instante, m.tipo, None, m.referencia) for m in novas],
        key=lambda m: _utc(m.instante),
    ))
    previstas = (None if escala is None else
                 sum((_utc(j.fim) - _utc(j.inicio) for j in escala.janelas), timedelta()))
    trabalhadas = None
    if _utc(agora) < termino:
        estado = "em_aberto"
    elif ausencia_integral_aprovada:
        estado = "inconsistente" if batidas else "ausencia_justificada"
    elif not batidas:
        estado = "sem_escala" if previstas is None else "sem_marcacoes" if previstas else "folga"
    elif len(batidas) % 2 or any(
        a.tipo != "entrada" or b.tipo != "saida" or _utc(a.instante) >= _utc(b.instante)
        for a, b in zip(batidas[::2], batidas[1::2])
    ) or any(_utc(a.instante) >= _utc(b.instante) for a, b in zip(batidas, batidas[1:])):
        estado = "inconsistente"
    else:
        estado = "completo" if escala is not None else "sem_escala"
        trabalhadas = sum((_utc(b.instante) - _utc(a.instante) for a, b in zip(batidas[::2], batidas[1::2])),
                          timedelta())
    return ApuracaoDia(estado, previstas, trabalhadas, batidas, excluidas)
