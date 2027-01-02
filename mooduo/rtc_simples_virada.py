"""Demonstrativo de conferência do art. 144-C, sem acesso ao ERP ou apuração.

Valores de principal, segregação e situação tributária são fornecidos por
conciliação explícita. Não inferir receita a partir de saldo contábil.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

CORTE = date(2026, 12, 31)
PA = "2026-12"
CENT = Decimal("0.01")
ZERO = Decimal("0.00")


class ConferenciaPendente(ValueError):
    """Ausência de evidência ou valores inconsistentes; não usar para declarar."""


def _id(valor, rotulo):
    if not isinstance(valor, str) or not valor.strip() or valor != valor.strip():
        raise ConferenciaPendente(f"Informe {rotulo} identificado e conciliado.")
    return valor


def _data(valor, rotulo):
    if type(valor) is not date:
        raise ConferenciaPendente(f"Informe a data local de {rotulo}.")
    return valor


def _moeda(valor, rotulo, *, positiva=False):
    if not isinstance(valor, (Decimal, str, int)) or isinstance(valor, bool):
        raise ConferenciaPendente(f"{rotulo}: informe valor decimal exato.")
    try:
        d = Decimal(valor)
        if (not d.is_finite() or d < ZERO or (positiva and d <= ZERO)
                or d > Decimal("99999999999999.99") or d.quantize(CENT) != d):
            raise ValueError
        return d.quantize(CENT)
    except (InvalidOperation, ValueError) as exc:
        raise ConferenciaPendente(f"{rotulo}: valor inválido ou com fração de centavo.") from exc


@dataclass(frozen=True)
class Contexto:
    empresa_id: str
    porte_2026: str  # ME/EPP; não confundir com o regime atual do cadastro
    regime_apuracao_2026: str  # caixa confirmado, não SIMEI
    optante_simples_2026: bool
    evidencia_regime: str
    conciliacao_completa: bool
    data_conferencia: date


@dataclass(frozen=True)
class Recebimento:
    alocacao_id: str  # identificador único da aplicação do principal, não do pagamento
    empresa_id: str
    data_recebimento: date
    principal: Decimal
    evidencia: str
    estorno_em: date | None = None
    evidencia_estorno: str | None = None


@dataclass(frozen=True)
class Parcela:
    parcela_id: str
    vencimento: date
    principal_liquido_corte: Decimal  # receita conciliada, após ajustes pré-corte validados
    ja_tributado_sem_receber: Decimal  # confirmado nas declarações anteriores; sem sobreposição
    evidencia_base_anterior: str
    recebimentos: tuple[Recebimento, ...]


@dataclass(frozen=True)
class Operacao:
    operacao_id: str  # id canônico: uma venda/prestação, não um id por representação
    empresa_id: str
    documentos: tuple[str, ...]  # referências conciliadas da mesma operação
    data_realizacao: date
    receita_liquida_corte: Decimal
    segregacao: str  # definida pelo responsável fiscal conforme regras de dezembro/2026
    evidencia_conciliacao: str
    parcelas: tuple[Parcela, ...]
    ajuste_fiscal_posterior: bool  # devolução/cancelamento/desfazimento revisado


@dataclass(frozen=True)
class Linha:
    empresa_id: str
    operacao_id: str
    parcela_id: str
    segregacao: str
    vencimento: date
    principal: Decimal
    recebido_ate_corte: Decimal
    saldo_corte: Decimal
    ja_tributado_sem_receber: Decimal
    acrescimo_dezembro: Decimal
    recebimentos_posteriores: tuple[tuple[str, Decimal], ...]
    revisao_posterior: bool


@dataclass(frozen=True)
class Demonstrativo:
    empresa_id: str
    data_conferencia: date
    linhas: tuple[Linha, ...]
    acrescimo_por_segregacao: tuple[tuple[str, Decimal], ...]
    total_acrescimo: Decimal
    periodo: str = PA
    aplicar_automaticamente: bool = False


def _contexto(ctx):
    _id(ctx.empresa_id, "a empresa")
    _id(ctx.evidencia_regime, "o comprovante do regime de apuração de 2026")
    if (ctx.porte_2026 not in {"ME", "EPP"} or ctx.optante_simples_2026 is not True
            or ctx.regime_apuracao_2026 != "caixa"):
        raise ConferenciaPendente("Escopo restrito à ME/EPP do Simples que adotou caixa em 2026.")
    if ctx.conciliacao_completa is not True:
        raise ConferenciaPendente("Concilie integralmente as operações, parcelas e bases já declaradas.")
    if _data(ctx.data_conferencia, "conferência") < CORTE:
        raise ConferenciaPendente("O saldo de 31/12/2026 ainda não foi fechado.")


def _unico(valor, vistos, rotulo):
    _id(valor, rotulo)
    if valor in vistos:
        raise ConferenciaPendente(f"{rotulo} duplicado; concilie as fontes antes de somar.")
    vistos.add(valor)


def _parcela(ctx, op, p, alocacoes):
    principal = _moeda(p.principal_liquido_corte, "Principal conciliado")
    anterior = _moeda(p.ja_tributado_sem_receber, "Base anterior ainda não recebida")
    _id(p.evidencia_base_anterior, "a evidência da base anterior, inclusive quando zero")
    _data(p.vencimento, "vencimento")
    recebido, saldo_atual = ZERO, principal
    posteriores = []
    estorno_posterior = False
    eventos = []
    for r in p.recebimentos:
        _unico(r.alocacao_id, alocacoes, "Alocação de recebimento")
        if r.empresa_id != ctx.empresa_id:
            raise ConferenciaPendente("Recebimento de outra empresa.")
        _id(r.evidencia, "a evidência do recebimento efetivo")
        data = _data(r.data_recebimento, "recebimento")
        if data > ctx.data_conferencia:
            raise ConferenciaPendente("Recebimento posterior à data de conferência.")
        valor = _moeda(r.principal, "Principal recebido", positiva=True)
        eventos.append((data, valor))
        if r.estorno_em is not None:
            _id(r.evidencia_estorno, "a evidência do estorno confirmado")
            estorno = _data(r.estorno_em, "estorno")
            if not data <= estorno <= ctx.data_conferencia:
                raise ConferenciaPendente("Data de estorno incompatível com o recebimento.")
            eventos.append((estorno, -valor))
        elif r.evidencia_estorno is not None:
            raise ConferenciaPendente("Estorno sem data confirmada.")
        if data <= CORTE:
            if not r.estorno_em or r.estorno_em > CORTE:
                recebido += valor
            estorno_posterior |= bool(r.estorno_em and r.estorno_em > CORTE)
        elif not r.estorno_em:
            posteriores.append((r.alocacao_id, valor))
        else:
            # Recebimento e estorno pós-corte: não inferir nova apuração.
            estorno_posterior = True
    # Preserva o corte histórico; não usa apenas o estado líquido de hoje.
    # Eventos no mesmo dia são agrupados porque não há instante intradiário
    # no registro conciliado. Principal é líquido do corte: alterações de
    # principal ao longo do histórico exigem conciliação prévia do responsável.
    diarios = defaultdict(lambda: ZERO)
    for dia, valor in eventos:
        diarios[dia] += valor
    for dia in sorted(diarios):
        saldo_atual -= diarios[dia]
        if not ZERO <= saldo_atual <= principal:
            raise ConferenciaPendente("Histórico de principal incompatível; revise baixas e abatimentos.")
    saldo = principal - recebido
    if not ZERO <= anterior <= saldo:
        raise ConferenciaPendente("Base anterior não pode superar o saldo não recebido no corte.")
    if sum((v for _, v in posteriores), ZERO) > saldo and not estorno_posterior:
        raise ConferenciaPendente("Recebimentos posteriores excedem o saldo conciliado no corte.")
    return Linha(ctx.empresa_id, op.operacao_id, p.parcela_id, op.segregacao, p.vencimento,
                 principal, recebido, saldo, anterior, saldo - anterior,
                 tuple(sorted(posteriores)), estorno_posterior or op.ajuste_fiscal_posterior)


def demonstrar(ctx: Contexto, operacoes: tuple[Operacao, ...]) -> Demonstrativo:
    """Um único estabelecimento de cada vez; diferença, não receita total do PA."""
    _contexto(ctx)
    vistos_op, docs, parcelas, alocacoes = set(), set(), set(), set()
    linhas, por_segregacao = [], defaultdict(lambda: ZERO)
    for op in operacoes:
        if op.empresa_id != ctx.empresa_id:
            raise ConferenciaPendente("Operação de outra empresa.")
        _unico(op.operacao_id, vistos_op, "Operação")
        _id(op.segregacao, "a segregação fiscal revisada")
        _id(op.evidencia_conciliacao, "a conciliação fiscal e financeira da operação")
        if _data(op.data_realizacao, "realização da operação") > CORTE:
            raise ConferenciaPendente("Operação realizada após o corte; não pertence ao ajuste de dezembro.")
        if type(op.ajuste_fiscal_posterior) is not bool:
            raise ConferenciaPendente("Confirme se houve ajuste fiscal posterior ao corte.")
        if not op.documentos or not op.parcelas:
            raise ConferenciaPendente("Vincule documentos e parcelas à operação canônica.")
        for doc in op.documentos:
            _unico(doc, docs, "Documento fiscal/operacional")
        total_principal = ZERO
        for p in op.parcelas:
            _unico(p.parcela_id, parcelas, "Parcela")
            linha = _parcela(ctx, op, p, alocacoes)
            linhas.append(linha)
            total_principal += linha.principal
            por_segregacao[linha.segregacao] += linha.acrescimo_dezembro
        if total_principal != _moeda(op.receita_liquida_corte, "Receita líquida conciliada"):
            raise ConferenciaPendente("Soma do principal das parcelas difere da receita conciliada.")
    linhas.sort(key=lambda l: (l.operacao_id, l.parcela_id))
    return Demonstrativo(ctx.empresa_id, ctx.data_conferencia, tuple(linhas),
                          tuple(sorted(por_segregacao.items())),
                          sum(por_segregacao.values(), ZERO))


@dataclass(frozen=True)
class ConfirmacaoPA:
    empresa_id: str
    parcela_id: str
    valor_acrescimo_dezembro: Decimal
    comprovante_declaracao: str


def conferir_recebimentos_posteriores(demonstrativo: Demonstrativo,
                                      confirmacoes: tuple[ConfirmacaoPA, ...]) -> tuple[tuple[str, Decimal], ...]:
    """Indica principal a não contar novamente, somente após comprovar inclusão.

    Não altera recebimentos e não decide ajustes por devoluções/cancelamentos.
    Deve ser novamente conciliado se a declaração for retificada.
    """
    confirmadas = set()
    itens = {l.parcela_id: l for l in demonstrativo.linhas}
    for c in confirmacoes:
        if c.empresa_id != demonstrativo.empresa_id or c.parcela_id not in itens:
            raise ConferenciaPendente("Confirmação de outra empresa ou parcela não conciliada.")
        _unico(c.parcela_id, confirmadas, "Confirmação do PA")
        _id(c.comprovante_declaracao, "a comprovação da inclusão no PA dezembro/2026")
        valor = _moeda(c.valor_acrescimo_dezembro, "Base de dezembro confirmada")
        if valor != itens[c.parcela_id].acrescimo_dezembro:
            raise ConferenciaPendente("Valor confirmado diverge do demonstrativo; revise a apuração.")
    excluidos = []
    for linha in demonstrativo.linhas:
        if linha.revisao_posterior:
            raise ConferenciaPendente("Há estorno ou ajuste fiscal após o corte; revise a base e o período original antes de excluir.")
        if linha.recebimentos_posteriores:
            if linha.acrescimo_dezembro and linha.parcela_id not in confirmadas:
                raise ConferenciaPendente("Comprove a inclusão em dezembro antes de evitar nova receita mensal.")
            excluidos.extend(linha.recebimentos_posteriores)
    return tuple(sorted(excluidos))


def indicar_revisao_periodo_original(*, empresa_id: str, periodo_original: str,
                                     evento: str, data_evento: date, evidencia: str,
                                     receita_original_tributada_confirmada: bool) -> dict:
    """Sinaliza o § 2º; período original informado pelo responsável, nunca adivinhado."""
    _id(empresa_id, "a empresa")
    _id(evidencia, "o documento de devolução, cancelamento ou desfazimento")
    if receita_original_tributada_confirmada is not True:
        raise ConferenciaPendente("Confirme a tributação do documento no período original.")
    if evento not in {"devolucao", "cancelamento", "desfazimento"}:
        raise ConferenciaPendente("Tipo de ajuste fora do escopo do § 2º.")
    if _data(data_evento, "evento") <= CORTE:
        raise ConferenciaPendente("Esta revisão é para evento a partir de janeiro/2027.")
    if (not isinstance(periodo_original, str) or len(periodo_original) != 7
            or periodo_original[4] != "-" or not periodo_original[:4].isdigit()
            or not periodo_original[5:].isdigit()):
        raise ConferenciaPendente("Informe o período de apuração original comprovado (AAAA-MM).")
    try:
        periodo = date.fromisoformat(periodo_original + "-01")
    except ValueError as exc:
        raise ConferenciaPendente("Período original inválido.") from exc
    if periodo > CORTE:
        raise ConferenciaPendente("A receita original não pertence a período até dezembro/2026.")
    return {"empresa_id": empresa_id, "periodo_revisar": periodo_original,
            "evento": evento, "aplicar_automaticamente": False}
