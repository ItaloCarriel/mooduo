"""Contratos para Contas a Pagar/DDA. Nenhum envio até o banco ser definido e homologado.

DDA apresenta boletos ao sacado; não representa autorização nem comprovação de pagamento.
O provedor deve confirmar o pagamento antes de chamar o fluxo de baixa existente.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from .bancario import BancoApiError


@dataclass(frozen=True)
class BoletoDDA:
    identificador: str
    documento_beneficiario: str
    beneficiario: str
    linha_digitavel: str
    vencimento: date
    valor: Decimal


@dataclass(frozen=True)
class ResultadoPagamento:
    identificador: str
    estado: str  # solicitado, agendado, processando, confirmado, recusado, incerto
    valor: Decimal
    comprovante: str = ''


class PagamentosApi(Protocol):
    def listar_dda(self, inicio: date, fim: date, cursor: str | None = None) -> tuple[list[BoletoDDA], str | None]: ...
    def pagar_boleto(self, linha_digitavel: str, valor: Decimal, data: date, chave_idempotencia: str) -> ResultadoPagamento: ...
    def consultar_pagamento(self, identificador: str) -> ResultadoPagamento: ...


def exigir_provedor_homologado(provedor: str):
    # Lista deliberadamente vazia: capacidades divulgadas não equivalem a um adaptador homologado.
    raise BancoApiError(f'Pagamentos e DDA do provedor {provedor} ainda não foram homologados no Mooduo.')
