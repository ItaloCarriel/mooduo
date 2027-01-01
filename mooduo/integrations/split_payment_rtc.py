"""Conferência isolada de liquidações RTC; NÃO é um adaptador PSP nem calcula tributos.

Os objetos representam uma projeção interna de evidência que um futuro adaptador
autenticado do PSP deverá obter e conferir. Não recebem webhooks, não fazem chamadas
nem baixam títulos. A soma conciliada não comprova recolhimento fiscal.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from re import fullmatch
from uuid import UUID


class EvidenciaInvalida(ValueError):
    """Dados insuficientes ou incompatíveis; requer conferência humana."""


def _id(value: str) -> None:
    # IDs tratados como opacos, não URLs nem JSON bruto do provedor.
    if not isinstance(value, str) or not fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value):
        raise EvidenciaInvalida("Referência de conciliação inválida.")


def _uuid(value: UUID) -> None:
    if type(value) is not UUID or value.int == 0:
        raise EvidenciaInvalida("Vínculo interno de conciliação inválido.")


def _centavos(*values: int) -> None:
    if any(type(value) is not int or value < 0 or value > 999_999_999_999 for value in values):
        raise EvidenciaInvalida("Valores devem ser inteiros não negativos em centavos.")


def _evidencia(hash_sha256: str, ocorrido_em: datetime) -> None:
    if not isinstance(hash_sha256, str) or not fullmatch(r"[0-9a-f]{64}", hash_sha256):
        raise EvidenciaInvalida("Identificador SHA-256 da evidência ausente ou inválido.")
    if not isinstance(ocorrido_em, datetime) or ocorrido_em.utcoffset() is None:
        raise EvidenciaInvalida("A evidência precisa de data e hora com fuso.")


@dataclass(frozen=True, slots=True)
class ReferenciaPagamento:
    """Uma transação/recebível vinculada a um documento interno.

    Não suporta rateio de uma transação entre múltiplos documentos. A conta PSP
    identifica a configuração autorizada daquela empresa, não somente a marca.
    """
    empresa_id: UUID
    documento_id: UUID
    pagamento_id: str
    provedor: str
    conta_psp_id: UUID
    bruto_centavos: int

    def __post_init__(self) -> None:
        for value in (self.empresa_id, self.documento_id, self.conta_psp_id):
            _uuid(value)
        _id(self.pagamento_id)
        _id(self.provedor)
        _centavos(self.bruto_centavos)
        if self.bruto_centavos == 0:
            raise EvidenciaInvalida("O recebimento esperado deve ser positivo.")


@dataclass(frozen=True, slots=True)
class LiquidacaoEvidencia:
    """Valores explícitos de uma liquidação positiva, em BRL.

    IBS/CBS segregados não são IBS/CBS extintos. Tarifa e líquido devem ser
    observados na mesma liquidação (sem antecipação ou outros ajustes). Ausência
    de campo na fonte não equivale a zero. O hash identifica a evidência externa;
    não prova sua autenticidade sozinho.
    """
    referencia: ReferenciaPagamento
    evento_id: str
    ocorrido_em: datetime
    sha256: str
    bruto_centavos: int
    ibs_segregado_centavos: int
    cbs_segregada_centavos: int
    tarifa_centavos: int
    liquido_centavos: int

    def __post_init__(self) -> None:
        if type(self.referencia) is not ReferenciaPagamento:
            raise EvidenciaInvalida("Vínculo de liquidação inválido.")
        _id(self.evento_id)
        _evidencia(self.sha256, self.ocorrido_em)
        _centavos(self.bruto_centavos, self.ibs_segregado_centavos, self.cbs_segregada_centavos,
                  self.tarifa_centavos, self.liquido_centavos)
        if (self.bruto_centavos == 0 or self.bruto_centavos !=
                self.ibs_segregado_centavos + self.cbs_segregada_centavos
                + self.tarifa_centavos + self.liquido_centavos):
            raise EvidenciaInvalida("O bruto não confere com líquido, tarifa e valores segregados.")


@dataclass(frozen=True, slots=True)
class EstornoEvidencia:
    """Ocorrência de estorno observada, sem pressupor reversão dos tributos.

    Encaminha para conferência: autorização/estorno de IBS ou CBS e devolução
    financeira têm fluxos distintos. Não calcula ou compensa automaticamente.
    """
    referencia: ReferenciaPagamento
    evento_id: str
    liquidacao_id: str
    ocorrido_em: datetime
    sha256: str

    def __post_init__(self) -> None:
        if type(self.referencia) is not ReferenciaPagamento:
            raise EvidenciaInvalida("Vínculo de estorno inválido.")
        _id(self.evento_id)
        _id(self.liquidacao_id)
        _evidencia(self.sha256, self.ocorrido_em)


class EstadoConferencia(StrEnum):
    AGUARDANDO_EVIDENCIA = "aguardando_evidencia"
    PARCIAL = "parcial"
    VALORES_CONFERIDOS = "valores_conferidos"
    REVISAO_ESTORNO = "revisao_estorno"


@dataclass(frozen=True, slots=True)
class ResultadoConferencia:
    """Resumo observacional; não é lançamento, pagamento nem baixa fiscal."""
    estado: EstadoConferencia
    bruto_centavos: int
    liquido_centavos: int
    tarifa_centavos: int
    ibs_segregado_centavos: int
    cbs_segregada_centavos: int
    bruto_pendente_centavos: int
    eventos_liquidacao: tuple[str, ...]
    eventos_estorno: tuple[str, ...]


def conferir(
    referencia: ReferenciaPagamento,
    liquidacoes: tuple[LiquidacaoEvidencia, ...] = (),
    estornos: tuple[EstornoEvidencia, ...] = (),
) -> ResultadoConferencia:
    """Deduplica reentregas idênticas, recusa colisões e concilia parcelas.

    Exige todos os eventos da referência; este algoritmo não substitui uma fila
    transacional/append-only com isolamento por empresa e conta PSP.
    """
    if type(referencia) is not ReferenciaPagamento:
        raise EvidenciaInvalida("Referência esperada inválida.")
    unicos: dict[str, LiquidacaoEvidencia] = {}
    reversoes: dict[str, EstornoEvidencia] = {}
    bruto = liquido = tarifa = ibs = cbs = 0
    for evento in liquidacoes:
        if type(evento) is not LiquidacaoEvidencia or evento.referencia != referencia:
            raise EvidenciaInvalida("Liquidação não pertence à referência, empresa ou conta PSP.")
        if evento.evento_id in unicos:
            if unicos[evento.evento_id] != evento:
                raise EvidenciaInvalida("Colisão de identificador de liquidação.")
            continue
        unicos[evento.evento_id] = evento
        bruto += evento.bruto_centavos
        liquido += evento.liquido_centavos
        tarifa += evento.tarifa_centavos
        ibs += evento.ibs_segregado_centavos
        cbs += evento.cbs_segregada_centavos
    if bruto > referencia.bruto_centavos:
        raise EvidenciaInvalida("Liquidações somam mais do que o bruto esperado.")
    for evento in estornos:
        if type(evento) is not EstornoEvidencia or evento.referencia != referencia:
            raise EvidenciaInvalida("Estorno não pertence à referência, empresa ou conta PSP.")
        if evento.evento_id in unicos or evento.liquidacao_id not in unicos:
            raise EvidenciaInvalida("Estorno sem liquidação correspondente ou com mesmo identificador.")
        if evento.ocorrido_em < unicos[evento.liquidacao_id].ocorrido_em:
            raise EvidenciaInvalida("Estorno anterior à liquidação informada.")
        if evento.evento_id in reversoes and reversoes[evento.evento_id] != evento:
            raise EvidenciaInvalida("Colisão de identificador de estorno.")
        reversoes[evento.evento_id] = evento
    pendente = referencia.bruto_centavos - bruto
    if reversoes:
        estado = EstadoConferencia.REVISAO_ESTORNO
    elif not unicos:
        estado = EstadoConferencia.AGUARDANDO_EVIDENCIA
    elif pendente:
        estado = EstadoConferencia.PARCIAL
    else:
        estado = EstadoConferencia.VALORES_CONFERIDOS
    return ResultadoConferencia(estado, bruto, liquido, tarifa, ibs, cbs, pendente,
                                tuple(sorted(unicos)), tuple(sorted(reversoes)))
