"""Contas padrão por movimentação (regras contábeis) e por tipo de produto.

Cada movimentação do sistema (venda, devolução, compra, frete, imposto, estoque, caixa do PDV, cartão, boleto, folha…)
tem uma regra por empresa com a conta de débito e a de crédito. A regra vem do plano de contas padrão (as contas que
faltam entram no plano compartilhado, com código coerente com a estrutura) e a empresa pode ajustar cada uma em
Financeiro › Configurações › Regras contábeis.

* ``regime``: ``todos`` vale para qualquer empresa; ``simples`` só para Simples Nacional/MEI (sem crédito de ICMS, PIS e
  COFINS, imposto pelo DAS); ``normal`` para Lucro Presumido e Lucro Real; ``presumido`` e ``real`` só quando os dois
  diferem (PIS/COFINS cumulativo no Presumido, sem crédito; não cumulativo no Real, com crédito). A busca vai do mais
  específico ao mais geral: presumido/real → normal → todos.
* ``lancamento``: ``automatico`` = o sistema já lança hoje; ``configurada`` = só a conta está definida, o lançamento
  ainda não existe (ou depende do módulo de folha, de conciliação de cartão etc.).
* O estoque segue o **inventário permanente** (NBC TG 16): a compra debita o estoque e a venda baixa o estoque pelo
  custo contra o CMV. A resolução da conta de uma linha é: conta da própria linha → tipo do produto → regra da empresa.

O padrão é gravado só onde a regra ainda não existe e onde o campo do tipo está vazio: nunca sobrescreve o que o
contador já ajustou nem reescreve lançamento antigo.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import NamedTuple

from mooduo.orm import Filter

from . import aliquotas_pis_cofins as _aliq

log = logging.getLogger("mooduo.financeiro.regras")

SIMPLES = ("simples", "simples_excesso", "mei")

PRESUMIDO, REAL = "presumido", "real"

REGIMES = [("todos", "Todos os regimes"), ("simples", "Simples Nacional / MEI"),
           ("normal", "Lucro Presumido / Real"), (PRESUMIDO, "Lucro Presumido (cumulativo)"),
           (REAL, "Lucro Real (não cumulativo)")]

# PIS e COFINS sobre a receita (Leis 9.718/98 e 10.637/02, 10.833/03): (PIS %, COFINS %), da tabela com vigência
# (data/aliquotas_pis_cofins.csv). O dicionário fica para quem já o importava; a conta usa ``aliquotas_pis_cofins``.
ALIQUOTAS_PIS_COFINS = {PRESUMIDO: _aliq.par(PRESUMIDO), REAL: _aliq.par(REAL)}
LANCAMENTOS = [("automatico", "Já lança"), ("configurada", "Só configurada")]


# --------------------------------------------------------------------------- contas que podem faltar no plano padrão
# Contas que o faturamento cria na primeira vez que usa (servico.conta) e que o plano padrão deliberadamente não traz:
# o plano só leva conta de plano, não de cliente, banco ou comissão. Existem em quem já vendeu; se ainda não existem,
# a regra fica sem conta e ``contas_da_regra`` procura pelo código na hora de usar.
CONTAS_SOB_DEMANDA = frozenset({"1.1.02.001.001", "1.1.01.002.001", "2.1.04.001.001", "2.1.04.001.002", "4.2.01.001.001"})


class NovaConta(NamedTuple):
    codigo: str
    nome: str
    tipo: str
    conciliavel: bool = False


CONTAS_NOVAS: tuple[NovaConta, ...] = (
    NovaConta("1.1.01.001.001", "CAIXA GERAL", "asset_cash", True),
    NovaConta("1.1.01.001.002", "CAIXA DO PDV (GAVETA)", "asset_cash", True),
    NovaConta("1.1.02.002.001", "CARTÕES DE CRÉDITO A RECEBER (OPERADORAS)", "asset_current", True),
    NovaConta("1.1.02.002.002", "CARTÕES DE DÉBITO A RECEBER (OPERADORAS)", "asset_current", True),
    NovaConta("1.1.02.007.014", "PIS A RECUPERAR", "asset_current"),
    NovaConta("1.1.02.007.015", "COFINS A RECUPERAR", "asset_current"),
    NovaConta("1.1.02.007.016", "IPI A RECUPERAR", "asset_current"),
    NovaConta("1.1.02.008.003", "ESTOQUE DE MATÉRIA-PRIMA", "asset_current"),
    NovaConta("1.1.02.008.004", "ESTOQUE DE EMBALAGENS", "asset_current"),
    NovaConta("1.1.02.008.005", "ESTOQUE DE PRODUTOS EM ELABORAÇÃO", "asset_current"),
    NovaConta("1.1.02.008.006", "ESTOQUE DE PRODUTOS ACABADOS", "asset_current"),
    NovaConta("1.1.02.008.007", "ESTOQUE DE SUBPRODUTOS", "asset_current"),
    NovaConta("1.1.02.008.008", "ESTOQUE DE PRODUTOS INTERMEDIÁRIOS", "asset_current"),
    NovaConta("1.1.02.008.009", "ESTOQUE DE OUTROS INSUMOS", "asset_current"),
    NovaConta("2.1.01.005.017", "SIMPLES NACIONAL (DAS) A RECOLHER", "liability_current"),
    NovaConta("2.1.01.005.018", "IBS A RECOLHER", "liability_current"),
    NovaConta("2.1.01.005.019", "CBS A RECOLHER", "liability_current"),
    NovaConta("3.1.01.001.009", "RECEITA COM VENDAS DE PRODUTOS INDUSTRIALIZADOS", "income"),
    NovaConta("3.1.01.001.010", "RECEITA DE FRETES E DESPESAS ACESSÓRIAS COBRADAS", "income"),
    NovaConta("3.2.03.001.007", "(-) SIMPLES NACIONAL (DAS)", "expense_direct_cost"),
    NovaConta("3.2.03.001.008", "(-) IBS", "expense_direct_cost"),
    NovaConta("3.2.03.001.009", "(-) CBS", "expense_direct_cost"),
    NovaConta("3.1.01.001.011", "RECEITA DE TAXA DE SERVIÇO (COMANDAS)", "income"),
    NovaConta("3.3.03.001.007", "GANHOS EM INVENTÁRIO DE ESTOQUE", "income"),
    NovaConta("3.3.03.001.008", "SOBRA DE CAIXA", "income"),
    NovaConta("4.1.01.001.005", "(-) CPV - CUSTO DOS PRODUTOS VENDIDOS", "expense_direct_cost"),
    NovaConta("5.1.01.001.055", "OUTRAS DESPESAS OPERACIONAIS", "expense"),
    NovaConta("5.1.01.001.056", "QUEBRA DE CAIXA (DIFERENÇA NEGATIVA)", "expense"),
    NovaConta("5.1.01.001.057", "PERDA DE ESTOQUE POR VENCIMENTO OU DETERIORAÇÃO", "expense"),
    NovaConta("5.1.01.001.058", "PERDA DE ESTOQUE POR ROUBO OU FURTO", "expense"),
)


# --------------------------------------------------------------------------- regras por movimentação
class Regra(NamedTuple):
    codigo: str
    grupo: str
    nome: str
    regime: str
    debito: str | None
    credito: str | None
    lancamento: str
    justificativa: str


# atalhos de conta (código do plano)
CLIENTES = "1.1.02.001.001"
FORNECEDORES = "2.1.01.002.003"
BANCO = "1.1.01.002.001"
CAIXA = "1.1.01.001.001"
CAIXA_PDV = "1.1.01.001.002"
CARTAO_CREDITO = "1.1.02.002.001"
CARTAO_DEBITO = "1.1.02.002.002"
ESTOQUE = "1.1.02.008.001"
ICMS_RECUPERAR = "1.1.02.007.001"
A, C = "automatico", "configurada"

REGRAS: tuple[Regra, ...] = (
    # ---- Venda
    Regra("venda_mercadoria", "Venda", "Venda de mercadoria (NFC-e/NF-e)", "todos", CLIENTES, "3.1.01.001.001", A,
          "Receita bruta reconhecida na emissão, por competência (Lei 6.404, art. 187); a contrapartida é Clientes. "
          "A conta de receita vem do tipo do produto."),
    Regra("venda_servico", "Venda", "Prestação de serviço (OS/NFS-e)", "todos", CLIENTES, "3.1.01.001.002", A,
          "Receita de serviço no grupo próprio, para a DRE separar serviço de mercadoria e o ISS ter base."),
    Regra("venda_industrializado", "Venda", "Venda de produto acabado/industrializado", "todos", CLIENTES,
          "3.1.01.001.009", A, "Receita de produto fabricado, separada da revenda (IPI e custo de produção)."),
    Regra("venda_imobilizado", "Venda", "Venda de ativo imobilizado", "todos", CLIENTES, "3.1.01.001.007", A,
          "Alienação de bem do imobilizado é receita eventual, fora do faturamento recorrente."),
    Regra("cmv_venda", "Venda", "CMV: baixa do estoque pelo custo na venda", "todos", "4.1.01.001.001", ESTOQUE, A,
          "Inventário permanente (NBC TG 16): a venda baixa o estoque pelo custo e reconhece o CMV no mesmo lançamento."),
    Regra("cpv_venda_industrializado", "Venda", "CPV: baixa do produto acabado", "todos", "4.1.01.001.005",
          "1.1.02.008.006", A, "Custo do produto fabricado vendido (CPV), contra o estoque de produtos acabados."),
    Regra("cpv_baixa_imobilizado", "Venda", "Baixa do imobilizado vendido", "todos", "4.1.01.001.004",
          "1.2.01.003.003", A, "Custo de aquisição do bem baixado na venda (CPV de imobilizado)."),
    Regra("csv_servico", "Venda", "Custo do serviço prestado (material aplicado)", "todos", "4.1.01.001.002", ESTOQUE, C,
          "Material consumido na OS é custo do serviço (CSV), baixado do estoque."),
    Regra("desconto_incondicional_venda", "Venda", "Desconto incondicional concedido na nota", "todos",
          "3.2.02.001.001", CLIENTES, C,
          "Deduz da receita bruta (CPC 47). Hoje o desconto reduz o preço da linha e a receita já sai líquida."),
    Regra("devolucao_venda", "Venda", "Devolução de venda", "todos", "3.2.01.001.001", CLIENTES, A,
          "Dedução da receita bruta na DRE (não estorna a receita): mantém visível o volume devolvido."),
    Regra("devolucao_venda_estoque", "Venda", "Devolução de venda: volta do estoque e do CMV", "todos", ESTOQUE,
          "4.1.01.001.001", A, "A mercadoria devolvida volta ao estoque pelo custo e o CMV é revertido."),
    Regra("cancelamento_venda", "Venda", "Cancelamento de venda", "todos", "3.2.01.001.002", CLIENTES, C,
          "Dedução de receita por cancelamento. Hoje o cancelamento gera estorno espelhado do lançamento original."),
    Regra("frete_cobrado_venda", "Venda", "Frete, seguro e outras despesas cobradas do cliente", "todos", CLIENTES,
          "3.1.01.001.010", C, "Despesa acessória cobrada na nota integra a receita bruta (separada da mercadoria)."),
    Regra("frete_pago_venda", "Venda", "Frete sobre vendas pago a transportadora", "todos", "5.1.01.001.018",
          FORNECEDORES, C, "Frete de entrega (CIF) é despesa de venda, não custo da mercadoria."),
    Regra("comissao_venda", "Venda", "Comissão de vendedor (provisão)", "todos", "4.2.01.001.001",
          "2.1.04.001.001", A, "Despesa reconhecida na venda (competência), com provisão a pagar ao vendedor."),
    Regra("comissao_compra", "Venda", "Comissão de comprador (provisão)", "todos", "4.2.01.001.001",
          "2.1.04.001.002", A, "Despesa de comissão sobre compra, provisionada até o pagamento."),
    Regra("comissao_pagamento", "Venda", "Fatura de comissão: baixa da provisão", "todos", "2.1.04.001.001",
          FORNECEDORES, A, "A provisão vira conta a pagar ao beneficiário, sem passar de novo pelo resultado."),
    # ---- Impostos sobre a venda
    Regra("icms_venda", "Impostos sobre a venda", "ICMS próprio da venda", "normal", "3.2.03.001.004",
          "2.1.01.005.001", A, "Imposto sobre a venda deduz a receita bruta; o saldo vai para ICMS a recolher (apuração mensal)."),
    Regra("icms_st_venda", "Impostos sobre a venda", "ICMS-ST retido como substituto tributário", "normal", CLIENTES,
          "2.1.01.005.003", A, "O ST é cobrado do cliente por conta do Estado: passivo, não receita nem despesa."),
    Regra("icms_st_venda", "Impostos sobre a venda", "ICMS-ST retido como substituto tributário", "simples", CLIENTES,
          "2.1.01.005.003", A, "No Simples o ST retido como substituto fica fora do DAS: cobrado do cliente, recolhido em guia própria."),
    Regra("pis_venda", "Impostos sobre a venda", "PIS sobre a venda", "normal", "3.2.03.001.002", "2.1.01.005.006", A,
          "Dedução da receita; PIS a recolher na apuração mensal (cumulativo no Presumido, não cumulativo no Real)."),
    Regra("cofins_venda", "Impostos sobre a venda", "COFINS sobre a venda", "normal", "3.2.03.001.003",
          "2.1.01.005.008", A, "Dedução da receita; COFINS a recolher na apuração mensal."),
    Regra("ipi_venda", "Impostos sobre a venda", "IPI destacado na venda", "normal", CLIENTES, "2.1.01.005.015", A,
          "IPI é cobrado do cliente e repassado à União: não compõe a receita."),
    Regra("ibs_venda", "Impostos sobre a venda", "IBS destacado na venda (Reforma Tributária)", "normal",
          "3.2.03.001.008", "2.1.01.005.018", A,
          "IBS do total da nota (IBSCBSTot/vIBS) deduz a receita bruta e fica provisionado a recolher na apuração "
          "mensal, exceto o destaque de teste em janeiro e fevereiro de 2027. "
          "No Simples Nacional não se provisiona IBS separado: o imposto está no DAS e a nota do CRT 1/2 nem "
          "gera o grupo IBS/CBS."),
    Regra("cbs_venda", "Impostos sobre a venda", "CBS destacada na venda (Reforma Tributária)", "normal",
          "3.2.03.001.009", "2.1.01.005.019", A,
          "CBS do total da nota (IBSCBSTot/vCBS) deduz a receita bruta e fica provisionada a recolher na apuração "
          "mensal, exceto o destaque de teste em janeiro e fevereiro de 2027. "
          "No Simples Nacional não se provisiona CBS separada: o imposto está no DAS."),
    Regra("issqn_venda", "Impostos sobre a venda", "ISSQN da prestação de serviço", "normal", "3.2.03.001.001",
          "2.1.01.005.013", A, "Dedução da receita de serviço; ISSQN a recolher ao município."),
    Regra("difal_venda", "Impostos sobre a venda", "DIFAL na venda interestadual a consumidor final", "todos",
          "5.1.03.002.002", "2.1.01.005.004", A,
          "Diferencial de alíquota devido ao Estado de destino; vale também para o Simples (fora do DAS)."),
    Regra("das_venda", "Impostos sobre a venda", "DAS do Simples Nacional sobre a receita", "simples",
          "3.2.03.001.007", "2.1.01.005.017", A,
          "No Simples há um só imposto (DAS) sobre a receita: sem ICMS, PIS e COFINS separados nem créditos."),
    Regra("irpj_provisao", "Impostos sobre a venda", "Provisão de IRPJ", "normal", "5.1.03.001.006", "2.1.01.005.010", C,
          "Imposto sobre o lucro: despesa do período com a provisão trimestral a recolher."),
    Regra("csll_provisao", "Impostos sobre a venda", "Provisão de CSLL", "normal", "5.1.03.001.007", "2.1.01.005.012", C,
          "Contribuição sobre o lucro: despesa do período com a provisão trimestral a recolher."),
    Regra("apuracao_icms", "Impostos sobre a venda", "Apuração: compensa ICMS a recuperar com o a recolher", "normal",
          "2.1.01.005.001", ICMS_RECUPERAR, A, "Na apuração o crédito de ICMS das compras abate o ICMS devido."),
    Regra("apuracao_pis", "Impostos sobre a venda", "Apuração: compensa PIS a recuperar", "normal", "2.1.01.005.006",
          "1.1.02.007.014", A, "Crédito não cumulativo (Lucro Real) abate o PIS devido."),
    Regra("apuracao_cofins", "Impostos sobre a venda", "Apuração: compensa COFINS a recuperar", "normal",
          "2.1.01.005.008", "1.1.02.007.015", A, "Crédito não cumulativo (Lucro Real) abate a COFINS devida."),
    Regra("apuracao_pis", "Impostos sobre a venda", "Apuração: compensa PIS a recuperar", PRESUMIDO, None, None, C,
          "Cumulativo: não há PIS a recuperar para compensar; recolhe 0,65% da receita."),
    Regra("apuracao_cofins", "Impostos sobre a venda", "Apuração: compensa COFINS a recuperar", PRESUMIDO, None, None, C,
          "Cumulativo: não há COFINS a recuperar para compensar; recolhe 3% da receita."),
    Regra("pagamento_das", "Impostos sobre a venda", "Pagamento do DAS", "simples", "2.1.01.005.017", BANCO, A,
          "O recolhimento baixa o DAS a recolher contra o banco."),
    Regra("pagamento_icms", "Impostos sobre a venda", "Pagamento do ICMS", "normal", "2.1.01.005.001", BANCO, A,
          "O recolhimento (GNRE/DAE) baixa o ICMS a recolher."),
    Regra("pagamento_pis", "Impostos sobre a venda", "Pagamento do PIS", "normal", "2.1.01.005.006", BANCO, A,
          "DARF baixa o PIS a recolher."),
    Regra("pagamento_cofins", "Impostos sobre a venda", "Pagamento da COFINS", "normal", "2.1.01.005.008", BANCO, A,
          "DARF baixa a COFINS a recolher."),
    Regra("pagamento_ipi", "Impostos sobre a venda", "Pagamento do IPI", "normal", "2.1.01.005.015", BANCO, A,
          "DARF baixa o IPI a recolher."),
    Regra("pagamento_ibs", "Impostos sobre a venda", "Pagamento do IBS", "normal", "2.1.01.005.018", BANCO, C,
          "O recolhimento baixa o IBS a recolher. A guia mensal do IBS ainda não é gerada pela apuração."),
    Regra("pagamento_cbs", "Impostos sobre a venda", "Pagamento da CBS", "normal", "2.1.01.005.019", BANCO, C,
          "O recolhimento baixa a CBS a recolher. A guia mensal da CBS ainda não é gerada pela apuração."),
    # ---- Compra
    Regra("compra_mercadoria", "Compra", "Compra de mercadoria para revenda (entrada de nota)", "todos", ESTOQUE,
          FORNECEDORES, A, "Estoque pelo custo de aquisição (NBC TG 16, item 10) contra Fornecedores."),
    Regra("compra_insumo", "Compra", "Compra de matéria-prima, embalagem ou insumo", "todos", "1.1.02.008.003",
          FORNECEDORES, A, "Insumo de produção fica em estoque próprio até ser consumido (o tipo do produto escolhe)."),
    Regra("compra_uso_consumo", "Compra", "Compra de material de uso e consumo", "todos", "5.1.01.001.024",
          FORNECEDORES, A, "Sem estoque: vai direto para a despesa (o tipo 07 não tem conta de estoque)."),
    Regra("compra_imobilizado", "Compra", "Compra de ativo imobilizado", "todos", "1.2.01.003.003", FORNECEDORES, A,
          "Bem durável vai para o imobilizado e depreciará; não é despesa do mês."),
    Regra("compra_servico_tomado", "Compra", "Serviço tomado de terceiros", "todos", "5.1.01.001.040", FORNECEDORES, A,
          "Serviço contratado é despesa do período por competência."),
    Regra("icms_credito_compra", "Compra", "Crédito de ICMS na compra", "normal", ICMS_RECUPERAR, ESTOQUE, A,
          "O ICMS recuperável sai do custo do estoque e vai para o ativo (NBC TG 16, item 11)."),
    Regra("icms_credito_compra", "Compra", "Crédito de ICMS na compra", "simples", None, None, A,
          "Simples Nacional não aproveita crédito de ICMS: o imposto da nota integra o custo."),
    Regra("pis_credito_compra", "Compra", "Crédito de PIS na compra", "normal", "1.1.02.007.014", ESTOQUE, A,
          "Só no Lucro Real (não cumulativo); no Presumido o regime é cumulativo e não há crédito."),
    Regra("pis_credito_compra", "Compra", "Crédito de PIS na compra", "simples", None, None, A,
          "Simples Nacional não aproveita crédito de PIS."),
    Regra("cofins_credito_compra", "Compra", "Crédito de COFINS na compra", "normal", "1.1.02.007.015", ESTOQUE, A,
          "Só no Lucro Real (não cumulativo); no Presumido não há crédito."),
    Regra("cofins_credito_compra", "Compra", "Crédito de COFINS na compra", "simples", None, None, A,
          "Simples Nacional não aproveita crédito de COFINS."),
    Regra("pis_credito_compra", "Compra", "Crédito de PIS na compra", PRESUMIDO, None, None, A,
          "Lucro Presumido é cumulativo (Lei 9.718/98): PIS da compra integra o custo, sem crédito."),
    Regra("cofins_credito_compra", "Compra", "Crédito de COFINS na compra", PRESUMIDO, None, None, A,
          "Lucro Presumido é cumulativo (Lei 9.718/98): COFINS da compra integra o custo, sem crédito."),
    Regra("ipi_credito_compra", "Compra", "Crédito de IPI na compra (indústria)", "normal", "1.1.02.007.016", ESTOQUE, C,
          "Contribuinte do IPI recupera o imposto; no comércio ele integra o custo."),
    Regra("icms_st_compra", "Compra", "ICMS-ST apurado na compra", "todos", ESTOQUE, "2.4.01.003.001", A,
          "O ST que o comprador recolhe aumenta o custo da mercadoria e fica provisionado até o pagamento."),
    Regra("icms_antecipacao_compra", "Compra", "ICMS antecipado na compra", "normal", ICMS_RECUPERAR,
          "2.4.01.003.002", A, "A antecipação é crédito para a apuração (ativo) contra a provisão a recolher."),
    Regra("icms_antecipacao_compra", "Compra", "ICMS antecipado na compra", "simples", ESTOQUE, "2.4.01.003.002", A,
          "No Simples a antecipação não gera crédito: é custo da mercadoria."),
    Regra("difal_compra", "Compra", "DIFAL na compra de outro Estado", "todos", ESTOQUE, "2.4.01.003.003", A,
          "Diferencial de alíquota devido pelo adquirente; integra o custo (uso e consumo vai à despesa tributária)."),
    Regra("frete_compra", "Compra", "Frete, seguro e outras despesas na compra", "todos", ESTOQUE, FORNECEDORES, A,
          "Gastos para trazer o estoque ao local de venda compõem o custo (NBC TG 16, item 11); entram rateados no item."),
    Regra("devolucao_compra", "Compra", "Devolução de compra ao fornecedor", "todos", FORNECEDORES, ESTOQUE, A,
          "Baixa o estoque pelo valor da compra e reduz a dívida com o fornecedor."),
    Regra("devolucao_compra_imposto", "Compra", "Devolução de compra: estorno dos impostos da compra", "normal",
          ESTOQUE, ICMS_RECUPERAR, A, "Na Devolução de Compra, tudo o que a compra lançou de imposto sobre o item é revertido na proporção devolvida: "
          "créditos de ICMS, PIS e COFINS (conforme o regime da época) e o ICMS ST, DIFAL ou antecipação apurados. Frete, "
          "seguro, outras despesas e IPI não recuperável já estão no valor do item e voltam com ele."),
    Regra("bonificacao_recebida", "Compra", "Bonificação recebida do fornecedor", "todos", ESTOQUE, "3.3.03.001.006", C,
          "Mercadoria recebida sem custo entra no estoque contra receita de bonificação."),
    # ---- Estoque
    Regra("inventario_sobra", "Estoque", "Ajuste de inventário: sobra", "todos", ESTOQUE, "3.3.03.001.007", A,
          "Sobra apurada na contagem aumenta o estoque contra ganho em inventário."),
    Regra("inventario_falta", "Estoque", "Ajuste de inventário: falta", "todos", "5.1.01.001.054", ESTOQUE, A,
          "Falta na contagem é perda operacional (baixa do estoque contra despesa)."),
    Regra("perda_avaria_validade", "Estoque", "Perda ou quebra de estoque", "todos", "5.1.01.001.054",
          ESTOQUE, A, "Perda normal é despesa do período (NBC TG 16, item 16); anormal pede análise do contador."),
    Regra("perda_vencimento", "Estoque", "Perda de estoque por vencimento ou deterioração", "todos", "5.1.01.001.057",
          ESTOQUE, A, "Mercadoria vencida ou deteriorada sai do estoque pelo custo médio contra despesa de perda."),
    Regra("perda_roubo_furto", "Estoque", "Perda de estoque por roubo ou furto", "todos", "5.1.01.001.058",
          ESTOQUE, A, "Mercadoria roubada ou furtada sai do estoque pelo custo médio contra despesa de perda."),
    Regra("estorno_credito_icms", "Estoque", "Estorno do crédito de ICMS da mercadoria perdida", "normal",
          "5.1.01.001.054", ICMS_RECUPERAR, A,
          "Perda, vencimento e roubo anulam o crédito de ICMS tomado na entrada (LC 87/96, art. 21, IV)."),
    Regra("estorno_credito_pis", "Estoque", "Estorno do crédito de PIS da mercadoria perdida", "real",
          "5.1.01.001.054", "1.1.02.007.014", A,
          "No Lucro Real, a perda também anula o crédito de PIS da entrada (Lei 10.637/02)."),
    Regra("estorno_credito_cofins", "Estoque", "Estorno do crédito de COFINS da mercadoria perdida", "real",
          "5.1.01.001.054", "1.1.02.007.015", A,
          "No Lucro Real, a perda também anula o crédito de COFINS da entrada (Lei 10.833/03)."),
    Regra("consumo_interno", "Estoque", "Consumo interno de mercadoria", "todos", "5.1.01.001.024", ESTOQUE, A,
          "Mercadoria usada pela própria empresa sai do estoque para a despesa de uso e consumo."),
    Regra("amostra_brinde", "Estoque", "Amostra grátis e brinde", "todos", "5.1.01.001.032", ESTOQUE, C,
          "Saída sem receita é despesa de marketing; o brinde pode ser indedutível (5.1.05)."),
    Regra("transferencia_filial_saida", "Estoque", "Transferência para outra filial: saída", "todos",
          "1.3.01.001.002", ESTOQUE, C, "Mercadoria em trânsito entre CNPJs: crédito a receber da filial, sem resultado."),
    Regra("transferencia_filial_entrada", "Estoque", "Transferência de outra filial: entrada", "todos", ESTOQUE,
          "2.3.01.001.002", C, "Entrada em estoque contra a obrigação com a filial remetente, sem resultado."),
    Regra("transferencia_deposito", "Estoque", "Transferência entre depósitos da mesma empresa", "todos", ESTOQUE,
          ESTOQUE, C, "Mesma conta de estoque nos dois lados: não há partida contábil, só movimento físico."),
    # ---- Financeiro
    Regra("recebimento_banco", "Financeiro", "Recebimento de cliente em banco (TED, depósito)", "todos", BANCO,
          CLIENTES, A, "Baixa Clientes contra o banco do diário escolhido na baixa."),
    Regra("recebimento_dinheiro", "Financeiro", "Recebimento de cliente em dinheiro", "todos", CAIXA, CLIENTES, A,
          "Baixa Clientes contra o caixa do diário de caixa escolhido na baixa."),
    Regra("recebimento_pix", "Financeiro", "Recebimento por PIX", "todos", BANCO, CLIENTES, A,
          "PIX cai direto na conta bancária: baixa Clientes contra o banco."),
    Regra("recebimento_boleto", "Financeiro", "Recebimento de boleto", "todos", BANCO, CLIENTES, A,
          "Liquidação do boleto baixa Clientes contra o banco."),
    Regra("tarifa_boleto", "Financeiro", "Tarifa de cobrança de boleto", "todos", "5.1.04.001.005", BANCO, A,
          "Custo de cobrança é despesa financeira."),
    Regra("recebimento_cartao_credito", "Financeiro", "Venda no cartão de crédito (a receber da operadora)", "todos",
          CARTAO_CREDITO, CLIENTES, A, "O direito passa a ser contra a operadora até o repasse (conciliação do cartão)."),
    Regra("recebimento_cartao_debito", "Financeiro", "Venda no cartão de débito (a receber da operadora)", "todos",
          CARTAO_DEBITO, CLIENTES, A, "Idem, com repasse em D+1."),
    Regra("repasse_cartao_credito", "Financeiro", "Repasse da operadora (crédito)", "todos", BANCO, CARTAO_CREDITO, A,
          "O depósito da operadora baixa o a receber."),
    Regra("repasse_cartao_debito", "Financeiro", "Repasse da operadora (débito)", "todos", BANCO, CARTAO_DEBITO, A,
          "O depósito da operadora baixa o a receber."),
    Regra("taxa_cartao_credito", "Financeiro", "Taxa da operadora (crédito)", "todos", "5.1.04.001.006", CARTAO_CREDITO,
          A, "O MDR é despesa financeira e reduz o a receber da operadora."),
    Regra("taxa_cartao_debito", "Financeiro", "Taxa da operadora (débito)", "todos", "5.1.04.001.006", CARTAO_DEBITO, A,
          "O MDR é despesa financeira e reduz o a receber da operadora."),
    Regra("antecipacao_recebiveis", "Financeiro", "Antecipação de recebíveis de cartão", "todos", "5.1.04.001.009",
          CARTAO_CREDITO, A, "Deságio da antecipação é despesa financeira."),
    Regra("pagamento_fornecedor", "Financeiro", "Pagamento a fornecedor", "todos", FORNECEDORES, BANCO, A,
          "Baixa Fornecedores contra o banco do diário escolhido na baixa."),
    Regra("juros_pagos", "Financeiro", "Juros pagos", "todos", "5.1.04.001.002", BANCO, A,
          "Despesa financeira; hoje usa a conta escolhida em Configurações › Financeiro."),
    Regra("multa_paga", "Financeiro", "Multa paga", "todos", "5.1.04.001.008", BANCO, A,
          "Multa contratual é despesa financeira (multa fiscal vai em 5.1.05, indedutível)."),
    Regra("juros_recebidos", "Financeiro", "Juros recebidos", "todos", BANCO, "3.4.01.001.001", A,
          "Receita financeira; hoje usa a conta escolhida em Configurações › Financeiro."),
    Regra("multa_recebida", "Financeiro", "Multa recebida", "todos", BANCO, "3.4.01.001.006", A,
          "Receita financeira de multa por atraso."),
    Regra("desconto_concedido_baixa", "Financeiro", "Desconto concedido na baixa", "todos", "5.1.04.001.003", CLIENTES,
          A, "Desconto condicional dado no recebimento é despesa financeira."),
    Regra("desconto_obtido_baixa", "Financeiro", "Desconto obtido na baixa", "todos", FORNECEDORES, "3.4.01.001.002",
          A, "Desconto condicional obtido no pagamento é receita financeira."),
    Regra("tarifa_bancaria", "Financeiro", "Tarifa bancária", "todos", "5.1.04.001.004", BANCO, A,
          "Tarifas do extrato são despesa financeira."),
    Regra("iof", "Financeiro", "IOF", "todos", "5.1.04.001.001", BANCO, A, "IOF sobre operação financeira."),
    Regra("rendimento_aplicacao", "Financeiro", "Rendimento de aplicação financeira", "todos", BANCO, "3.4.01.001.003",
          A, "Receita financeira."),
    Regra("adiantamento_cliente", "Financeiro", "Adiantamento recebido de cliente", "todos", BANCO, "2.1.01.002.001",
          A, "Obrigação de entregar a mercadoria: passivo, não receita."),
    Regra("adiantamento_fornecedor", "Financeiro", "Adiantamento pago a fornecedor", "todos", "1.1.02.004.001", BANCO,
          A, "Direito de receber a mercadoria: ativo."),
    Regra("deposito_caixa_banco", "Financeiro", "Depósito do caixa no banco", "todos", BANCO, CAIXA, A,
          "Transferência entre disponibilidades, sem resultado."),
    # ---- Caixa do PDV
    Regra("pdv_suprimento", "Caixa do PDV", "Suprimento e fundo de troco", "todos", CAIXA_PDV, CAIXA, A,
          "Dinheiro que sai do caixa geral para a gaveta, sem resultado."),
    Regra("pdv_sangria", "Caixa do PDV", "Sangria", "todos", CAIXA, CAIXA_PDV, A,
          "Dinheiro que sai da gaveta para o caixa geral (ou cofre), sem resultado."),
    Regra("pdv_recebimento_dinheiro", "Caixa do PDV", "Venda recebida em dinheiro no PDV", "todos", CAIXA_PDV,
          CLIENTES, A, "Venda do PDV sem fatura: o dinheiro da gaveta entra contra a receita (e o CMV baixa o estoque)."),
    Regra("pdv_recebimento_pix", "Caixa do PDV", "Venda recebida por PIX no PDV", "todos", BANCO, CLIENTES, A,
          "Venda do PDV sem fatura: o PIX entra no banco contra a receita."),
    Regra("pdv_recolhimento_fechamento", "Caixa do PDV", "Recolhimento do caixa no fechamento", "todos", CAIXA, CAIXA_PDV,
          A, "O dinheiro contado na gaveta volta ao caixa geral ao fechar; a gaveta zera, sem resultado."),
    Regra("pdv_quebra_falta", "Caixa do PDV", "Quebra de caixa: falta", "todos", "5.1.01.001.056", CAIXA_PDV, A,
          "Diferença negativa na conferência do fechamento é despesa operacional."),
    Regra("pdv_quebra_sobra", "Caixa do PDV", "Quebra de caixa: sobra", "todos", CAIXA_PDV, "3.3.03.001.008", A,
          "Diferença positiva na conferência do fechamento é receita eventual."),
    Regra("taxa_servico_comanda", "Caixa do PDV", "Taxa de serviço da comanda (restaurante)", "todos", CAIXA_PDV,
          "3.1.01.001.011", A, "A taxa de serviço recebida no caixa de comandas fica fora da fatura e da NFC-e; entra "
          "numa receita própria, separada da venda. O débito segue a forma de pagamento (gaveta, banco ou operadora)."),
    # ---- Pessoal e despesas
    Regra("salario", "Folha e despesas", "Salários", "todos", "5.1.02.001.002", "2.1.01.006.001", C,
          "Despesa de pessoal por competência. Não há módulo de folha: conta só configurada."),
    Regra("prolabore", "Folha e despesas", "Pró-labore", "todos", "5.1.02.001.001", "2.1.01.006.001", C,
          "Remuneração de sócio é despesa de pessoal."),
    Regra("inss_patronal", "Folha e despesas", "INSS patronal", "todos", "5.1.02.002.001", "2.1.01.007.001", C,
          "Encargo sobre a folha, a recolher."),
    Regra("fgts", "Folha e despesas", "FGTS", "todos", "5.1.02.002.002", "2.1.01.007.002", C,
          "Encargo sobre a folha, a recolher."),
    Regra("provisao_ferias", "Folha e despesas", "Provisão de férias", "todos", "5.1.02.001.008", "2.4.01.005.001", C,
          "Competência: o direito se forma mês a mês."),
    Regra("provisao_13", "Folha e despesas", "Provisão de 13º salário", "todos", "5.1.02.001.007", "2.4.01.005.002", C,
          "Competência: o direito se forma mês a mês."),
    Regra("pagamento_salarios", "Folha e despesas", "Pagamento de salários", "todos", "2.1.01.006.001", BANCO, C,
          "Baixa Salários a pagar contra o banco."),
    Regra("aluguel", "Folha e despesas", "Aluguel", "todos", "5.1.01.001.004", "2.1.01.002.002", C,
          "Despesa administrativa por competência."),
    Regra("energia", "Folha e despesas", "Energia elétrica", "todos", "5.1.01.001.002", "2.1.01.002.005", C,
          "Despesa administrativa por competência."),
    Regra("internet_telefone", "Folha e despesas", "Internet e telefone", "todos", "5.1.01.001.003", "2.1.01.002.006", C,
          "Despesa administrativa por competência."),
    Regra("depreciacao", "Folha e despesas", "Depreciação", "todos", "5.1.01.001.051", "1.2.1.004.003", C,
          "Perda de valor do imobilizado, contra a depreciação acumulada."),
)


# --------------------------------------------------------------------------- tipos de produto (SPED, registro 0200)
class TipoPadrao(NamedTuple):
    nome: str
    estoque: str | None
    receita: str
    cmv: str | None
    despesa: str | None
    devolucao_venda: str
    devolucao_compra: str | None
    porque: str


DEV_V = "3.2.01.001.001"
DEV_V_OUTRAS = "3.2.01.001.002"

TIPOS: dict[str, TipoPadrao] = {
    "00": TipoPadrao("Mercadoria para revenda", ESTOQUE, "3.1.01.001.001", "4.1.01.001.001", "4.1.01.001.001", DEV_V,
                     ESTOQUE, "Estoque de mercadorias, receita de venda de mercadorias e CMV (inventário permanente)."),
    "01": TipoPadrao("Matéria-prima", "1.1.02.008.003", "3.1.01.001.003", "4.1.01.001.001", "4.1.01.001.005", DEV_V,
                     "1.1.02.008.003", "Insumo fica em estoque próprio e vai ao custo de produção quando consumido."),
    "02": TipoPadrao("Embalagem", "1.1.02.008.004", "3.1.01.001.003", "4.1.01.001.001", "4.1.01.001.005", DEV_V,
                     "1.1.02.008.004", "Embalagem em estoque próprio; compõe o custo do produto."),
    "03": TipoPadrao("Produto em processo", "1.1.02.008.005", "3.1.01.001.003", "4.1.01.001.005", "4.1.01.001.005",
                     DEV_V, "1.1.02.008.005", "Produto em elaboração: ativo até concluir a produção."),
    "04": TipoPadrao("Produto acabado", "1.1.02.008.006", "3.1.01.001.009", "4.1.01.001.005", "4.1.01.001.005", DEV_V,
                     "1.1.02.008.006", "Estoque de produtos acabados, receita industrial e CPV."),
    "05": TipoPadrao("Subproduto", "1.1.02.008.007", "3.1.01.001.003", "4.1.01.001.005", "4.1.01.001.005", DEV_V,
                     "1.1.02.008.007", "Subproduto tem estoque próprio; a venda é receita acessória."),
    "06": TipoPadrao("Produto intermediário", "1.1.02.008.008", "3.1.01.001.009", "4.1.01.001.005", "4.1.01.001.005",
                     DEV_V, "1.1.02.008.008", "Produto intermediário em estoque próprio; custo vai ao CPV."),
    "07": TipoPadrao("Material de uso e consumo", None, "3.3.03.001.005", None, "5.1.01.001.024", DEV_V_OUTRAS,
                     "5.1.01.001.024", "Sem estoque: a compra é despesa de material de consumo na hora."),
    "08": TipoPadrao("Ativo imobilizado", "1.2.01.003.003", "3.1.01.001.007", "4.1.01.001.004", "5.1.01.001.028",
                     DEV_V_OUTRAS, "1.2.01.003.003",
                     "Bem durável no imobilizado; bem de pequeno valor pode ir direto à despesa."),
    "09": TipoPadrao("Serviço", None, "3.1.01.001.002", "4.1.01.001.002", "5.1.01.001.040", DEV_V_OUTRAS,
                     "5.1.01.001.040", "Receita de prestação de serviços e CSV; serviço tomado é despesa."),
    "10": TipoPadrao("Outros insumos", "1.1.02.008.009", "3.1.01.001.003", "4.1.01.001.001", "4.1.01.001.005", DEV_V,
                     "1.1.02.008.009", "Insumos diversos em estoque próprio."),
    "99": TipoPadrao("Outras", None, "3.3.03.001.005", None, "5.1.01.001.055", DEV_V_OUTRAS, "5.1.01.001.055",
                     "Sem natureza definida: despesa operacional e outras receitas até o contador classificar."),
}
SEM_ESTOQUE = tuple(c for c, t in TIPOS.items() if t.estoque is None)      # 07, 09 e 99: a venda não baixa estoque

_CAMPOS_TIPO = (("conta_estoque_id", "estoque"), ("conta_receita_id", "receita"), ("conta_cmv_id", "cmv"),
                ("conta_despesa_id", "despesa"), ("conta_devolucao_venda_id", "devolucao_venda"),
                ("conta_devolucao_compra_id", "devolucao_compra"))

# papéis do ``servico.conta(env, papel)``: regra e lado (débito/crédito) onde a conta mora
PAPEL_REGRA = {
    "receber": ("venda_mercadoria", "debito"), "receita": ("venda_mercadoria", "credito"),
    "cmv": ("cmv_venda", "debito"), "estoque": ("compra_mercadoria", "debito"),
    "pagar": ("compra_mercadoria", "credito"), "provisao_comissao_venda": ("comissao_venda", "credito"),
    "provisao_comissao_compra": ("comissao_compra", "credito"), "despesa_comissao": ("comissao_venda", "debito"),
    "banco": ("recebimento_banco", "debito"), "icms_recuperar": ("icms_credito_compra", "debito"),
    "pis_recuperar": ("pis_credito_compra", "debito"), "cofins_recuperar": ("cofins_credito_compra", "debito"),
    "prov_icms_st": ("icms_st_compra", "credito"), "prov_icms_at": ("icms_antecipacao_compra", "credito"),
    "prov_icms_difal": ("difal_compra", "credito"),
}


# --------------------------------------------------------------------------- regime e resolução
def classe_regime(env) -> str:
    """``simples`` (Simples Nacional, excesso de sublimite e MEI) ou ``normal`` (Lucro Presumido e Lucro Real)."""
    if env.company_id is None:
        return "normal"
    emp = env["core.company"].browse([env.company_id])
    return "simples" if emp and emp.regime_tributario in SIMPLES else "normal"


def regime_detalhado(env) -> str:
    """``simples``, ``presumido``, ``real`` ou ``normal`` (empresa com o valor antigo, sem escolher Presumido ou Real)."""
    if env.company_id is None:
        return "normal"
    emp = env["core.company"].browse([env.company_id])
    reg = (emp.regime_tributario if emp else "") or ""
    if reg in SIMPLES:
        return "simples"
    return reg if reg in (PRESUMIDO, REAL) else "normal"


def tem_credito_icms(env) -> bool:
    """Crédito de ICMS na compra: Lucro Presumido e Lucro Real (RICMS); Simples e MEI não."""
    return classe_regime(env) == "normal"


def tem_credito_pis_cofins(env) -> bool:
    """Crédito de PIS/COFINS na compra: só no não cumulativo (Lucro Real). Regime antigo ``normal`` mantém o crédito."""
    return regime_detalhado(env) in (REAL, "normal")


def aliquotas_pis_cofins(env) -> tuple[Decimal, Decimal]:
    """(PIS %, COFINS %) sobre a receita: 0,65/3 no Presumido; 1,65/7,6 no Real; zero no Simples (está no DAS)."""
    reg = regime_detalhado(env)
    if reg == "simples":
        return Decimal("0"), Decimal("0")
    return _aliq.par(PRESUMIDO if reg == PRESUMIDO else REAL)


def _cache(env) -> dict:
    return env.__dict__.setdefault("_cache_regras_contabeis", {})


def limpar_cache(env) -> None:
    env.__dict__.pop("_cache_regras_contabeis", None)


def conta_por_codigo(env, codigo: str | None):
    """Conta do plano pelo código: a da própria empresa vence a compartilhada. ``None`` se não existe."""
    if not codigo:
        return None
    cache = _cache(env)
    chave = ("conta", env.company_id, codigo)
    if chave in cache:
        return cache[chave]
    achada = None
    for r in env["fin.conta"].search(Filter.eq("codigo", codigo), limit=10):
        if r.deleted_at:
            continue
        if r.company_id == env.company_id:
            achada = r
            break
        if r.company_id is None and achada is None:
            achada = r
    cache[chave] = achada
    return achada


def garantir_contas(env) -> int:
    """Cria no plano compartilhado as contas novas que ainda não existem. Nunca renomeia nem apaga conta."""
    criadas = 0
    for c in CONTAS_NOVAS:
        if conta_por_codigo(env, c.codigo) is None:
            env["fin.conta"].create({"shared": True, "codigo": c.codigo, "nome": c.nome, "tipo": c.tipo,
                                     "conciliavel": c.conciliavel})
            criadas += 1
    limpar_cache(env)
    return criadas


def semear_empresa(env) -> int:
    """Grava a regra de cada movimentação que a empresa ainda não tem. Idempotente; não mexe no que já existe."""
    if env.company_id is None or "fin.regra_contabil" not in env:
        return 0
    with env.acesso.sistema():
        garantir_contas(env)
        gravadas = {(r.codigo, r.regime): r for r in env["fin.regra_contabil"].search(
            Filter.eq("company_id", env.company_id), limit=10000) if not r.deleted_at}
        existentes = set(gravadas)
        catalogo = {(r.codigo, r.regime): r.lancamento for r in REGRAS}
        for chave, rec in gravadas.items():           # "já lança"/"só configurada" acompanha o código; contas não mudam
            if chave in catalogo and rec.lancamento != catalogo[chave]:
                rec.write({"lancamento": catalogo[chave]})
        novas = []
        for ordem, r in enumerate(REGRAS, start=1):
            if (r.codigo, r.regime) in existentes:
                continue
            d, c = conta_por_codigo(env, r.debito), conta_por_codigo(env, r.credito)
            if (r.debito and d is None and r.debito not in CONTAS_SOB_DEMANDA) or (
                    r.credito and c is None and r.credito not in CONTAS_SOB_DEMANDA):
                log.warning("regra %s: conta %s/%s não encontrada no plano", r.codigo, r.debito, r.credito)
            novas.append({"company_id": env.company_id, "codigo": r.codigo, "grupo": r.grupo, "nome": r.nome,
                          "regime": r.regime, "conta_debito_id": d.id if d else None,
                          "conta_credito_id": c.id if c else None, "lancamento": r.lancamento,
                          "justificativa": r.justificativa, "ordem": ordem, "ativo": True})
        if novas:
            env["fin.regra_contabil"].create_batch(novas)
        limpar_cache(env)
    return len(novas)


def semear_tipos(env) -> int:
    """Preenche as contas vazias dos tipos de produto do SPED. Conta que já está preenchida não muda."""
    if "catalogo.tipo_produto" not in env:
        return 0
    campos_modelo = env["catalogo.tipo_produto"]._fields
    alterados = 0
    with env.acesso.sistema():
        garantir_contas(env)
        for rec in env["catalogo.tipo_produto"].search(Filter.in_("codigo", list(TIPOS)), limit=1000):
            if rec.deleted_at:
                continue
            padrao = TIPOS[rec.codigo]
            vals = {}
            for campo, atributo in _CAMPOS_TIPO:
                codigo_conta = getattr(padrao, atributo)
                if campo not in campos_modelo or not codigo_conta or getattr(rec, campo, None):
                    continue
                conta = conta_por_codigo(env, codigo_conta)
                if conta is not None:
                    vals[campo] = conta.id
            if vals:
                rec.write(vals)
                alterados += 1
        limpar_cache(env)
    return alterados


def regra(env, codigo: str, regime: str | None = None):
    """Regra da empresa ativa: a do regime dela, senão a de todos. Semeia a empresa na primeira falta."""
    if env.company_id is None or "fin.regra_contabil" not in env:
        return None
    regime = regime or regime_detalhado(env)
    cache = _cache(env)
    chave = ("regra", env.company_id, codigo, regime)
    if chave in cache:
        return cache[chave]
    achada = _buscar(env, codigo, regime)
    falta_especifica = achada is not None and achada.regime != regime and any(
        (x.codigo, x.regime) == (codigo, regime) for x in REGRAS)          # a do regime existe no padrão, não na empresa
    if (achada is None or falta_especifica) and not cache.get(("semeada", env.company_id)):
        cache[("semeada", env.company_id)] = True
        if semear_empresa(env):
            achada = _buscar(env, codigo, regime)
    cache[chave] = achada
    return achada


def _buscar(env, codigo: str, regime: str):
    linhas = [r for r in env["fin.regra_contabil"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("codigo", codigo)), limit=10) if not r.deleted_at]
    ordem = (regime, "normal", "todos") if regime in (PRESUMIDO, REAL) else (regime, "todos")
    for alvo in ordem:
        for r in linhas:
            if r.regime == alvo and r.ativo:
                return r
    return None


def contas_da_regra(env, codigo: str, regime: str | None = None):
    """(conta de débito, conta de crédito) da movimentação. ``(None, None)`` se não há regra ou não se aplica."""
    r = regra(env, codigo, regime)
    if r is None:
        return None, None
    d = env["fin.conta"].browse([r.conta_debito_id]) if r.conta_debito_id else None
    c = env["fin.conta"].browse([r.conta_credito_id]) if r.conta_credito_id else None
    if d is None or c is None:                       # conta criada sob demanda que ainda não existia quando a regra foi gravada
        padrao = next((x for x in REGRAS if (x.codigo, x.regime) == (r.codigo, r.regime)), None)
        if padrao is not None:
            if d is None and padrao.debito in CONTAS_SOB_DEMANDA:
                d = conta_por_codigo(env, padrao.debito)
            if c is None and padrao.credito in CONTAS_SOB_DEMANDA:
                c = conta_por_codigo(env, padrao.credito)
    return (d or None), (c or None)


def conta_da_regra(env, codigo: str, lado: str, regime: str | None = None):
    d, c = contas_da_regra(env, codigo, regime)
    return d if lado == "debito" else c


def conta_do_papel(env, papel: str):
    """Conta de um papel do ``servico.conta`` segundo a regra da empresa; ``None`` cai no padrão fixo do código."""
    alvo = PAPEL_REGRA.get(papel)
    if not alvo:
        return None
    try:
        return conta_da_regra(env, alvo[0], alvo[1])
    except Exception:  # noqa: BLE001 — sem a tabela de regras (banco antigo) o padrão fixo continua valendo
        log.warning("regra contábil %s indisponível", alvo[0], exc_info=True)
        return None


def tipo_sem_estoque(env, produto_id) -> bool:
    """Produto de tipo uso e consumo, serviço ou outras, sem conta de estoque: a venda não baixa estoque nem lança CMV."""
    if not produto_id or "catalogo.tipo_produto" not in env:
        return False
    prod = env["core.produto"].browse([produto_id])
    if not prod or not prod.tipo_produto:
        return False
    tipo = env["catalogo.tipo_produto"].browse([prod.tipo_produto])
    return bool(tipo and tipo.codigo in SEM_ESTOQUE and not tipo.conta_estoque_id)


# --------------------------------------------------------------------------- subida do sistema, empresa nova e plano
# Configurações › Financeiro › Diferença na baixa: chave, regra e lado da conta que vem preenchida por padrão.
# Juros e multa caem na mesma conta da baixa (a janela de pagamento não separa um do outro); as contas próprias de multa
# (5.1.04.001.008 e 3.4.01.001.006) ficam nas regras multa_paga e multa_recebida e podem ser escolhidas na hora.
CONFIG_FINANCEIRO = (
    ("financeiro.conta_juros_pagos", "juros_pagos", "debito"),
    ("financeiro.conta_juros_recebidos", "juros_recebidos", "credito"),
    ("financeiro.conta_desconto_concedido", "desconto_concedido_baixa", "debito"),
    ("financeiro.conta_desconto_obtido", "desconto_obtido_baixa", "credito"),
)


def semear_configuracoes(env) -> int:
    """Preenche as contas da diferença na baixa que a empresa ainda não tem (nem herda da matriz). Nunca troca valor."""
    if env.company_id is None:
        return 0
    try:
        from mooduo.addons.mooduo_settings.models import definition, get_values_info

        defs = {k: definition(k) for k, _r, _l in CONFIG_FINANCEIRO}
    except Exception:  # noqa: BLE001 — módulo de configurações ausente ou sem as chaves do financeiro
        return 0
    feitas = 0
    with env.acesso.sistema():
        info = get_values_info(env, list(defs))
        for chave, codigo, lado in CONFIG_FINANCEIRO:
            if info[chave]["value"] not in (None, ""):
                continue                                       # já escolhida aqui ou herdada da matriz
            conta = conta_da_regra(env, codigo, lado)
            if conta is None:
                continue
            valor = defs[chave].parse(str(conta.id))
            antiga = [r for r in env["settings.value"].search(Filter.and_(
                Filter.eq("key", chave), Filter.eq("company_id", env.company_id)), limit=5) if not r.deleted_at]
            if antiga:
                antiga[0].write({"value": valor})
            else:
                env["settings.value"].create({"key": chave, "value": valor, "company_id": env.company_id})
            feitas += 1
    return feitas


def garantir(conn) -> dict:
    """Idempotente: contas novas no plano, regras de cada empresa e contas dos tipos de produto."""
    from mooduo.db import env_transaction

    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    feito = {"empresas": 0, "regras": 0, "tipos": 0, "configuracoes": 0}
    if not ids:
        return feito
    try:
        for cid in ids:
            with env_transaction(conn, user_id=None, company_id=cid, company_ids=ids) as env:
                feito["regras"] += semear_empresa(env)
                feito["empresas"] += 1
        with env_transaction(conn, user_id=None, company_id=ids[0], company_ids=ids) as env:
            feito["tipos"] = semear_tipos(env)
    except Exception:  # noqa: BLE001 — a subida não pode cair por causa deste padrão
        log.warning("regras contábeis padrão não aplicadas", exc_info=True)
    for cid in _matrizes_primeiro(conn, ids):
        try:
            with env_transaction(conn, user_id=None, company_id=cid, company_ids=ids) as env:
                feito["configuracoes"] += semear_configuracoes(env)
        except Exception:  # noqa: BLE001
            log.warning("contas padrão da baixa não gravadas para a empresa %s", cid, exc_info=True)
    log.info("regras contábeis conferidas: %s", feito)
    return feito


def _matrizes_primeiro(conn, ids: list) -> list:
    """A matriz antes da filial: a filial herda a conta da matriz em vez de ganhar uma cópia própria."""
    try:
        from mooduo.addons.mooduo_settings.models import ancestors

        return sorted(ids, key=lambda c: len(ancestors(conn, c)))
    except Exception:  # noqa: BLE001
        return list(ids)


def _empresa_nova(records, action) -> None:
    """Empresa criada agora já nasce com as regras contábeis (vale também para a filial)."""
    if action != "criado" or records._name != "core.company" or not records:
        return
    from mooduo.orm import Environment

    env = records.env
    for rec in records:
        ids = list(dict.fromkeys([*env.company_ids, rec.id]))
        e2 = Environment(env.conn, user_id=env.user_id, company_id=rec.id, company_ids=ids,
                         node_id=env.node_id, node_tag=env.node_tag)
        try:
            with env.conn.transaction():
                e2.apply_db_context()
                semear_empresa(e2)
                semear_configuracoes(e2)
        except Exception:  # noqa: BLE001 — se falhar aqui, a primeira movimentação semeia (regra() é preguiçosa)
            log.warning("regras contábeis da empresa nova não gravadas agora", exc_info=True)
        finally:
            env.apply_db_context()


def instalar_hooks() -> None:
    from mooduo.orm import post_write_hooks

    if _empresa_nova not in post_write_hooks:
        post_write_hooks.append(_empresa_nova)


instalar_hooks()


from . import lancamentos_auto  # noqa: E402,F401  (registra o gancho dos lançamentos das regras)
