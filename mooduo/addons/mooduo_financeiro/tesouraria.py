"""Lançamentos de tesouraria sem tela própria (backend): liquidação de cartão, transferência entre contas e as linhas
do extrato bancário que não são baixa de título (tarifa, IOF, juros, rendimento, repasse da operadora).

A baixa de fatura pelo extrato já existe (conciliação); aqui fica o resto do extrato. Cada função é idempotente pela
``ref`` do lançamento (``auto:<regra>:<chave>``) e grava débito e crédito pelas regras contábeis da empresa.
"""
from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from decimal import Decimal

from mooduo.orm import Filter

from . import lancamentos_auto as L

log = logging.getLogger(__name__)
ZERO = Decimal("0")


class TesourariaErro(ValueError):
    """Lançamento de tesouraria recusado: a mensagem diz o que corrigir."""


def _conta_bancaria(env, conta_bancaria_id):
    """Conta do plano de uma conta bancária (fin.conta_bancaria)."""
    if not conta_bancaria_id:
        return None
    cb = env["fin.conta_bancaria"].browse([conta_bancaria_id])
    if not cb or not cb.conta_id:
        raise TesourariaErro("A conta bancária não tem conta contábil. Escolha a conta no cadastro dela.")
    return env["fin.conta"].browse([cb.conta_id])


# --------------------------------------------------------------------------- cartão
def liquidar_cartao(env, tipo: str, valor_bruto, valor_liquido, *, chave, data=None, conta_bancaria_id=None,
                    antecipacao=ZERO):
    """Repasse da operadora: o banco recebe o líquido, a taxa (MDR) vira despesa e o a receber da operadora baixa
    pelo bruto. ``antecipacao`` é o deságio da antecipação (dentro da diferença bruto − líquido)."""
    credito = tipo != "debito"
    bruto, liquido, antecipa = L._d(valor_bruto), L._d(valor_liquido), L._d(antecipacao)
    if liquido <= 0 or bruto < liquido:
        raise TesourariaErro("Informe o valor líquido recebido e o bruto da venda (o bruto não pode ser menor).")
    taxa = bruto - liquido - antecipa
    if taxa < 0:
        raise TesourariaErro("O deságio da antecipação é maior que a diferença entre o bruto e o líquido.")
    regra_rep = "repasse_cartao_credito" if credito else "repasse_cartao_debito"
    regra_taxa = "taxa_cartao_credito" if credito else "taxa_cartao_debito"
    banco, a_receber = L.contas(env, regra_rep)
    banco = _conta_bancaria(env, conta_bancaria_id) or banco
    despesa_taxa = L.contas(env, regra_taxa)[0]
    despesa_ant = L.contas(env, "antecipacao_recebiveis")[0]
    if banco is None or a_receber is None:
        raise TesourariaErro("Configure as contas do repasse do cartão em Financeiro › Regras contábeis.")
    rotulo = f"Repasse cartão de {'crédito' if credito else 'débito'}"
    partidas = [(banco, liquido, ZERO, rotulo), (despesa_taxa, taxa, ZERO, f"Taxa da operadora — {rotulo}"),
                (despesa_ant, antecipa, ZERO, f"Antecipação de recebíveis — {rotulo}"),
                (a_receber, ZERO, bruto, rotulo)]
    return L.lancar_partidas(env, L.referencia("liquidacao_cartao", chave), partidas, data=data, narracao=rotulo)


# --------------------------------------------------------------------------- transferência
def transferir(env, origem_id, destino_id, valor, *, data=None, chave=None, historico: str | None = None):
    """Transferência entre contas bancárias (ou caixa) da empresa: destino contra origem, sem resultado.

    ``origem_id``/``destino_id`` são ``fin.conta_bancaria``; a palavra ``"caixa"`` usa a conta do caixa geral."""
    valor = L._d(valor)
    if valor <= 0:
        raise TesourariaErro("Informe um valor maior que zero.")
    if origem_id == destino_id:
        raise TesourariaErro("A conta de origem e a de destino são a mesma.")

    def conta(x):
        if x == "caixa":
            return L.contas(env, "deposito_caixa_banco")[1]
        return _conta_bancaria(env, x)

    origem, destino = conta(origem_id), conta(destino_id)
    if origem is None or destino is None:
        raise TesourariaErro("Escolha a conta de origem e a de destino.")
    codigo = "deposito_caixa_banco" if origem_id == "caixa" else "transferencia_contas"
    rotulo = historico or ("Depósito do caixa no banco" if origem_id == "caixa" else "Transferência entre contas")
    return L.lancar_partidas(env, L.referencia(codigo, chave or uuid.uuid4()),
                             [(destino, valor, ZERO, rotulo), (origem, ZERO, valor, rotulo)], data=data, narracao=rotulo)


# --------------------------------------------------------------------------- extrato bancário
SAIDA = {"tarifa_bancaria", "tarifa_boleto", "iof", "juros_pagos", "multa_paga", "adiantamento_fornecedor"}
ENTRADA = {"rendimento_aplicacao", "juros_recebidos", "multa_recebida", "adiantamento_cliente"}
CARTAO = {"repasse_cartao_credito", "repasse_cartao_debito"}
AUTOMATICAS = {"tarifa_bancaria", "tarifa_boleto", "iof", "rendimento_aplicacao"}   # sem dúvida pelo texto
OPERADORAS = ("CIELO", "REDECARD", "REDE ", "STONE", "GETNET", "PAGSEGURO", "PAGBANK", "SIPAG", "SAFRAPAY",
              "MERCADO PAGO", "MERCADOPAGO", "SUMUP", "VERO ", "BIN ", "TON ", "INFINITEPAY", "CAPPTA")
PADROES = [  # (sentido, regex no texto sem acento em maiúsculas, regra)
    ("debito", r"\bIOF\b", "iof"),
    ("debito", r"TARIFA.*(COBRANCA|BOLETO)|TAR\.? ?COBR|LIQ\.? ?BOLETO", "tarifa_boleto"),
    ("debito", r"\bTARIFA|\bTAR\b|\bTAR\.|CESTA|PACOTE ?(DE )?SERV|MENSALIDADE|MANUT(ENCAO)? ?(DE )?CONTA", "tarifa_bancaria"),
    ("debito", r"\bMULTA\b", "multa_paga"),
    ("debito", r"\bJUROS\b|ENCARGOS|CHEQUE ESPECIAL", "juros_pagos"),
    ("credito", r"RENDIMENTO|\bREND\b|REMUNERACAO|RENTAB", "rendimento_aplicacao"),
    ("credito", r"\bJUROS\b", "juros_recebidos"),
]


def _texto(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " " + re.sub(r"\s+", " ", s.upper()).strip() + " "


def classificar(descricao: str | None, tipo: str) -> str | None:
    """Regra contábil sugerida para a linha do extrato pelo texto e o sentido; ``None`` se não dá para saber."""
    t = _texto(descricao)
    if tipo == "credito" and any(op in t for op in OPERADORAS):
        return "repasse_cartao_debito" if re.search(r"\bDEB|DEBITO|MAESTRO|ELECTRON", t) else "repasse_cartao_credito"
    for sentido, padrao, regra in PADROES:
        if sentido == tipo and re.search(padrao, t):
            return regra
    return None


def lancar_linha(env, linha_id, regra: str | None = None, *, valor_bruto=None, conta_destino_id=None,
                 conta_id=None):
    """Lança uma linha do extrato que não é baixa de título e a marca como conciliada.

    ``regra``: uma das regras de tesouraria (sem ela, a sugerida pelo texto). Repasse de cartão aceita o
    ``valor_bruto`` para lançar a taxa; ``"transferencia"`` pede ``conta_destino_id`` (a outra conta bancária) e
    ``"outra"`` pede ``conta_id`` (a conta do plano da contrapartida)."""
    if "fin.extrato_bancario" not in env:
        raise TesourariaErro("O extrato bancário não está instalado.")
    linha = env["fin.extrato_bancario"].browse([linha_id])
    if not linha:
        raise TesourariaErro("Linha do extrato não encontrada.")
    if linha.conciliado:
        return env["fin.movimento"].browse([linha.movimento_id]) if linha.movimento_id else None
    regra = regra or classificar(linha.descricao, linha.tipo)
    if not regra:
        raise TesourariaErro("Não deu para reconhecer esta linha pelo texto. Escolha a regra (tarifa, IOF, juros…).")
    valor = abs(L._d(linha.valor))
    entrada = linha.tipo == "credito"
    banco = _conta_bancaria(env, linha.conta_bancaria_id)
    chave = f"extrato:{linha.id}"
    rotulo = f"{L._descricao(regra) if regra not in ('transferencia', 'outra') else 'Extrato'} — {linha.descricao or ''}".strip(" —")
    if regra in CARTAO:
        if not entrada:
            raise TesourariaErro("Repasse de cartão é crédito na conta.")
        mov = liquidar_cartao(env, "debito" if regra == "repasse_cartao_debito" else "credito",
                              valor_bruto or valor, valor, chave=chave, data=linha.data,
                              conta_bancaria_id=linha.conta_bancaria_id)
    elif regra == "transferencia":
        if not conta_destino_id:
            raise TesourariaErro("Escolha a outra conta da transferência.")
        origem, destino = (conta_destino_id, linha.conta_bancaria_id) if entrada else (linha.conta_bancaria_id, conta_destino_id)
        mov = transferir(env, origem, destino, valor, data=linha.data, chave=chave, historico=linha.descricao)
    else:
        if regra == "outra":
            if not conta_id:
                raise TesourariaErro("Escolha a conta da contrapartida.")
            outra = env["fin.conta"].browse([conta_id])
        elif regra in SAIDA and not entrada:
            outra = L.contas(env, regra)[0]
        elif regra in ENTRADA and entrada:
            outra = L.contas(env, regra)[1]
        else:
            raise TesourariaErro("Essa regra não combina com o sentido da linha (entrada ou saída).")
        if outra is None:
            raise TesourariaErro(f"Configure as contas da regra {regra} em Financeiro › Regras contábeis.")
        partidas = [(banco, valor, ZERO, rotulo), (outra, ZERO, valor, rotulo)] if entrada else \
            [(outra, valor, ZERO, rotulo), (banco, ZERO, valor, rotulo)]
        mov = L.lancar_partidas(env, L.referencia(regra, chave), partidas, data=linha.data, narracao=rotulo,
                                parceiro_id=linha.parceiro_id or None)
    if mov is None:
        raise TesourariaErro("Nada foi lançado: confira as contas da regra.")
    if "fin.conciliacao_bancaria" in env:
        env["fin.conciliacao_bancaria"].create({"extrato_id": linha.id, "movimento_id": mov.id, "estado": "confirmada",
                                                "regra": regra, "confianca": 100, "diferenca": 0})
    linha.write({"conciliado": True, "movimento_id": mov.id})
    if linha.extrato_id:
        aberto = env["fin.extrato_bancario"].search(Filter.and_(
            Filter.eq("extrato_id", linha.extrato_id), Filter.eq("conciliado", False)), limit=1)
        ext = env["fin.extrato"].browse([linha.extrato_id])
        if not aberto and ext and ext.estado != "conciliado":
            ext.write({"estado": "conciliado"})
    return mov


def lancar_extrato_automatico(env, extrato) -> int:
    """Lança sozinho só o que o texto não deixa dúvida (tarifa, tarifa de boleto, IOF, rendimento). O resto espera."""
    feitas = 0
    for linha in env["fin.extrato_bancario"].search(Filter.and_(
            Filter.eq("extrato_id", extrato.id), Filter.eq("conciliado", False)), order="data, id", limit=10000):
        regra = classificar(linha.descricao, linha.tipo)
        if regra not in AUTOMATICAS:
            continue
        try:
            with env.conn.transaction():
                lancar_linha(env, linha.id, regra)
                feitas += 1
        except TesourariaErro as exc:
            log.info("extrato %s: linha %s não lançada (%s)", extrato.id, linha.id, exc)
    return feitas
