"""Comparação de descontos manuais para o laboratório de permissões.

Esta camada é pura: não concede acesso nem altera vendas. A integração deverá
calcular snapshots persistidos antes/depois sob a mesma trava da venda.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Hashable

ZERO = Decimal("0")
CEM = Decimal("100")
CENT = Decimal("0.01")


def _decimal(valor) -> Decimal:
    resultado = Decimal(str(valor if valor not in (None, "") else 0))
    if not resultado.is_finite():
        raise ValueError("Desconto inválido.")
    return resultado


@dataclass(frozen=True)
class Desconto:
    tipo: str = "nenhum"
    percentual: Decimal = ZERO
    valor: Decimal = ZERO

    def calcular(self, base: Decimal) -> tuple[Decimal, Decimal]:
        """Retorna percentual de negócio e valor monetário arredondado.

        O percentual nominal não desaparece por arredondamento ou base zero.
        Em R$ fixos, base insuficiente é rejeitada como no fechamento nativo.
        """
        base = _decimal(base)
        if base < ZERO:
            raise ValueError("Base de desconto inválida.")
        if self.tipo == "nenhum":
            return ZERO, ZERO
        if self.tipo == "percentual":
            pct = _decimal(self.percentual)
            if not ZERO <= pct <= CEM:
                raise ValueError("O desconto percentual precisa ficar entre 0 e 100.")
            return pct, (base * pct / CEM).quantize(CENT, ROUND_HALF_UP)
        if self.tipo == "valor":
            valor = _decimal(self.valor).quantize(CENT, ROUND_HALF_UP)
            if not ZERO <= valor <= base:
                raise ValueError("O desconto não pode superar a base.")
            return valor * CEM / base if base else ZERO, valor
        raise ValueError("Tipo de desconto inválido.")


@dataclass(frozen=True)
class Linha:
    bruto: Decimal
    desconto: Desconto = Desconto()


@dataclass(frozen=True)
class Metricas:
    componente: Decimal
    efetivo: Decimal
    concedido: Decimal
    valor_item: Decimal


@dataclass(frozen=True)
class Snapshot:
    linhas: dict[Hashable, Metricas]
    total_percentual: Decimal
    total_valor: Decimal
    desconto_total: Decimal


def calcular(linhas: dict[Hashable, Linha], desconto_total: Desconto = Desconto()) -> Snapshot:
    """O desconto do cupom incide sobre o subtotal após descontos de item.

    A parcela proporcional abaixo é uma métrica de autorização, não uma
    distribuição fiscal/contábil de centavos.
    """
    calculadas = {}
    subtotal = ZERO
    soma_itens = ZERO
    for chave, linha in linhas.items():
        bruto = _decimal(linha.bruto).quantize(CENT, ROUND_HALF_UP)
        pct, valor = linha.desconto.calcular(bruto)
        liquido = bruto - valor
        subtotal += liquido
        soma_itens += valor
        calculadas[chave] = (pct, valor, liquido)
    pct_total, valor_total = desconto_total.calcular(subtotal)
    metricas = {}
    for chave, (pct, valor, liquido) in calculadas.items():
        efetivo = CEM - (CEM - pct) * (CEM - pct_total) / CEM
        rateio = valor_total * liquido / subtotal if subtotal else ZERO
        metricas[chave] = Metricas(pct, efetivo, valor + rateio, valor)
    return Snapshot(metricas, pct_total, valor_total, soma_itens + valor_total)


@dataclass(frozen=True)
class Aumento:
    exige_permissao: bool
    componentes: tuple[Decimal, ...]
    efetivos: tuple[tuple[Decimal, Decimal], ...]


def aumentos(antes: Snapshot, depois: Snapshot) -> Aumento:
    """Detecta aumento de valor ou percentuais, inclusive por alteração indireta.

    Retorna os componentes e pares (antes, depois) que devem ser confrontados
    com os limites existentes; descontos preexistentes sem aumento não são
    reautorizados. Uma linha removida, sozinha, não é desconto concedido.
    """
    exige = depois.desconto_total > antes.desconto_total
    componentes = []
    efetivos = []
    if (depois.total_percentual > antes.total_percentual
            or depois.total_valor > antes.total_valor):
        exige = True
        componentes.append(depois.total_percentual)
        # Inclui cupom vazio: conceder percentual antecipado também é ação.
        if not depois.linhas:
            efetivos.append((antes.total_percentual, depois.total_percentual))
    vazio = Metricas(ZERO, ZERO, ZERO, ZERO)
    for chave, nova in depois.linhas.items():
        antiga = antes.linhas.get(chave, vazio)
        item_aumentou = (nova.componente > antiga.componente
                         or nova.valor_item > antiga.valor_item)
        if item_aumentou:
            componentes.append(nova.componente)
        if item_aumentou or nova.efetivo > antiga.efetivo or nova.concedido > antiga.concedido:
            exige = True
            efetivos.append((antiga.efetivo, nova.efetivo))
    return Aumento(exige, tuple(componentes), tuple(efetivos))
