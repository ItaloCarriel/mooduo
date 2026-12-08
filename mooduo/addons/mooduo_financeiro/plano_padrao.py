"""Plano de contas padrão, tirado do Odoo (Suporte Máquinas).

Entra compartilhado, para toda empresa. Os grupos vêm todos. As contas também,
menos as que são da empresa e não do plano: clientes, fornecedores, bancos,
caixa, cartões e contratos de um município ou de uma pessoa.

O patrimônio (2.5 e 2.7) estava como passivo no Odoo; aqui entra como
patrimônio. O imobilizado (1.2.01.003) entra como ativo imobilizado.
"""

from __future__ import annotations

import logging
import re

from mooduo.orm import Filter

from . import models

log = logging.getLogger("mooduo.financeiro")

# prefixo da conta (o grupo) que não vira conta padrão
_SEM_CONTA = (
    "1.1.01.001.",  # caixa
    "1.1.01.002.",  # bancos
    "1.1.01.003.",  # bancos pessoais
    "1.1.01.004.",  # aplicações
    "1.1.01.005.",  # transitórias de bancos
    "1.1.02.001.",  # clientes
    "1.1.02.002.",  # operadoras / banco
    "2.1.01.001.",  # fornecedores
    "2.1.01.003.",  # cartões
    "2.1.01.004.",  # cartões pessoais
    "2.1.02.001.",  # empréstimos de banco
    "2.2.01.001.",  # empréstimos de banco, longo prazo
    "2.4.01.002.",  # taxa de adesão por município
    "2.4.01.004.",  # provisão de cartão de pessoa
    "2.4.010.",     # código torto da mesma taxa, com município
)

# codigo, nome, tipo do Odoo, concilia
_CONTAS_BRUTAS: list[tuple[str, str, str, bool]] = [
    ("1.1.02.003.001", "DEVOLUÇÕES DE MERCADORIAS", "asset_current", True),
    ("1.1.02.004.001", "ADIANTAMENTO À FORNECEDORES DE MERCADORIAS", "asset_current", True),
    ("1.1.02.004.002", "ADIANTAMENTO À FORNECEDORES DE SERVIÇOS - CUSTO", "asset_current", True),
    ("1.1.02.004.003", "ADIANTAMENTO DE COMISSÃO VENDAS", "asset_current", True),
    ("1.1.02.004.004", "ADIANTAMENTO DE COMISSÃO COMPRAS", "asset_current", True),
    ("1.1.02.004.005", "ADIANTAMENTO À FUNCIONÁRIOS - SALÁRIOS", "asset_current", True),
    ("1.1.02.004.006", "ADIANTAMENTO DE TAXA DE ADESÃO", "asset_current", True),
    ("1.1.02.004.007", "ADIANTAMENTO PARA SÓCIO - RETIRADA DE LUCRO", "asset_current", False),
    ("1.1.02.005.001", "TÍTULOS DE CAPITALIZAÇÃO", "asset_current", True),
    ("1.1.02.005.002", "OUTROS CRÉDITOS À RECEBER", "asset_current", True),
    ("1.1.02.005.003", "EMPRÉSTIMO À TERCEIROS", "asset_current", True),
    ("1.1.02.005.004", "BLOQUEIOS JUDICIAIS", "asset_current", False),
    ("1.1.02.006.001", "IMPORTAÇÃO POR CONTA E ORDEM DE TERCEIRO", "asset_current", False),
    ("1.1.02.006.002", "IMPORTAÇÃO POR ENCOMENDA", "asset_current", False),
    ("1.1.02.006.003", "IMPORTAÇÃO POR CONTA PRÓPRIA", "asset_current", False),
    ("1.1.02.007.001", "ICMS A RECUPERAR", "asset_current", False),
    ("1.1.02.007.002", "ISSQN A RECUPERAR", "asset_current", False),
    ("1.1.02.007.003", "PIS RETIDO NA FONTE A RECUPERAR", "asset_current", False),
    ("1.1.02.007.004", "COFINS RETIDO NA FONTE A RECUPERAR", "asset_current", False),
    ("1.1.02.007.005", "CSLL A RECUPERAR", "asset_current", False),
    ("1.1.02.007.006", "IRPJ A RECUPERAR", "asset_current", False),
    ("1.1.02.007.007", "ICMS ANTECIPADO A RECUPERAR", "asset_current", False),
    ("1.1.02.007.008", "IR RETIDO NA FONTE A RECUPERAR", "asset_current", False),
    ("1.1.02.007.009", "CONTRIBUIÇÃO SOCIAL RETIDA A RECUPERAR", "asset_current", False),
    ("1.1.02.007.010", "ICMS A RECUPERAR PROCESSO IMPORTAÇÃO", "asset_current", False),
    ("1.1.02.007.011", "IR RETIDO SOBRE APLICAÇÃO FINANCEIRA", "asset_current", False),
    ("1.1.02.007.012", "ICMS ANTECIPADO A RECUPERAR - TRANSFERÊNCIA", "asset_current", False),
    ("1.1.02.007.013", "ICMS A RECUPERAR DE ST", "asset_current", False),
    ("1.1.02.008.001", "ESTOQUE DE MERCADORIA PARA REVENDA", "asset_current", False),
    ("1.1.02.008.002", "ESTOQUE DE MERCADORIA EM VENDA DIRETA", "asset_current", False),
    ("1.1.02.009.001", "JUROS S/ PARCELAMENTO MUNICIPAL", "asset_current", False),
    ("1.1.02.009.002", "JUROS S/ PARCELAMENTO ESTADUAL", "asset_current", False),
    ("1.1.02.009.003", "JUROS S/ PARCELAMENTO FEDERAL", "asset_current", False),
    ("1.1.02.009.004", "MULTA S/ PARCELAMENTO MUNICIPAL", "asset_current", False),
    ("1.1.02.009.005", "MULTA S/ PARCELAMENTO ESTADUAL", "asset_current", False),
    ("1.1.02.009.006", "MULTA S/ PARCELAMENTO FEDERAL", "asset_current", False),
    ("1.1.02.009.007", "CONTRATO DE ALUGUEL", "asset_current", False),
    ("1.1.02.009.008", "DESPESAS COM TERCEIROS", "asset_current", False),
    ("1.2.01.001.001", "DEPÓSITO CAUÇÃO - LP", "asset_non_current", False),
    ("1.2.01.001.002", "DEPÓSITO JUDICIAL - LP", "asset_non_current", False),
    ("1.2.01.002.001", "ESTOQUE PROVISÓRIO ( A RECEBER )", "asset_non_current", False),
    ("1.2.01.002.002", "ESTOQUE PROVISÓRIO ( A ENTREGAR )", "asset_non_current", False),
    ("1.2.01.003.001", "VEÍCULO", "asset_non_current", False),
    ("1.2.01.003.002", "MÓVEIS E UTENSÍLIOS", "asset_non_current", False),
    ("1.2.01.003.003", "MÁQUINA E EQUIPAMENTO", "asset_non_current", False),
    ("1.2.01.003.004", "IMÓVEL", "asset_non_current", False),
    ("1.2.01.003.005", "COMPUTADORES E PERIFÉRICOS", "asset_non_current", False),
    ("1.2.01.003.006", "INSTALAÇÕES", "asset_non_current", False),
    ("1.2.01.003.007", "PLACAS FOTOVOLTAICAS", "asset_non_current", False),
    ("1.2.01.003.008", "TRATORES", "asset_non_current", False),
    ("1.2.01.003.009", "INSTALAÇÕES PERMANENTES", "asset_non_current", False),
    ("1.2.01.005.001", "SOFTWARE", "asset_non_current", False),
    ("1.2.01.006.001", "(-) AMORTIZAÇÃO DE SOFTWARE", "asset_non_current", False),
    ("1.2.1.004.001", "(-) DEPRECIAÇÃO DE VEÍCULOS", "asset_fixed", False),
    ("1.2.1.004.002", "(-) DEPRECIAÇÃO DE MÓVEIS E UTENSÍLIOS", "asset_fixed", False),
    ("1.2.1.004.003", "(-) DEPRECIAÇÃO DE MÁQUINAS E EQUIPAMENTOS", "asset_fixed", False),
    ("1.2.1.004.004", "(-) DEPRECIAÇÃO DE IMÓVEIS", "asset_fixed", False),
    ("1.2.1.004.005", "(-) DEPRECIAÇÃO DE COMPUTADORES E PERIFÉRIOS", "asset_fixed", False),
    ("1.2.1.004.006", "(-) DEPRECIAÇÃO DE INSTALAÇÕES", "asset_fixed", False),
    ("1.2.1.004.007", "(-) PLACAS FOTOVOLTAICAS", "asset_fixed", False),
    ("1.3.01.001.001", "TRANSITÓRIA TRABALHISTA", "asset_non_current", False),
    ("1.3.01.001.002", "TRANSFERÊNCIA ENTRE FILIAL", "asset_non_current", False),
    ("1.3.01.001.003", "TRANSITÓRIA DE EXTRATO BANCÁRIO", "asset_non_current", True),
    ("1.3.01.001.004", "DEPÓSITOS DE TERCEIROS INDEVIDOS", "asset_non_current", False),
    ("1.4.01.001.001", "PROVISÕES ATIVAS", "asset_non_current", False),
    ("1.5.01.001.001", "REMESSA DE MERCADORIA OU BEM PARA CONSERTO OU REPARO", "off_balance", False),
    ("2.1.01.002.001", "ADIANTAMENTO DE CLIENTES", "liability_current", False),
    ("2.1.01.002.002", "ALUGUEL A PAGAR", "liability_payable", True),
    ("2.1.01.002.003", "DUPLICATA A PAGAR", "liability_payable", True),
    ("2.1.01.002.004", "AGUA A PAGAR", "liability_payable", True),
    ("2.1.01.002.005", "ENERGIA A PAGAR", "liability_payable", True),
    ("2.1.01.002.006", "INTERNET A PAGAR", "liability_payable", True),
    ("2.1.01.002.007", "TELEFONE A PAGAR", "liability_payable", True),
    ("2.1.01.005.001", "ICMS APURAÇÃO MENSAL A RECOLHER", "liability_current", True),
    ("2.1.01.005.002", "ICMS ANTECIPADO A RECOLHER", "liability_current", True),
    ("2.1.01.005.003", "ICMS SUBSTITUIÇÃO TRIBUTÁRIA A RECOLHER", "liability_current", True),
    ("2.1.01.005.004", "ICMS DIFERENCIAL DE ALÍQUOTA A RECOLHER", "liability_current", True),
    ("2.1.01.005.005", "PIS RETIDO A RECOLHER", "liability_current", True),
    ("2.1.01.005.006", "PIS APURAÇÃO MENSAL A RECOLHER", "liability_current", True),
    ("2.1.01.005.007", "COFINS RETIDO A RECOLHER", "liability_current", True),
    ("2.1.01.005.008", "COFINS APURAÇÃO MENSAL A RECOLHER", "liability_current", True),
    ("2.1.01.005.009", "IR RETIDO A RECOLHER", "liability_current", True),
    ("2.1.01.005.010", "IRPJ APURAÇÃO TRIMESTRAL A RECOLHER", "liability_current", True),
    ("2.1.01.005.011", "CSLL RETIDO A RECOLHER", "liability_current", True),
    ("2.1.01.005.012", "CSLL APURAÇÃO TRIMESTRAL A RECOLHER", "liability_current", True),
    ("2.1.01.005.013", "ISSQN A RECOLHER", "liability_current", True),
    ("2.1.01.005.014", "II - IMPOSTO DE IMPORTAÇÃO A RECOLHER", "liability_current", True),
    ("2.1.01.005.015", "IPI A RECOLHER", "liability_current", True),
    ("2.1.01.005.016", "ICMS TRANSFERENCIA A RECOLHER", "liability_current", True),
    ("2.1.01.006.001", "SALÁRIOS A PAGAR", "liability_payable", True),
    ("2.1.01.006.002", "FÉRIAS A PAGAR", "liability_payable", True),
    ("2.1.01.006.003", "13º SALÁRIO A PAGAR", "liability_payable", True),
    ("2.1.01.006.004", "PRL A PAGAR", "liability_payable", True),
    ("2.1.01.006.005", "COMISSÃO SOBRE VENDA A PAGAR", "liability_payable", True),
    ("2.1.01.006.006", "COMISSÃO SOBRE COMPRA A PAGAR", "liability_payable", True),
    ("2.1.01.007.001", "INSS A RECOLHER", "liability_payable", True),
    ("2.1.01.007.002", "FGTS A RECOLHER", "liability_payable", True),
    ("2.1.01.007.003", "IRRF SOBRE FOLHA A RECOLHER", "liability_payable", True),
    ("2.1.01.007.004", "CONTRIBUIÇÃO SINDICAL A RECOLHER", "liability_payable", True),
    ("2.1.99.001", "CONTA CORRENTE INTERNA ENTRE UNIDADES - PASSIVA", "liability_current", True),
    ("2.2.01.002.001", "PARCELAMENTO MUNICIPAL - LP", "liability_non_current", False),
    ("2.2.01.002.002", "PARCELAMENTO ESTADUAL - LP", "liability_non_current", False),
    ("2.2.01.002.003", "PARCELAMENTO FEDERAL - LP", "liability_non_current", False),
    ("2.3.01.001.001", "TRANSITÓRIA TRABALHISTA - PASSIVA", "liability_non_current", False),
    ("2.3.01.001.002", "TRANSFERÊNCIA ENTRE FILIAL - PASSIVA", "liability_non_current", False),
    ("2.3.01.001.003", "TRANSITÓRIA DE EXTRATO BANCÁRIO - PASSIVA", "liability_non_current", True),
    ("2.3.01.001.004", "DEPÓSITOS DE TERCEIROS INDEVIDOS", "liability_non_current", False),
    ("2.4.01.001.001", "PROVISÃO DE COMISSÃO SOBRE COMPRA", "liability_current", True),
    ("2.4.01.001.002", "PROVISÃO DE COMISSÃO SOBRE VENDA", "liability_current", True),
    ("2.4.01.001.003", "PROVISÃO DE FRETE SOBRE COMPRAS", "liability_current", True),
    ("2.4.01.001.004", "PROVISÃO DE FRETE SOBRE TRANSFERÊNCIA", "liability_current", True),
    ("2.4.01.001.005", "PROVISÃO DE FRETE SOBRE VENDA", "liability_current", True),
    ("2.4.01.001.006", "PROVISÃO DE SERVIÇOS MECÂNICOS", "liability_current", True),
    ("2.4.01.003.001", "PROVISÃO DE ICMS SUBSTITUIÇÃO TRIBUTÁRIA - MVA", "liability_current", True),
    ("2.4.01.003.002", "PROVISÃO DE ICMS ANTECIPADO", "liability_current", True),
    ("2.4.01.003.003", "PROVISÃO DE ICMS DIFERENCIAL DE ALÍQUOTA - DIFAL", "liability_current", True),
    ("2.4.01.003.004", "PROVISÃO DE IRPJ", "liability_current", True),
    ("2.4.01.003.005", "PROVISÃO DE CSLL", "liability_current", True),
    ("2.4.01.003.006", "PROVISÃO DE COFINS", "liability_current", True),
    ("2.4.01.003.007", "PROVISÃO DE PIS", "liability_current", True),
    ("2.4.01.003.008", "PROVISÃO DE ICMS SAÍDA", "liability_current", True),
    ("2.4.01.003.009", "PROVISÃO DE ISSQN", "liability_current", True),
    ("2.4.01.003.010", "PROVISÃO DE IRRF", "liability_current", True),
    ("2.4.01.003.011", "PROVISÃO DE CSLL RETIDO", "liability_current", True),
    ("2.4.01.003.012", "PROVISAO DE ICMS SUBSTITUIÇÃO TRIBUTÁRIA TRANSFERENCIA - MVA", "liability_current", True),
    ("2.4.01.003.013", "PROVISÃO DE COFINS RETIDO", "liability_current", True),
    ("2.4.01.003.014", "PROVISÃO DE PIS RETIDO", "liability_current", True),
    ("2.4.01.003.015", "PROVISÃO DE ICMS SAÍDA - TRANSFERÊNCIA", "liability_current", True),
    ("2.4.01.003.016", "ICMS TRANSFERÊNCIA - PROVISÓRIO", "liability_current", True),
    ("2.4.01.005.001", "PROVISÃO DE FÉRIAS", "liability_current", False),
    ("2.4.01.005.002", "PROVISÃO DE 13º SALÁRIO", "liability_current", False),
    ("2.4.01.005.003", "PROVISÃO COM INSS S/ FÉRIAS", "liability_current", False),
    ("2.4.01.005.004", "PROVISÃO COM FGTS S/ FÉRIAS", "liability_current", False),
    ("2.4.01.005.005", "PROVISÃO COM INSS S/ 13º SALÁRIO", "liability_current", False),
    ("2.4.01.005.006", "PROVISÃO COM FGTS S/ 13º SALÁRIO", "liability_current", False),
    ("2.5.01.001.001", "CAPITAL SOCIAL INTEGRALIZADO", "liability_current", False),
    ("2.5.01.001.002", "(-) CAPITAL SOCIAL A INTEGRALIZAR", "liability_current", False),
    ("2.5.02.001.001", "RESERVA DE CAPITAL", "liability_current", False),
    ("2.5.02.001.002", "RESERVA DE REAVALIAÇÃO", "liability_current", False),
    ("2.5.02.001.003", "RESERVA DE LUCRO", "liability_current", False),
    ("2.5.02.001.004", "RESERVA DE INCENTICO FISCAL", "liability_current", False),
    ("2.5.02.001.005", "RESERVA LEGAL", "liability_current", False),
    ("2.5.03.001.001", "LUCRO ACUMULADO", "liability_current", False),
    ("2.5.03.001.002", "(-) PREJUÍZO ACUMULADO", "liability_current", False),
    ("2.5.03.001.003", "APURAÇÃO DO RESULTADO DO EXERCÍCIO", "liability_current", False),
    ("2.5.03.001.004", "LUCRO DO EXERCÍCIO", "liability_current", False),
    ("2.5.03.001.005", "(-) PREJUÍZO DO EXERCÍCIO", "liability_current", False),
    ("2.6.01.001.001", "RETORNO DE MERCADORIA OU BEM REMETIDO PARA CONSERTO OU REPARO", "off_balance",
     False),
    ("2.7.01.001.001", "SALDO DE ABERTURA DE CAPITAL", "equity", False),
    ("3.1.01.001.001", "RECEITA COM VENDAS DE MERCADORIAS", "income", False),
    ("3.1.01.001.002", "RECEITA DE PRESTAÇÃO DE SERVIÇOS", "income", False),
    ("3.1.01.001.003", "OUTRAS RECEITAS COM VENDAS DE MERCADORIAS", "income", False),
    ("3.1.01.001.004", "OUTRAS RECEITAS DE PRESTAÇÃO DE SERVIÇOS", "income", False),
    ("3.1.01.001.005", "RECEITA COM VENDAS DE MERCADORIAS SNF", "income", False),
    ("3.1.01.001.006", "RECEITA DE PRESTAÇÃO DE SERVIÇO SNF", "income", False),
    ("3.1.01.001.007", "RECEITA COM VENDA DE IMOBILIZADO", "income", False),
    ("3.1.01.001.008", "RECEITA DE TRANSFERÊNCIA - CUSTOS ADICIONAIS", "income", False),
    ("3.2.01.001.001", "(-) DEVOLUÇÃO DE MERCADORIAS", "income", False),
    ("3.2.01.001.002", "(-) CANCELAMENTOS DE VENDAS", "income", False),
    ("3.2.02.001.001", "(-) DESCONTOS INCONDICIONAIS", "income", False),
    ("3.2.02.001.002", "(-) ABATIMENTOS", "income", False),
    ("3.2.03.001.001", "(-) ISSQN", "expense_direct_cost", False),
    ("3.2.03.001.002", "(-) PIS", "expense_direct_cost", False),
    ("3.2.03.001.003", "(-) COFINS", "expense_direct_cost", False),
    ("3.2.03.001.004", "(-) ICMS", "expense_direct_cost", False),
    ("3.2.03.001.005", "(-) IRPJ", "expense_direct_cost", False),
    ("3.2.03.001.006", "(-) CSLL", "expense_direct_cost", False),
    ("3.2.04.001.001", "(-) TAXA DE CONTRATO", "expense_direct_cost", False),
    ("3.2.04.001.002", "(-) COMISSÃO DE VENDA", "expense_direct_cost", False),
    ("3.3.01.001.001", "RECEITA DE TRANSFERÊNCIA DE MERCADORIA", "income", False),
    ("3.3.02.001.001", "(-) ICMS DE TRANSFERÊNCIA DE MERCADORIA", "expense_direct_cost", False),
    ("3.3.03.001.001", "COMISSÃO POR CONTA E ORDEM DE TERCEIRO", "income", False),
    ("3.3.03.001.002", "RECUPERAÇÃO DE DESPESA", "income", False),
    ("3.3.03.001.003", "RECUPERAÇÃO DE CRÉDITO DUVIDOSO", "income", False),
    ("3.3.03.001.004", "RECUPERAÇÃO DE CRÉDITO TRIBUTÁRIO", "income", False),
    ("3.3.03.001.005", "OUTRAS RECEITAS", "income", False),
    ("3.3.03.001.006", "BONIFICAÇÃO RECEBIDA", "income", False),
    ("3.4.01.001.001", "JUROS ATIVOS", "income", False),
    ("3.4.01.001.002", "DESCONTOS OBTIDOS", "income", False),
    ("3.4.01.001.003", "RENDIMENTO S/ APLICAÇÃO FINANCEIRA", "income", False),
    ("3.4.01.001.004", "VARIAÇÃO CAMBIAL ATIVA", "income", False),
    ("3.4.01.001.005", "ATUALIZAÇÃO SELIC", "income", False),
    ("3.4.01.001.006", "MULTA ATIVA", "income", False),
    ("3.5.01.001.001", "VEÍCULO - IMOBILIZADO", "income", False),
    ("4.1.01.001.001", "(-) CMV - VENDA DE MERCADORIA", "expense_direct_cost", False),
    ("4.1.01.001.002", "(-) CSV - CUSTO DO SERVIÇO VENDIDO", "expense_direct_cost", False),
    ("4.1.01.001.003", "(-) CMT - CUSTO DE MERCADORIA TRANSFERIDA", "expense_direct_cost", False),
    ("4.1.01.001.004", "(-) CPV - CUSTO DE IMOBILIZADO VENDIDO", "expense_direct_cost", False),
    ("5.1.01.001.001", "ÁGUA E ESGOTO", "expense", False),
    ("5.1.01.001.002", "ENERGIA ELÉTRICA", "expense", False),
    ("5.1.01.001.003", "INTERNET E TELEFONE", "expense", False),
    ("5.1.01.001.004", "ALUGUEL DE IMÓVEL - PESSOA JURÍDICA", "expense", False),
    ("5.1.01.001.005", "ALUGUEL DE IMÓVEL - PESSOA FÍSICA", "expense", False),
    ("5.1.01.001.006", "ALUGUEL DE MÁQUINA E EQUIPAMENTO", "expense", False),
    ("5.1.01.001.007", "ALUGUEL DE VEÍCULO", "expense", False),
    ("5.1.01.001.008", "MANUTENÇÃO DE PREDIAL", "expense", False),
    ("5.1.01.001.009", "MANUTENÇÃO DE MÁQUINAS E EQUIPAMENTOS", "expense", False),
    ("5.1.01.001.010", "MANUTENÇÃO DE MÓVEIS E UTENSÍLIOS", "expense", False),
    ("5.1.01.001.011", "MANUTENÇÃO DE VEÍCULOS", "expense", False),
    ("5.1.01.001.012", "MANUTENÇÃO DE SISTEMAS E SOFTWARE", "expense", False),
    ("5.1.01.001.013", "SEGURO DE IMÓVEL", "expense", False),
    ("5.1.01.001.014", "SEGURO DE MÁQUINA E EQUIPAMENTO", "expense", False),
    ("5.1.01.001.015", "SEGURO DE VEÍCULO", "expense", False),
    ("5.1.01.001.016", "SEGURO DE MERCADORIA", "expense", False),
    ("5.1.01.001.017", "LICENCIAMENTO DE VEÍCULO", "expense", False),
    ("5.1.01.001.018", "FRETE E CARRETO", "expense", False),
    ("5.1.01.001.019", "CORREIOS E ENCOMENDAS", "expense", False),
    ("5.1.01.001.020", "CONDUÇÃO E TRANSPORTE", "expense", False),
    ("5.1.01.001.021", "PEDÁGIO E ESTACIONAMENTO", "expense", False),
    ("5.1.01.001.022", "COMBUSTÍVEIS E LUBRIFICANTES", "expense", False),
    ("5.1.01.001.023", "MATERIAL APLICADO", "expense", False),
    ("5.1.01.001.024", "MATERIAL DE USO E CONSUMO", "expense", False),
    ("5.1.01.001.025", "MATERIAL DE EXPEDIENTE", "expense", False),
    ("5.1.01.001.026", "MATERIAL DE ESCRITÓRIO", "expense", False),
    ("5.1.01.001.027", "MATERIAL DE INFORMÁTICA", "expense", False),
    ("5.1.01.001.028", "BEM DE PEQUENO VALOR", "expense", False),
    ("5.1.01.001.029", "COPA E COZINHA", "expense", False),
    ("5.1.01.001.030", "ALIMENTAÇÃO EM GERAL", "expense", False),
    ("5.1.01.001.031", "LIMPEZA, DETETIZAÇÃO E HIGIENIZAÇÃO", "expense", False),
    ("5.1.01.001.032", "BÔNUS, PRÊMIO E AMOSTRA GRÁTIS", "expense", False),
    ("5.1.01.001.033", "PATROCÍNIO E DOAÇÃO", "expense", False),
    ("5.1.01.001.034", "CURSO E TREINAMENTO", "expense", False),
    ("5.1.01.001.035", "VIAGEM E ESTADIA", "expense", False),
    ("5.1.01.001.036", "EVENTO E CONFRATERNIZAÇÃO", "expense", False),
    ("5.1.01.001.037", "ASSESSORIA E CONSULTORIA", "expense", False),
    ("5.1.01.001.038", "HONORÁRIO CONTÁBIL", "expense", False),
    ("5.1.01.001.039", "HONORÁRIO ADVOCATÍCIO", "expense", False),
    ("5.1.01.001.040", "SERVIÇO DE TERCEIRO", "expense", False),
    ("5.1.01.001.041", "VIGILÂNCIA E SEGURANÇA", "expense", False),
    ("5.1.01.001.042", "CARTÓRIO E REGISTRO EM GERAL", "expense", False),
    ("5.1.01.001.043", "GRÁFICO E IMPRESSOS", "expense", False),
    ("5.1.01.001.044", "PROPAGANDA, PUBLICIDADE E MÍDIA DIGITAL", "expense", False),
    ("5.1.01.001.045", "ASSINATURA E MENSALIDADES", "expense", False),
    ("5.1.01.001.046", "ANUIDADE DE CONSELHO DE CLASSE", "expense", False),
    ("5.1.01.001.047", "PROCESSO JUDICIAL", "expense", False),
    ("5.1.01.001.048", "PROCESSO ADMINISTRATIVO", "expense", False),
    ("5.1.01.001.049", "SERASA E CDL", "expense", False),
    ("5.1.01.001.050", "CERTIFICADO DIGITAL", "expense", False),
    ("5.1.01.001.051", "DEPRECIAÇÃO", "expense", False),
    ("5.1.01.001.052", "AMORTIZAÇÃO", "expense", False),
    ("5.1.01.001.053", "DIFERENÇA DE PROVISÕES", "expense", True),
    ("5.1.01.001.054", "PERDAS E PREJUÍZOS OPERACIONAIS", "expense", False),
    ("5.1.02.001.001", "PRÓ-LABORE", "expense", False),
    ("5.1.02.001.002", "SALÁRIO", "expense", False),
    ("5.1.02.001.003", "RESCISÃO CONTRATUAL", "expense", False),
    ("5.1.02.001.004", "COMISSÃO", "expense", False),
    ("5.1.02.001.005", "DIÁRIA", "expense", False),
    ("5.1.02.001.006", "HORA EXTRA", "expense", False),
    ("5.1.02.001.007", "13º SALÁRIO", "expense", False),
    ("5.1.02.001.008", "FÉRIAS", "expense", False),
    ("5.1.02.001.009", "GRATIFICAÇÃO", "expense", False),
    ("5.1.02.001.010", "PRÊMIO", "expense", False),
    ("5.1.02.001.011", "DIÁRIA DE VIAGEM", "expense", False),
    ("5.1.02.001.012", "SEGURO DE VIDA", "expense", False),
    ("5.1.02.001.013", "ASSISTÊNCIA MÉDICA", "expense", False),
    ("5.1.02.001.014", "PLANO DE SAÚDE", "expense", False),
    ("5.1.02.001.015", "VALE TRANSPORTE", "expense", False),
    ("5.1.02.001.016", "VALE ALIMENTAÇÃO", "expense", False),
    ("5.1.02.001.017", "AJUDA DE CUSTO", "expense", False),
    ("5.1.02.001.018", "PRODUTIVIDADE", "expense", False),
    ("5.1.02.001.019", "ACIDENTE DE TRABALHO", "expense", False),
    ("5.1.02.001.020", "PLR - PARTICIPAÇÃO NO LUCRO E RESULTADO", "expense", False),
    ("5.1.02.001.021", "AFASTAMENTO", "expense", False),
    ("5.1.02.002.001", "INSS", "expense", False),
    ("5.1.02.002.002", "FGTS", "expense", False),
    ("5.1.02.002.003", "FGTS MULTA RESCISÓRIA", "expense", False),
    ("5.1.03.001.001", "PIS S/ RECEITAS FINANCEIRAS", "expense", False),
    ("5.1.03.001.002", "COFINS S/ RECEITAS FINANCEIRAS", "expense", False),
    ("5.1.03.001.003", "TAXAS FEDERAIS", "expense", False),
    ("5.1.03.001.004", "TAXA SUFRAMA", "expense", False),
    ("5.1.03.001.005", "IRRF S/ APLICAÇÃO FINANCEIRA", "expense", False),
    ("5.1.03.001.006", "IMPOSTO DE RENDA - IRPJ", "expense", False),
    ("5.1.03.001.007", "CONTRIBUIÇÃO SOCIAL - CSLL", "expense", False),
    ("5.1.03.002.001", "ICMS DIFAL S/ COMPRAS", "expense", False),
    ("5.1.03.002.002", "ICMS DIFAL SOBRE VENDA", "expense", False),
    ("5.1.03.002.003", "TAXA DE SERVIÇOS - JUNTA COMERCIAL", "expense", False),
    ("5.1.03.002.004", "TAXA DE ALTERAÇÃO DE CONTRATO SOCIAL", "expense", False),
    ("5.1.03.002.005", "TAXA DE CERTIFICADO DO BOMBEIRO", "expense", False),
    ("5.1.03.002.006", "ICMS - SUBSTITUIÇÃO TRIBUTÁRIA - COMPRA", "expense", False),
    ("5.1.03.003.001", "TAXA DE IPTU", "expense", False),
    ("5.1.03.003.002", "TAXA DE ABERTURA DE PROCESSO", "expense", False),
    ("5.1.03.003.003", "TAXA DE RENOVAÇÃO DE ALVARÁ DE FUNCIONAMENTO", "expense", False),
    ("5.1.03.003.004", "TAXA DE LICENÇA AMBIENTAL", "expense", False),
    ("5.1.03.003.005", "IPVA", "expense", False),
    ("5.1.04.001.001", "IOF", "expense", False),
    ("5.1.04.001.002", "JUROS PASSIVOS", "expense", False),
    ("5.1.04.001.003", "DESCONTOS CONCEDIDOS", "expense", False),
    ("5.1.04.001.004", "TARIFAS BANCÁRIAS", "expense", False),
    ("5.1.04.001.005", "TARIFA COBRANÇA DE BOLETOS", "expense", False),
    ("5.1.04.001.006", "ENCARGO S/ CARTÃO DE CRÉDITO", "expense", False),
    ("5.1.04.001.007", "ATUALIZAÇÃO SELIC", "expense", False),
    ("5.1.04.001.008", "MULTA PASSIVA", "expense", False),
    ("5.1.04.001.009", "JUROS S/ ANTECIPAÇÃO DE CARTÃO", "expense", False),
    ("5.1.04.001.010", "JUROS COM EMPRÉSTIMOS E FINANCIAMENTOS", "expense", False),
    ("5.1.05.001.001", "MULTA FISCAL", "expense", False),
    ("5.1.05.001.002", "BRINDE", "expense", False),
    ("5.1.05.001.003", "MULTA DE TRÂNSITO", "expense", False),
]

# prefixo, nome e, opcional, o prefixo final (intervalo). Os de 4 e 5 e alguns de 3 não tinham xml id;
# o nome do pai repete o do filho, como o resto deste plano faz (1.3, 1.3.01, 1.3.01.001).
# O RLP (1.2.01) vai só de 1.2.01.00 a 1.2.01.002: imobilizado, depreciação e intangível ficam direto
# no ANC (Etapa 4 do plano contábil, E3; a migração 0006 faz o mesmo nos bancos que já existem).
_GRUPOS_BRUTOS: list[tuple] = [
    ("1", "ATIVO"),
    ("1.1", "ATIVO CIRCULANTE"),
    ("1.1.01", "DISPONIBILIDADES"),
    ("1.1.01.001", "CAIXA GERAL"),
    ("1.1.01.002", "BANCOS CONTA MOVIMENTO"),
    ("1.1.01.003", "BANCOS CONTA MOVIMENTO - PESSOAIS"),
    ("1.1.01.004", "APLICAÇÕES DE LIQUIDEZ IMEDIATA"),
    ("1.1.01.005", "TRANSITÓRIAS DE BANCOS"),
    ("1.1.02", "DIREITOS REALIZÁVEIS A CURTO PRAZO"),
    ("1.1.02.001", "CLIENTES A RECEBER"),
    ("1.1.02.002", "CLIENTES A RECEBER OPERADORAS DE CARTÃO"),
    ("1.1.02.003", "DEVOLUÇÕES A RECEBER"),
    ("1.1.02.004", "ADIANTAMENTOS"),
    ("1.1.02.005", "OUTROS CRÉDITOS A RECEBER"),
    ("1.1.02.006", "OPERAÇÕES EXTERIOR EM ANDAMENTO"),
    ("1.1.02.007", "TRIBUTOS E CONTRIBUIÇÕES A RECUPERAR"),
    ("1.1.02.008", "ESTOQUES"),
    ("1.1.02.009", "DESPESAS ANTECIPADAS"),
    ("1.2", "ATIVO NÃO CIRCULANTE"),
    ("1.2.01.00", "ATIVO REALIZÁVEL A LONGO PRAZO", "1.2.01.002"),
    ("1.2.01.001", "OUTROS CRÉDITOS - LONGO PRAZO"),
    ("1.2.01.002", "ESTOQUES LONGO PRAZO"),
    ("1.2.01.003", "IMOBILIZADO"),
    ("1.2.01.004", "(-) DEPRECIAÇÃO"),
    ("1.2.01.005", "BEM INCORPÓREO"),
    ("1.2.01.006", "(-) AMORTIZAÇÃO BEM INCORPÓREO"),
    ("1.2.1.004", "(-) DEPRECIAÇÃO ACUMULADA"),
    ("1.3", "CONTAS TRANSITÓRIAS"),
    ("1.3.01", "CONTAS TRANSITÓRIAS"),
    ("1.3.01.001", "CONTAS TRANSITÓRIAS"),
    ("1.4", "PROVISÕES ATIVAS - ODOO"),
    ("1.4.01", "PROVISÕES ATIVAS - ODOO"),
    ("1.4.01.001", "PROVISÕES ATIVAS - ODOO"),
    ("1.5", "CONTAS DE COMPENSAÇÃO ATIVA"),
    ("1.5.01", "CONTAS DE COMPENSAÇÃO ATIVA"),
    ("1.5.01.001", "CONTAS DE COMPENSAÇÃO ATIVA"),
    ("2", "PASSIVO"),
    ("2.1", "PASSIVO CIRCULANTE"),
    ("2.1.01", "OBRIGAÇÃO A CURTO PRAZO"),
    ("2.1.01.001", "FORNECEDORES"),
    ("2.1.01.002", "CONTAS A PAGAR"),
    ("2.1.01.003", "CARTÕES A PAGAR - EMPRESARIAL"),
    ("2.1.01.004", "CONTAS E CARTÕES A PAGAR - PESSOAL"),
    ("2.1.01.005", "OBRIGAÇÕES TRIBUTÁRIAS RECOLHER"),
    ("2.1.01.006", "OBRIGAÇÕES TRABALHISTAS"),
    ("2.1.01.007", "OBRIGAÇÕES FISCAIS"),
    ("2.1.02", "FINANCIAMENTO E EMPRÉSTIMO"),
    ("2.1.02.001", "INSTITUIÇÃO FINANCEIRA"),
    ("2.2", "PASSIVO NÃO CIRCULANTE"),
    ("2.2.01", "EXIGÍVEL A LONGO PRAZO"),
    ("2.2.01.001", "INSTITUIÇÃO FINANCEIRA - LP"),
    ("2.2.01.002", "OBRIGAÇÕES FISCAIS - LP"),
    ("2.3", "CONTA TRANSITORIAS"),
    ("2.3.01", "CONTA TRANSITORIAS"),
    ("2.3.01.001", "CONTA TRANSITORIAS"),
    ("2.4", "PROVISÕES OPERACIONAIS - ODOO"),
    ("2.4.01", "PROVISÕES OPERACIONAIS - ODOO"),
    ("2.4.01.001", "PROVISÕES DE COMISSÕES - ODOO"),
    ("2.4.01.002", "PROVISÕES DE TAXAS DE ADESÃO - ODOO"),
    ("2.4.01.003", "PROVISÕES DE IMPOSTOS - ODOO"),
    ("2.4.01.004", "PROVISÕES DE CARTÕES DE CRÉDITO - ODOO"),
    ("2.4.01.005", "PROVISÕES DE TRABALHISTAS E PREVIDENCIÁRIOS"),
    ("2.5", "PATRIMÔNIO LÍQUIDO"),
    ("2.5.01", "CAPITAL SOCIAL"),
    ("2.5.01.001", "CAPITAL SOCIAL"),
    ("2.5.02", "RESERVAS DE CAPITAL"),
    ("2.5.02.001", "RESERVAS DE CAPITAL"),
    ("2.5.03", "LUCRO E PREJUÍZO ACUMULADO"),
    ("2.5.03.001", "LUCRO E PREJUÍZO ACUMULADO"),
    ("2.6", "CONTAS DE COMPENSAÇÃO PASSIVA"),
    ("2.6.01", "CONTAS DE COMPENSAÇÃO PASSIVA"),
    ("2.6.01.001", "CONTAS DE COMPENSAÇÃO PASSIVA"),
    ("2.7", "SALDO DE ABERTURA DE CAPITAL"),
    ("2.7.01", "SALDO DE ABERTURA DE CAPITAL"),
    ("2.7.01.001", "SALDO DE ABERTURA DE CAPITAL"),
    ("3", "RECEITA"),
    ("3.1", "RECEITA"),
    ("3.1.01", "RECEITA COM VENDAS E SERVIÇOS"),
    ("3.1.01.001", "RECEITA COM VENDAS E SERVIÇOS"),
    ("3.2", "(-) DEDUÇÕES DA RECEITA"),
    ("3.2.01", "(-) DEVOLUÇÕES E CANCELAMENTOS"),
    ("3.2.01.001", "(-) DEVOLUÇÕES E CANCELAMENTOS"),
    ("3.2.02", "(-) DESCONTOS E ABATIMENTOS"),
    ("3.2.02.001", "(-) DESCONTOS E ABATIMENTOS"),
    ("3.2.03", "(-) IMPOSTOS SOBRE VENDAS E SERVIÇOS"),
    ("3.2.03.001", "(-) IMPOSTOS SOBRE VENDAS E SERVIÇOS"),
    ("3.2.04", "(-) OUTRAS DEDUÇÕES DA RECEITA"),
    ("3.2.04.001", "(-) OUTRAS DEDUÇÕES DA RECEITA"),
    ("3.3", "OUTRAS RECEITAS"),
    ("3.3.01", "OUTRAS RECEITAS OPERACIONAIS"),
    ("3.3.01.001", "OUTRAS RECEITAS OPERACIONAIS"),
    ("3.3.02", "(-) DEDUÇÕES DAS RECEITAS DE TRANSFERÊNCIAS"),
    ("3.3.02.001", "(-) DEDUÇÕES DAS RECEITAS DE TRANSFERÊNCIAS"),
    ("3.3.03", "OUTRAS RECEITAS"),
    ("3.3.03.001", "OUTRAS RECEITAS"),
    ("3.4", "RECEITA FINANCEIRA"),
    ("3.4.01", "RECEITA FINANCEIRA"),
    ("3.4.01.001", "RECEITA FINANCEIRA"),
    ("3.5", "RECEITA NÃO OPERACIONAL"),
    ("3.5.01", "RECEITA NÃO OPERACIONAL"),
    ("3.5.01.001", "RECEITA NÃO OPERACIONAL"),
    ("4", "CUSTO"),
    ("4.1", "CUSTO"),
    ("4.1.01", "CUSTO DA MERCADORIA E SERVIÇO VENDIDA"),
    ("4.1.01.001", "CUSTO DA MERCADORIA E SERVIÇO VENDIDA"),
    ("5", "DESPESAS"),
    ("5.1", "DESPESAS"),
    ("5.1.01", "DESPESAS ADMINISTRATIVAS"),
    ("5.1.01.001", "DESPESAS ADMINISTRATIVAS"),
    ("5.1.02", "DESPESAS COM PESSOAL"),
    ("5.1.02.001", "PROVENTOS"),
    ("5.1.02.002", "ENCARGOS TRABALHISTAS"),
    ("5.1.03", "DESPESAS TRIBUTÁRIAS"),
    ("5.1.03.001", "DESPESAS TRIBUTÁRIAS FEDERAIS"),
    ("5.1.03.002", "DESPESAS TRIBUTÁRIAS ESTADUAIS"),
    ("5.1.03.003", "DESPESAS TRIBUTÁRIAS MUNICIPAIS"),
    ("5.1.04", "DESPESAS FINANCEIRAS"),
    ("5.1.04.001", "DESPESAS FINANCEIRAS"),
    ("5.1.05", "DESPESAS INDEDUTÍVEIS"),
    ("5.1.05.001", "DESPESAS INDEDUTÍVEIS"),
]


def _espaco(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip()


def entra_no_padrao(codigo: str) -> bool:
    """Conta do plano, não de um cliente, fornecedor, banco ou contrato."""
    if any(codigo.startswith(p) for p in _SEM_CONTA):
        return False
    return bool(re.fullmatch(r"\d{3}", codigo.rsplit(".", 1)[-1]))


def tipo_da_conta(codigo: str, tipo: str) -> str:
    if codigo == "2.5.03.001.003":
        return "equity_unaffected"
    if codigo.startswith(("2.5.", "2.7.")):
        return "equity"
    if codigo.startswith("1.2.01.003."):
        return "asset_fixed"
    return tipo


GRUPOS: list[tuple[str, str, str]] = [
    (_espaco(g[0]), _espaco(g[1]), _espaco(g[2]) if len(g) > 2 else _espaco(g[0])) for g in _GRUPOS_BRUTOS
]
CONTAS: list[tuple[str, str, str, bool]] = [
    (c, _espaco(n), tipo_da_conta(c, t), conc)
    for c, n, t, conc in _CONTAS_BRUTAS
    if entra_no_padrao(c)
]


def aplicar(env) -> None:
    """Grava o plano uma vez. Se o grupo Caixa geral já existe, não repete."""
    if env["fin.grupo_conta"].search(Filter.eq("prefixo_inicial", "1.1.01.001")):
        return
    models._reclassificando = True
    try:
        env["fin.grupo_conta"].create_batch([
            {"shared": True, "nome": nome, "prefixo_inicial": prefixo, "prefixo_final": final}
            for prefixo, nome, final in GRUPOS
        ])
        env["fin.conta"].create_batch([
            {"shared": True, "codigo": codigo, "nome": nome, "tipo": tipo, "conciliavel": conc}
            for codigo, nome, tipo, conc in CONTAS
        ])
    finally:
        models._reclassificando = False
    models.reclassificar(env)


def garantir(conn) -> None:
    """Chamado na subida do sistema, depois que as empresas já existem."""
    from mooduo.db import env_transaction

    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    if not ids:
        return
    with env_transaction(conn, user_id=None, company_id=ids[0], company_ids=ids) as env:
        aplicar(env)
    log.info("plano de contas padrão conferido")
    from . import regras_contabeis

    regras_contabeis.garantir(conn)                 # contas que faltam, regra de cada empresa e contas dos tipos
