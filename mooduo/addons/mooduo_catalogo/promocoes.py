"""Cálculo determinístico de campanhas de preço, sem gravar dados nem alterar preço-base.

Os consumidores do motor devem usar produtos e regras autorizados da empresa ativa,
obter saldo de limites na mesma transação e persistir o resultado ao confirmar a venda.
Prévia não reserva cotas nem gera pagamento. Brinde é uma intenção separada (não é item
de venda com preço zero); só deve ser entregue depois do fluxo fiscal/estoque próprio.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal

CENT = Decimal("0.01")
ZERO = Decimal("0")
CEM = Decimal("100")
CANAIS = frozenset({"pdv", "vendas", "ecommerce", "marketplace"})
TIPOS = frozenset({"percentual", "valor", "preco", "progressivo", "faixas", "brinde"})
ESTADOS = frozenset({"rascunho", "liberada", "pausada", "encerrada", "cancelada"})


def decimal(valor) -> Decimal:
    try:
        d = Decimal(str(valor))
    except (ValueError, InvalidOperation, TypeError) as exc:
        raise ValueError("Valor inválido na promoção.") from exc
    if not d.is_finite():
        raise ValueError("Valor inválido na promoção.")
    return d


def dinheiro(valor) -> Decimal:
    return decimal(valor).quantize(CENT, rounding=ROUND_HALF_UP)


def _data(valor: datetime):
    if not isinstance(valor, datetime) or valor.tzinfo is None or valor.utcoffset() is None:
        raise ValueError("Informe data e hora com fuso horário.")
    return valor


@dataclass(frozen=True)
class Campanha:
    id: str
    empresa: str
    nome: str
    inicio: datetime
    fim: datetime
    estado: str = "rascunho"
    canais: frozenset[str] = frozenset({"pdv", "vendas", "ecommerce"})
    prioridade: int = 10
    acumulavel: bool = False
    valor_minimo_pedido: Decimal = ZERO
    grupos_clientes: frozenset[str] = frozenset()
    formas_pagamento: frozenset[str] = frozenset()
    cupom: str = ""
    exige_cliente_identificado: bool = False

    def __post_init__(self):
        if not self.id or not self.empresa or not self.nome.strip():
            raise ValueError("Identificação da campanha obrigatória.")
        if _data(self.fim) <= _data(self.inicio):
            raise ValueError("O término deve ser posterior ao início.")
        if self.estado not in ESTADOS or not self.canais or not self.canais <= CANAIS:
            raise ValueError("Estado ou canal inválido.")
        if decimal(self.valor_minimo_pedido) < 0:
            raise ValueError("Valor mínimo do pedido inválido.")

    def situacao(self, agora: datetime) -> str:
        _data(agora)
        if self.estado != "liberada":
            return self.estado
        if agora < self.inicio:
            return "agendada"
        return "ativa" if agora < self.fim else "encerrada"


@dataclass(frozen=True)
class Regra:
    id: str
    campanha: Campanha
    tipo: Literal["percentual", "valor", "preco", "progressivo", "faixas", "brinde"]
    produto: str = ""
    categoria: str = ""
    quantidade_minima: Decimal = Decimal("1")
    valor: Decimal = ZERO
    leve: int = 0
    pague: int = 0
    produto_brinde: str = ""
    quantidade_brinde: Decimal = ZERO
    preco_minimo: Decimal = CENT
    margem_minima: Decimal = ZERO
    limite_itens: Decimal | None = None
    modo_faixas: str = "todas"
    faixas: tuple[tuple[Decimal, Decimal], ...] = ()

    def __post_init__(self):
        if not self.id or self.tipo not in TIPOS or bool(self.produto) == bool(self.categoria):
            raise ValueError("Informe a regra e selecione um produto ou uma categoria.")
        if decimal(self.quantidade_minima) <= 0 or decimal(self.preco_minimo) <= 0:
            raise ValueError("Quantidade e preço mínimo devem ser positivos.")
        if not ZERO <= decimal(self.margem_minima) < CEM:
            raise ValueError("Margem mínima deve estar entre 0 e 100%.")
        if self.limite_itens is not None and decimal(self.limite_itens) <= 0:
            raise ValueError("Limite de itens deve ser positivo.")
        v = decimal(self.valor)
        if self.tipo == "percentual" and not ZERO < v < CEM:
            raise ValueError("Desconto percentual deve ser maior que zero e menor que 100%.")
        if self.tipo in {"preco", "valor"} and v <= ZERO:
            raise ValueError("Preço ou desconto em reais deve ser positivo.")
        if self.tipo == "progressivo" and not 0 < self.pague < self.leve:
            raise ValueError("Informe Leve N, Pague M, com 0 < M < N.")
        if self.tipo == "faixas":
            if self.modo_faixas not in {"todas", "excedentes"} or not 1 <= len(self.faixas) <= 50:
                raise ValueError("Informe o modo e de 1 a 50 faixas de desconto.")
            anterior = pct_anterior = ZERO
            for minimo, percentual in self.faixas:
                minimo, percentual = decimal(minimo), decimal(percentual)
                if minimo <= anterior or not pct_anterior < percentual < CEM:
                    raise ValueError("Faixas exigem quantidades e percentuais estritamente crescentes.")
                anterior, pct_anterior = minimo, percentual
        if self.tipo == "brinde" and (not self.produto_brinde or decimal(self.quantidade_brinde) <= ZERO):
            raise ValueError("Informe o produto e a quantidade do brinde.")


@dataclass(frozen=True)
class Item:
    id: str
    produto: str
    categoria: str
    quantidade: Decimal
    preco_unitario: Decimal
    custo_unitario: Decimal | None = None
    bloqueado: bool = False  # preço já promocionado por regra legada do produto

    def __post_init__(self):
        if not self.id or not self.produto or decimal(self.quantidade) <= ZERO or decimal(self.preco_unitario) <= ZERO:
            raise ValueError("O produto deve ter quantidade e preço de venda positivos.")
        if self.custo_unitario is not None and decimal(self.custo_unitario) < ZERO:
            raise ValueError("Custo unitário não pode ser negativo.")
        if self.bruto <= ZERO:
            raise ValueError("O total do item não pode ser zero.")

    @property
    def bruto(self):
        return dinheiro(decimal(self.quantidade) * decimal(self.preco_unitario))


@dataclass(frozen=True)
class Contexto:
    empresa: str
    canal: str
    agora: datetime
    grupos_clientes: frozenset[str] = frozenset()
    formas_pagamento: frozenset[str] = frozenset()
    cupom: str = ""
    cliente_id: str = ""  # ID comercial interno validado pelo adaptador, nunca CPF/e-mail

    def __post_init__(self):
        _data(self.agora)
        if not self.empresa or self.canal not in CANAIS:
            raise ValueError("Empresa ou canal inválido.")


@dataclass(frozen=True)
class Beneficio:
    campanha: str
    regra: str
    item: str
    quantidade: Decimal
    desconto: Decimal


@dataclass(frozen=True)
class Brinde:
    campanha: str
    regra: str
    item: str
    produto: str
    quantidade: Decimal
    quantidade_elegivel: Decimal


@dataclass(frozen=True)
class Resultado:
    bruto: Decimal
    liquido: Decimal
    descontos: tuple[Beneficio, ...]
    brindes: tuple[Brinde, ...]
    totais_itens: dict[str, Decimal]
    alertas: tuple[str, ...]

    @property
    def desconto(self):
        return dinheiro(self.bruto - self.liquido)


def _elegivel(c: Campanha, ctx: Contexto, bruto: Decimal):
    return (
        c.empresa == ctx.empresa and c.situacao(ctx.agora) == "ativa"
        and ctx.canal in c.canais and bruto >= decimal(c.valor_minimo_pedido)
        and (not c.exige_cliente_identificado or bool(ctx.cliente_id))
        and (not c.grupos_clientes or bool(c.grupos_clientes & ctx.grupos_clientes))
        # Pagamento misto só qualifica se todas as formas estiverem elegíveis.
        and (not c.formas_pagamento or bool(ctx.formas_pagamento) and ctx.formas_pagamento <= c.formas_pagamento)
        and (not c.cupom or c.cupom.strip().casefold() == ctx.cupom.strip().casefold())
    )


def _desconto(regra: Regra, unitario: Decimal, qtd: Decimal) -> Decimal:
    if regra.tipo == "percentual":
        return dinheiro(unitario * qtd * decimal(regra.valor) / CEM)
    if regra.tipo == "valor":
        return dinheiro(min(unitario, decimal(regra.valor)) * qtd)
    if regra.tipo == "preco":
        return dinheiro(max(ZERO, unitario - decimal(regra.valor)) * qtd)
    if regra.tipo == "progressivo":
        return dinheiro((qtd // Decimal(regra.leve)) * Decimal(regra.leve - regra.pague) * unitario)
    return ZERO


def _faixas(regra: Regra, unitario: Decimal, qtd: Decimal) -> tuple[Decimal, Decimal]:
    """Retorna unidades beneficiadas e desconto. No excedente, o mínimo
    é fronteira exclusiva: em 5 exatas nenhuma unidade ultrapassou 5."""
    niveis = [(decimal(q), decimal(p)) for q, p in regra.faixas]
    if regra.modo_faixas == "todas":
        elegiveis = [p for q, p in niveis if qtd >= q]
        return (qtd, dinheiro(qtd * unitario * elegiveis[-1] / CEM)) if elegiveis else (ZERO, ZERO)
    beneficiadas = desconto = ZERO
    for pos, (minimo, percentual) in enumerate(niveis):
        teto = niveis[pos + 1][0] if pos + 1 < len(niveis) else qtd
        unidades = max(ZERO, min(qtd, teto) - minimo)
        beneficiadas += unidades
        desconto += unidades * unitario * percentual / CEM
    return beneficiadas, dinheiro(desconto)


def simular(itens: list[Item], regras: list[Regra], ctx: Contexto,
            *, saldo_limites: dict[str, Decimal] | None = None) -> Resultado:
    """Preço final por item; conflito resolvido por prioridade, especificidade e ID.

    Uma campanha não acumula duas de suas regras no mesmo item. Campanhas distintas
    só acumulam se ambas permitirem. Saldo finito deve ser fornecido explicitamente;
    se estiver ausente (inclusive offline), a regra com limite não é aplicada.
    """
    if len({i.id for i in itens}) != len(itens):
        raise ValueError("Identificadores de itens duplicados.")
    if len({r.id for r in regras}) != len(regras):
        raise ValueError("Identificadores de regras duplicados.")
    bruto = sum((i.bruto for i in itens), ZERO)
    totais = {i.id: i.bruto for i in itens}
    saldos = dict(saldo_limites or {})
    beneficios, brindes, alertas = [], [], []
    aplicadas: dict[str, list[Campanha]] = {i.id: [] for i in itens}
    # Uma campanha acumulável não pode revogar o piso acordado por uma
    # campanha anterior. Guarda o maior piso unitário efetivamente aplicado.
    pisos_aplicados = {i.id: ZERO for i in itens}
    # Para evitar um produto ter a regra de categoria e de produto somadas,
    # a específica precede a genérica na mesma prioridade.
    ordenadas = sorted(regras, key=lambda r: (-r.campanha.prioridade, r.campanha.id, not bool(r.produto), r.id))
    for r in ordenadas:
        c = r.campanha
        if not _elegivel(c, ctx, bruto):
            continue
        for i in itens:
            if i.bloqueado:
                continue
            if not (r.produto and r.produto == i.produto or r.categoria and r.categoria == i.categoria):
                continue
            qtd = decimal(i.quantidade)
            if qtd < decimal(r.quantidade_minima):
                continue
            anteriores = aplicadas[i.id]
            if any(x.id == c.id or not (x.acumulavel and c.acumulavel) for x in anteriores):
                continue
            if r.limite_itens is not None and r.tipo != "faixas":
                qtd = min(qtd, decimal(r.limite_itens), max(ZERO, decimal(saldos.get(r.id, ZERO))))
            if qtd < decimal(r.quantidade_minima):
                continue
            if r.tipo == "brinde":
                # Entrega ao integrador, não cria linha de valor zero.
                brindes.append(Brinde(c.id, r.id, i.id, r.produto_brinde, decimal(r.quantidade_brinde), qtd))
            else:
                unitario = totais[i.id] / decimal(i.quantidade)
                if r.tipo == "faixas":
                    qtd, desconto = _faixas(r, unitario, qtd)
                    # Não promover parcialmente uma faixa: cota insuficiente
                    # rejeita o benefício integral, sem alterar a próxima regra.
                    if r.limite_itens is not None and qtd > min(
                            decimal(r.limite_itens), max(ZERO, decimal(saldos.get(r.id, ZERO)))):
                        continue
                else:
                    desconto = _desconto(r, unitario, qtd)
                if desconto <= ZERO:
                    continue
                novo = dinheiro(totais[i.id] - desconto)
                piso = decimal(r.preco_minimo)
                if decimal(r.margem_minima):
                    if i.custo_unitario is None:
                        alertas.append(f"{r.id}:{i.id}:custo_ausente")
                        continue
                    piso = max(piso, decimal(i.custo_unitario) / (1 - decimal(r.margem_minima) / CEM))
                # Margem e preço mínimo são avaliados sobre TODAS as unidades
                # da linha e preservados também após descontos cumulativos.
                piso = max(piso, pisos_aplicados[i.id])
                if novo <= ZERO or novo < piso * decimal(i.quantidade):
                    alertas.append(f"{r.id}:{i.id}:preco_minimo")
                    continue
                totais[i.id] = novo
                pisos_aplicados[i.id] = piso
                beneficios.append(Beneficio(c.id, r.id, i.id, qtd, desconto))
            aplicadas[i.id].append(c)
            if r.limite_itens is not None:
                saldos[r.id] = decimal(saldos.get(r.id, ZERO)) - qtd
    return Resultado(dinheiro(bruto), dinheiro(sum(totais.values(), ZERO)), tuple(beneficios),
                     tuple(brindes), totais, tuple(alertas))
