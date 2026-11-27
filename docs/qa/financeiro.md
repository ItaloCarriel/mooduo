# Financeiro — lançamentos, faturas, parcelas, pagamentos, diários, contas e relatórios

Tabela gerada por `python scripts/qa_catalogo.py financeiro` a partir dos testes. Padrão dos testes: Arrange / Act / Assert comentado; nome `deve_<comportamento>_quando_<condição>`.

## Casos novos de QA

161 casos

| Grupo | Caso | Entrada | Resultado esperado | Arquivo::teste |
|---|---|---|---|---|
| lançamento manual: partidas dobradas | Deve recusar lancamento com uma unica partida | — | Deve recusar lancamento com uma unica partida | `test_qa_lancamentos.py::test_deve_recusar_lancamento_com_uma_unica_partida` |
| lançamento manual: partidas dobradas | Deve recusar lancamento sem nenhuma linha | — | Deve recusar lancamento sem nenhuma linha | `test_qa_lancamentos.py::test_deve_recusar_lancamento_sem_nenhuma_linha` |
| lançamento manual: partidas dobradas | Deve recusar lancamento zerado mesmo balanceado | — | Deve recusar lancamento zerado mesmo balanceado | `test_qa_lancamentos.py::test_deve_recusar_lancamento_zerado_mesmo_balanceado` |
| lançamento manual: partidas dobradas | Deve recusar linha com debito e credito ao mesmo tempo | — | Deve recusar linha com debito e credito ao mesmo tempo | `test_qa_lancamentos.py::test_deve_recusar_linha_com_debito_e_credito_ao_mesmo_tempo` |
| lançamento manual: partidas dobradas | Deve recusar partida com valor e sem conta | — | Deve recusar partida com valor e sem conta | `test_qa_lancamentos.py::test_deve_recusar_partida_com_valor_e_sem_conta` |
| lançamento manual: partidas dobradas | Deve ignorar linha vazia sem conta e secao ou nota | — | Deve ignorar linha vazia sem conta e secao ou nota | `test_qa_lancamentos.py::test_deve_ignorar_linha_vazia_sem_conta_e_secao_ou_nota` |
| lançamento manual: partidas dobradas | Deve recusar lancamento desbalanceado em qualquer diferenca | deb,cred: ('10.00', '9.99'); ('0.01', '0.02'); ('1000', '100') | Deve recusar lancamento desbalanceado em qualquer diferenca | `test_qa_lancamentos.py::test_deve_recusar_lancamento_desbalanceado_em_qualquer_diferenca` |
| lançamento manual: partidas dobradas | Deve arredondar partida para centavos ao conferir o balanco | — | Deve arredondar partida para centavos ao conferir o balanco | `test_qa_lancamentos.py::test_deve_arredondar_partida_para_centavos_ao_conferir_o_balanco` |
| lançamento manual: partidas dobradas | Deve aceitar valor muito alto e somar sem perder centavos | — | Deve aceitar valor muito alto e somar sem perder centavos | `test_qa_lancamentos.py::test_deve_aceitar_valor_muito_alto_e_somar_sem_perder_centavos` |
| lançamento manual: partidas dobradas | Deve falhar com erro claro quando valor estoura a coluna | — | Deve falhar com erro claro quando valor estoura a coluna | `test_qa_lancamentos.py::test_deve_falhar_com_erro_claro_quando_valor_estoura_a_coluna` |
| lançamento manual: partidas dobradas | Valor negativo nas partidas não pode virar lançamento válido (débito negativo = crédito disfarçado). | — | Deve recusar valores negativos no lancamento | `test_qa_lancamentos.py::test_deve_recusar_valores_negativos_no_lancamento` |
| lançamento manual: partidas dobradas | Deve gravar data do lancamento nas linhas sem data | — | Deve gravar data do lancamento nas linhas sem data | `test_qa_lancamentos.py::test_deve_gravar_data_do_lancamento_nas_linhas_sem_data` |
| lançamento manual: partidas dobradas | Deve usar a data de hoje quando o lancamento nao tem data | — | Deve usar a data de hoje quando o lancamento nao tem data | `test_qa_lancamentos.py::test_deve_usar_a_data_de_hoje_quando_o_lancamento_nao_tem_data` |
| lançamento manual: partidas dobradas | Deve rejeitar data invalida no cadastro do movimento | — | Deve rejeitar data invalida no cadastro do movimento | `test_qa_lancamentos.py::test_deve_rejeitar_data_invalida_no_cadastro_do_movimento` |
| lançamento manual: partidas dobradas | Deve numerar lancamentos em sequencia sem repetir | — | Deve numerar lancamentos em sequencia sem repetir | `test_qa_lancamentos.py::test_deve_numerar_lancamentos_em_sequencia_sem_repetir` |
| lançamento manual: partidas dobradas | Deve manter o numero quando o documento ja tem nome | — | Deve manter o numero quando o documento ja tem nome | `test_qa_lancamentos.py::test_deve_manter_o_numero_quando_o_documento_ja_tem_nome` |
| lançamento manual: partidas dobradas | Nao deve lancar duas vezes o mesmo documento | — | Nao deve lancar duas vezes o mesmo documento | `test_qa_lancamentos.py::test_nao_deve_lancar_duas_vezes_o_mesmo_documento` |
| lançamento manual: partidas dobradas | Deve travar edicao e exclusao de linhas de documento lancado | — | Deve travar edicao e exclusao de linhas de documento lancado | `test_qa_lancamentos.py::test_deve_travar_edicao_e_exclusao_de_linhas_de_documento_lancado` |
| lançamento manual: partidas dobradas | Deve permitir editar rascunho antes de lancar | — | Deve permitir editar rascunho antes de lancar | `test_qa_lancamentos.py::test_deve_permitir_editar_rascunho_antes_de_lancar` |
| lançamento manual: partidas dobradas | Deve calcular totais e diferenca do documento | — | Deve calcular totais e diferenca do documento | `test_qa_lancamentos.py::test_deve_calcular_totais_e_diferenca_do_documento` |
| cancelamento e estorno | Deve cancelar apenas rascunho | — | Deve cancelar apenas rascunho | `test_qa_lancamentos.py::test_deve_cancelar_apenas_rascunho` |
| cancelamento e estorno | Nao deve lancar documento cancelado | — | Nao deve lancar documento cancelado | `test_qa_lancamentos.py::test_nao_deve_lancar_documento_cancelado` |
| cancelamento e estorno | Estorno deve inverter debito e credito e marcar o original | — | Deve inverter debito e credito e marcar o original | `test_qa_lancamentos.py::test_estorno_deve_inverter_debito_e_credito_e_marcar_o_original` |
| cancelamento e estorno | Estorno nao deve repetir para documento ja estornado | — | Nao deve repetir para documento ja estornado | `test_qa_lancamentos.py::test_estorno_nao_deve_repetir_para_documento_ja_estornado` |
| cancelamento e estorno | Estorno de rascunho deve apenas cancelar | — | Deve apenas cancelar | `test_qa_lancamentos.py::test_estorno_de_rascunho_deve_apenas_cancelar` |
| cancelamento e estorno | Estorno de documento inexistente ou cancelado deve ser ignorado | — | Deve ser ignorado | `test_qa_lancamentos.py::test_estorno_de_documento_inexistente_ou_cancelado_deve_ser_ignorado` |
| faturas: validações de entrada | Deve exigir cliente para lancar fatura | — | Deve exigir cliente para lancar fatura | `test_qa_lancamentos.py::test_deve_exigir_cliente_para_lancar_fatura` |
| faturas: validações de entrada | Deve exigir ao menos um item na fatura | — | Deve exigir ao menos um item na fatura | `test_qa_lancamentos.py::test_deve_exigir_ao_menos_um_item_na_fatura` |
| faturas: validações de entrada | Deve recusar item com quantidade ou preco zero | qtd,preco: ('0', '10'); ('1', '0'); ('0', '0') | Deve recusar item com quantidade ou preco zero | `test_qa_lancamentos.py::test_deve_recusar_item_com_quantidade_ou_preco_zero` |
| faturas: validações de entrada | Deve recusar item com quantidade ou preco negativo | qtd,preco: ('-1', '10'); ('1', '-10') | Deve recusar item com quantidade ou preco negativo | `test_qa_lancamentos.py::test_deve_recusar_item_com_quantidade_ou_preco_negativo` |
| faturas: validações de entrada | Deve recusar desconto fora de 0 a 100 | desc: -1; 100.01; 250 | Deve recusar desconto fora de 0 a 100 | `test_qa_lancamentos.py::test_deve_recusar_desconto_fora_de_0_a_100` |
| faturas: validações de entrada | Deve recusar item com desconto de 100 por cento | — | Deve recusar item com desconto de 100 por cento | `test_qa_lancamentos.py::test_deve_recusar_item_com_desconto_de_100_por_cento` |
| cálculo de itens e totais | Subtotal deve arredondar para centavos | qtd,preco,desc,esperado: ('1', '100', '0', '100.00'); ('3', '0.335', '0', '1.01'); ('2', '49.995', '0', '99.99'); ('10', '9.99', '10', '89.91'); ('1.5', '10', '33.3333', '10.00'); ('0.0001', '1', '0', '0.00') | Deve arredondar para centavos | `test_qa_lancamentos.py::test_subtotal_deve_arredondar_para_centavos` |
| cálculo de itens e totais | Desconto efetivo compoe item e pedido | item,pedido,esperado: ('0', '0', '0.0000'); ('10', '0', '10.0000'); ('0', '10', '10.0000'); ('10', '10', '19.0000'); ('50', '50', '75.0000'); ('100', '0', '100.0000') | Desconto efetivo compoe item e pedido | `test_qa_lancamentos.py::test_desconto_efetivo_compoe_item_e_pedido` |
| cálculo de itens e totais | Totais do pedido somam itens com desconto de item e de pedido | — | Totais do pedido somam itens com desconto de item e de pedido | `test_qa_lancamentos.py::test_totais_do_pedido_somam_itens_com_desconto_de_item_e_de_pedido` |
| cálculo de itens e totais | Pedido sem itens deve ter totais zerados | — | Deve ter totais zerados | `test_qa_lancamentos.py::test_pedido_sem_itens_deve_ter_totais_zerados` |
| cálculo de itens e totais | Item deve calcular o subtotal ao gravar | — | Deve calcular o subtotal ao gravar | `test_qa_lancamentos.py::test_item_deve_calcular_o_subtotal_ao_gravar` |
| cálculo de itens e totais | Item com produto deve herdar descricao preco e quantidade | — | Deve herdar descricao preco e quantidade | `test_qa_lancamentos.py::test_item_com_produto_deve_herdar_descricao_preco_e_quantidade` |
| cálculo de itens e totais | Fatura de venda deve aplicar desconto do pedido nos itens | — | Deve aplicar desconto do pedido nos itens | `test_qa_lancamentos.py::test_fatura_de_venda_deve_aplicar_desconto_do_pedido_nos_itens` |
| cálculo de itens e totais | Fatura com varios itens deve fechar debito e credito | — | Deve fechar debito e credito | `test_qa_lancamentos.py::test_fatura_com_varios_itens_deve_fechar_debito_e_credito` |
| parcelas | Fatura sem condicao deve ter uma parcela com todo o valor | — | Deve ter uma parcela com todo o valor | `test_qa_lancamentos.py::test_fatura_sem_condicao_deve_ter_uma_parcela_com_todo_o_valor` |
| parcelas | Fatura com condicao 30 60 90 deve gerar tres parcelas que somam o total | — | Deve gerar tres parcelas que somam o total | `test_qa_lancamentos.py::test_fatura_com_condicao_30_60_90_deve_gerar_tres_parcelas_que_somam_o_total` |
| parcelas | Deve recusar lancar quando as parcelas nao somam o total | — | Deve recusar lancar quando as parcelas nao somam o total | `test_qa_lancamentos.py::test_deve_recusar_lancar_quando_as_parcelas_nao_somam_o_total` |
| parcelas | Parcela deve guardar conta do parceiro e saldo | — | Deve guardar conta do parceiro e saldo | `test_qa_lancamentos.py::test_parcela_deve_guardar_conta_do_parceiro_e_saldo` |
| parcelas | Parcela paga a mais nao deve ter saldo negativo | — | Nao deve ter saldo negativo | `test_qa_lancamentos.py::test_parcela_paga_a_mais_nao_deve_ter_saldo_negativo` |
| parcelas | Fatura de compra deve apontar a conta a pagar na parcela | — | Deve apontar a conta a pagar na parcela | `test_qa_lancamentos.py::test_fatura_de_compra_deve_apontar_a_conta_a_pagar_na_parcela` |
| pedidos | Deve recusar confirmar pedido sem cliente ou sem itens | — | Deve recusar confirmar pedido sem cliente ou sem itens | `test_qa_lancamentos.py::test_deve_recusar_confirmar_pedido_sem_cliente_ou_sem_itens` |
| pedidos | Deve recusar item de pedido sem produto e sem descricao | — | Deve recusar item de pedido sem produto e sem descricao | `test_qa_lancamentos.py::test_deve_recusar_item_de_pedido_sem_produto_e_sem_descricao` |
| pedidos | Deve recusar item de pedido com quantidade zero | — | Deve recusar item de pedido com quantidade zero | `test_qa_lancamentos.py::test_deve_recusar_item_de_pedido_com_quantidade_zero` |
| pedidos | Nao deve confirmar pedido duas vezes | — | Nao deve confirmar pedido duas vezes | `test_qa_lancamentos.py::test_nao_deve_confirmar_pedido_duas_vezes` |
| pedidos | Nao deve faturar pedido em rascunho ou cancelado | — | Nao deve faturar pedido em rascunho ou cancelado | `test_qa_lancamentos.py::test_nao_deve_faturar_pedido_em_rascunho_ou_cancelado` |
| pedidos | Faturar duas vezes deve devolver a mesma fatura | — | Deve devolver a mesma fatura | `test_qa_lancamentos.py::test_faturar_duas_vezes_deve_devolver_a_mesma_fatura` |
| pedidos | Apos cancelar a fatura o pedido pode ser faturado de novo | — | Pode ser faturado de novo | `test_qa_lancamentos.py::test_apos_cancelar_a_fatura_o_pedido_pode_ser_faturado_de_novo` |
| pedidos | Cliente bloqueado nao deve confirmar venda | — | Nao deve confirmar venda | `test_qa_lancamentos.py::test_cliente_bloqueado_nao_deve_confirmar_venda` |
| pedidos | Compra deve exigir fornecedor e nao confirmar duas vezes | — | Deve exigir fornecedor e nao confirmar duas vezes | `test_qa_lancamentos.py::test_compra_deve_exigir_fornecedor_e_nao_confirmar_duas_vezes` |
| pedidos | Confirmar e faturar deve devolver fatura em rascunho | — | Deve devolver fatura em rascunho | `test_qa_lancamentos.py::test_confirmar_e_faturar_deve_devolver_fatura_em_rascunho` |
| pedidos | Aviso de credito so aparece quando o pedido passa do limite | — | Aviso de credito so aparece quando o pedido passa do limite | `test_qa_lancamentos.py::test_aviso_de_credito_so_aparece_quando_o_pedido_passa_do_limite` |
| devolução (estorno de fatura) | Estorno de venda deve gerar devolucao com partidas invertidas inclusive custo | — | Deve gerar devolucao com partidas invertidas inclusive custo | `test_qa_lancamentos.py::test_estorno_de_venda_deve_gerar_devolucao_com_partidas_invertidas_inclusive_custo` |
| devolução (estorno de fatura) | Estorno de compra deve gerar devolucao de compra | — | Deve gerar devolucao de compra | `test_qa_lancamentos.py::test_estorno_de_compra_deve_gerar_devolucao_de_compra` |
| comissão | Comissao deve calcular percentual sobre o total da fatura | pct,esperado: ('0', None); ('10', '15.00'); ('0.5', '0.75'); ('33.3333', '50.00') | Deve calcular percentual sobre o total da fatura | `test_qa_lancamentos.py::test_comissao_deve_calcular_percentual_sobre_o_total_da_fatura` |
| comissão | Comissao sem vendedor nao deve provisionar | — | Nao deve provisionar | `test_qa_lancamentos.py::test_comissao_sem_vendedor_nao_deve_provisionar` |
| comissão | Comissao de compra deve usar o comprador e a provisao de compras | — | Deve usar o comprador e a provisao de compras | `test_qa_lancamentos.py::test_comissao_de_compra_deve_usar_o_comprador_e_a_provisao_de_compras` |
| comissão | Fatura de comissao deve gerar uma fatura por vendedor | — | Deve gerar uma fatura por vendedor | `test_qa_lancamentos.py::test_fatura_de_comissao_deve_gerar_uma_fatura_por_vendedor` |
| comissão | Comissao deve recusar linha que nao e provisao ou lista vazia | — | Deve recusar linha que nao e provisao ou lista vazia | `test_qa_lancamentos.py::test_comissao_deve_recusar_linha_que_nao_e_provisao_ou_lista_vazia` |
| comissão | Comissao nao deve ser faturada de fatura ainda em rascunho | — | Nao deve ser faturada de fatura ainda em rascunho | `test_qa_lancamentos.py::test_comissao_nao_deve_ser_faturada_de_fatura_ainda_em_rascunho` |
| recebimento (venda) | Recebimento total deve lancar banco a debito e fechar a parcela | — | Deve lancar banco a debito e fechar a parcela | `test_qa_pagamentos.py::test_recebimento_total_deve_lancar_banco_a_debito_e_fechar_a_parcela` |
| recebimento (venda) | Pagamento de compra deve debitar o fornecedor e creditar o banco | — | Deve debitar o fornecedor e creditar o banco | `test_qa_pagamentos.py::test_pagamento_de_compra_deve_debitar_o_fornecedor_e_creditar_o_banco` |
| recebimento (venda) | Pagamento deve guardar o diario escolhido e a data de hoje por padrao | — | Deve guardar o diario escolhido e a data de hoje por padrao | `test_qa_pagamentos.py::test_pagamento_deve_guardar_o_diario_escolhido_e_a_data_de_hoje_por_padrao` |
| valores inválidos | Deve recusar valor zero ou negativo na baixa | valor: 0; -10; -0.01 | Deve recusar valor zero ou negativo na baixa | `test_qa_pagamentos.py::test_deve_recusar_valor_zero_ou_negativo_na_baixa` |
| valores inválidos | Deve recusar baixa de linha que nao e a pagar ou a receber | — | Deve recusar baixa de linha que nao e a pagar ou a receber | `test_qa_pagamentos.py::test_deve_recusar_baixa_de_linha_que_nao_e_a_pagar_ou_a_receber` |
| valores inválidos | Fatura em rascunho nao tem linha a receber para baixar | — | Fatura em rascunho nao tem linha a receber para baixar | `test_qa_pagamentos.py::test_fatura_em_rascunho_nao_tem_linha_a_receber_para_baixar` |
| valores inválidos | Deve recusar diario que nao e de banco ou caixa | — | Deve recusar diario que nao e de banco ou caixa | `test_qa_pagamentos.py::test_deve_recusar_diario_que_nao_e_de_banco_ou_caixa` |
| valores inválidos | Deve recusar diario de banco sem conta contabil | — | Deve recusar diario de banco sem conta contabil | `test_qa_pagamentos.py::test_deve_recusar_diario_de_banco_sem_conta_contabil` |
| valores inválidos | Diario de caixa com conta padrao deve ser aceito | — | Deve ser aceito | `test_qa_pagamentos.py::test_diario_de_caixa_com_conta_padrao_deve_ser_aceito` |
| valores inválidos | Nao deve baixar duas vezes a mesma linha quitada | — | Nao deve baixar duas vezes a mesma linha quitada | `test_qa_pagamentos.py::test_nao_deve_baixar_duas_vezes_a_mesma_linha_quitada` |
| baixa parcial | Baixa parcial em tres pagamentos deve quitar exatamente o total | — | Deve quitar exatamente o total | `test_qa_pagamentos.py::test_baixa_parcial_em_tres_pagamentos_deve_quitar_exatamente_o_total` |
| baixa parcial | Baixa parcial deve manter a parcela aberta com o saldo restante | — | Deve manter a parcela aberta com o saldo restante | `test_qa_pagamentos.py::test_baixa_parcial_deve_manter_a_parcela_aberta_com_o_saldo_restante` |
| baixa parcial | Pagamento deve quitar as parcelas em ordem quando ha varias | — | Deve quitar as parcelas em ordem quando ha varias | `test_qa_pagamentos.py::test_pagamento_deve_quitar_as_parcelas_em_ordem_quando_ha_varias` |
| diferença: juros, multa, desconto | Juros no pagamento de compra deve debitar a despesa | — | Deve debitar a despesa | `test_qa_pagamentos.py::test_juros_no_pagamento_de_compra_deve_debitar_a_despesa` |
| diferença: juros, multa, desconto | Desconto no pagamento de compra deve creditar a receita | — | Deve creditar a receita | `test_qa_pagamentos.py::test_desconto_no_pagamento_de_compra_deve_creditar_a_receita` |
| diferença: juros, multa, desconto | Baixar com diferenca exige conta quando nao ha padrao | — | Baixar com diferenca exige conta quando nao ha padrao | `test_qa_pagamentos.py::test_baixar_com_diferenca_exige_conta_quando_nao_ha_padrao` |
| diferença: juros, multa, desconto | Conta padrao da diferenca deve ser escolhida por papel e sentido | — | Deve ser escolhida por papel e sentido | `test_qa_pagamentos.py::test_conta_padrao_da_diferenca_deve_ser_escolhida_por_papel_e_sentido` |
| diferença: juros, multa, desconto | Valor igual ao residual nao deve gerar linha de diferenca | — | Nao deve gerar linha de diferenca | `test_qa_pagamentos.py::test_valor_igual_ao_residual_nao_deve_gerar_linha_de_diferenca` |
| diferença: juros, multa, desconto | Menor acrescimo e acrescimo enorme devem fechar o balanco | valor,juros: ('150.01', '0.01'); ('1500', '1350.00') | Devem fechar o balanco | `test_qa_pagamentos.py::test_menor_acrescimo_e_acrescimo_enorme_devem_fechar_o_balanco` |
| diferença: juros, multa, desconto | Pagamento parcial com baixar em fatura com pagamento anterior | — | Pagamento parcial com baixar em fatura com pagamento anterior | `test_qa_pagamentos.py::test_pagamento_parcial_com_baixar_em_fatura_com_pagamento_anterior` |
| boleto | Boleto deve normalizar codigo e aceitar somente pdf | — | Deve normalizar codigo e aceitar somente pdf | `test_qa_pagamentos.py::test_boleto_deve_normalizar_codigo_e_aceitar_somente_pdf` |
| boleto | Boleto deve limpar o codigo e substituir o pdf | — | Deve limpar o codigo e substituir o pdf | `test_qa_pagamentos.py::test_boleto_deve_limpar_o_codigo_e_substituir_o_pdf` |
| boleto | Boleto de parcela inexistente ou nula | — | Boleto de parcela inexistente ou nula | `test_qa_pagamentos.py::test_boleto_de_parcela_inexistente_ou_nula` |
| boleto | Boleto deve truncar nome do arquivo em 120 caracteres | — | Deve truncar nome do arquivo em 120 caracteres | `test_qa_pagamentos.py::test_boleto_deve_truncar_nome_do_arquivo_em_120_caracteres` |
| diários e contas bancárias | Diario com conta bancaria deve herdar a conta contabil | — | Deve herdar a conta contabil | `test_qa_pagamentos.py::test_diario_com_conta_bancaria_deve_herdar_a_conta_contabil` |
| diários e contas bancárias | Conta bancaria deve montar o nome com banco agencia e conta | — | Deve montar o nome com banco agencia e conta | `test_qa_pagamentos.py::test_conta_bancaria_deve_montar_o_nome_com_banco_agencia_e_conta` |
| diários e contas bancárias | Banco deve exibir codigo e nome | — | Deve exibir codigo e nome | `test_qa_pagamentos.py::test_banco_deve_exibir_codigo_e_nome` |
| diários e contas bancárias | Diarios de pagamento deve garantir um diario de banco e nao duplicar | — | Deve garantir um diario de banco e nao duplicar | `test_qa_pagamentos.py::test_diarios_de_pagamento_deve_garantir_um_diario_de_banco_e_nao_duplicar` |
| diários e contas bancárias | Diarios de pagamento nao deve listar diario de vendas | — | Nao deve listar diario de vendas | `test_qa_pagamentos.py::test_diarios_de_pagamento_nao_deve_listar_diario_de_vendas` |
| diários e contas bancárias | Contas da diferenca deve listar so despesa e receita nao obsoletas | — | Deve listar so despesa e receita nao obsoletas | `test_qa_pagamentos.py::test_contas_da_diferenca_deve_listar_so_despesa_e_receita_nao_obsoletas` |
| saldo a pagar / a receber | Contas em aberto deve somar saldo de parcelas abertas por papel | — | Deve somar saldo de parcelas abertas por papel | `test_qa_pagamentos.py::test_contas_em_aberto_deve_somar_saldo_de_parcelas_abertas_por_papel` |
| saldo a pagar / a receber | Fatura cancelada e parcela cancelada nao entram no saldo em aberto | — | Fatura cancelada e parcela cancelada nao entram no saldo em aberto | `test_qa_pagamentos.py::test_fatura_cancelada_e_parcela_cancelada_nao_entram_no_saldo_em_aberto` |
| saldo a pagar / a receber | Residual de linha que nao e contrapartida deve ser zero | — | Deve ser zero | `test_qa_pagamentos.py::test_residual_de_linha_que_nao_e_contrapartida_deve_ser_zero` |
| estorno depois do pagamento | Estornar a baixa tem de devolver o saldo à parcela (senão a dívida some do contas a receber). | — | Deve reabrir a parcela e o saldo | `test_qa_pagamentos.py::test_estorno_de_pagamento_deve_reabrir_a_parcela_e_o_saldo` |
| estorno depois do pagamento | Estornar a fatura com baixa deixaria o pagamento sem documento de origem. | — | Deve ser recusado | `test_qa_pagamentos.py::test_estorno_de_fatura_ja_paga_deve_ser_recusado` |
| concorrência (conexões e transações reais) | Dois recebimentos simultaneos nao podem quitar a mesma parcela duas vezes | — | Nao podem quitar a mesma parcela duas vezes | `test_qa_pagamentos.py::test_dois_recebimentos_simultaneos_nao_podem_quitar_a_mesma_parcela_duas_vezes` |
| concorrência (conexões e transações reais) | Numeracao de lancamentos simultaneos nao repete numero | — | Numeracao de lancamentos simultaneos nao repete numero | `test_qa_pagamentos.py::test_numeracao_de_lancamentos_simultaneos_nao_repete_numero` |
| concorrência (conexões e transações reais) | Dois lancamentos do mesmo rascunho nao podem gerar dois documentos lancados | — | Nao podem gerar dois documentos lancados | `test_qa_pagamentos.py::test_dois_lancamentos_do_mesmo_rascunho_nao_podem_gerar_dois_documentos_lancados` |
| acesso | Rotas financeiras exigem login | — | Rotas financeiras exigem login | `test_qa_financeiro_web.py::test_rotas_financeiras_exigem_login` |
| acesso | Painel deve mostrar contas a pagar e a receber da empresa | — | Deve mostrar contas a pagar e a receber da empresa | `test_qa_financeiro_web.py::test_painel_deve_mostrar_contas_a_pagar_e_a_receber_da_empresa` |
| acesso | Fatura e listas do financeiro abrem para a empresa | — | Fatura e listas do financeiro abrem para a empresa | `test_qa_financeiro_web.py::test_fatura_e_listas_do_financeiro_abrem_para_a_empresa` |
| acesso | Usuario de outra empresa nao deve ver o pagamento alheio | — | Nao deve ver o pagamento alheio | `test_qa_financeiro_web.py::test_usuario_de_outra_empresa_nao_deve_ver_o_pagamento_alheio` |
| formulário de pagamento | Formulario de recebimento deve trazer residual diarios e data | — | Deve trazer residual diarios e data | `test_qa_financeiro_web.py::test_formulario_de_recebimento_deve_trazer_residual_diarios_e_data` |
| formulário de pagamento | Formulario de pagamento de linha que nao e contrapartida deve redirecionar | — | Deve redirecionar | `test_qa_financeiro_web.py::test_formulario_de_pagamento_de_linha_que_nao_e_contrapartida_deve_redirecionar` |
| formulário de pagamento | Post de pagamento com valor invalido deve responder 422 com a mensagem | valor,trecho: ('abc', 'Valor inválido'); ('0', 'maior que zero'); ('-5', 'maior que zero') | Deve responder 422 com a mensagem | `test_qa_financeiro_web.py::test_post_de_pagamento_com_valor_invalido_deve_responder_422_com_a_mensagem` |
| formulário de pagamento | Post de pagamento sem diario ou com data invalida deve responder 422 | — | Deve responder 422 | `test_qa_financeiro_web.py::test_post_de_pagamento_sem_diario_ou_com_data_invalida_deve_responder_422` |
| formulário de pagamento | Post de recebimento parcial deve baixar e redirecionar para a fatura | — | Deve baixar e redirecionar para a fatura | `test_qa_financeiro_web.py::test_post_de_recebimento_parcial_deve_baixar_e_redirecionar_para_a_fatura` |
| formulário de pagamento | Post de recebimento em formato brasileiro de milhar deve ser aceito | — | Deve ser aceito | `test_qa_financeiro_web.py::test_post_de_recebimento_em_formato_brasileiro_de_milhar_deve_ser_aceito` |
| formulário de pagamento | Post de pagamento em modal deve devolver json ok | — | Deve devolver json ok | `test_qa_financeiro_web.py::test_post_de_pagamento_em_modal_deve_devolver_json_ok` |
| formulário de pagamento | Post de baixa com desconto sem conta deve pedir a conta da diferenca | — | Deve pedir a conta da diferenca | `test_qa_financeiro_web.py::test_post_de_baixa_com_desconto_sem_conta_deve_pedir_a_conta_da_diferenca` |
| formulário de pagamento | Post de baixa com desconto e conta deve quitar a parcela | — | Deve quitar a parcela | `test_qa_financeiro_web.py::test_post_de_baixa_com_desconto_e_conta_deve_quitar_a_parcela` |
| formulário de pagamento | Post de pagamento repetido deve responder 422 ja baixada | — | Deve responder 422 ja baixada | `test_qa_financeiro_web.py::test_post_de_pagamento_repetido_deve_responder_422_ja_baixada` |
| boleto | Boleto form e post com codigo devem gravar na parcela | — | Devem gravar na parcela | `test_qa_financeiro_web.py::test_boleto_form_e_post_com_codigo_devem_gravar_na_parcela` |
| boleto | Boleto com arquivo que nao e pdf deve responder 422 | — | Deve responder 422 | `test_qa_financeiro_web.py::test_boleto_com_arquivo_que_nao_e_pdf_deve_responder_422` |
| boleto | Boleto pdf deve ser baixado inline e 404 quando nao existe | — | Deve ser baixado inline e 404 quando nao existe | `test_qa_financeiro_web.py::test_boleto_pdf_deve_ser_baixado_inline_e_404_quando_nao_existe` |
| boleto | Boleto de linha sem parcela deve redirecionar | — | Deve redirecionar | `test_qa_financeiro_web.py::test_boleto_de_linha_sem_parcela_deve_redirecionar` |
| boleto | Pagamento com boleto junto deve salvar o boleto mesmo se a baixa falhar | — | Deve salvar o boleto mesmo se a baixa falhar | `test_qa_financeiro_web.py::test_pagamento_com_boleto_junto_deve_salvar_o_boleto_mesmo_se_a_baixa_falhar` |
| boleto | Pagamento com acao boleto nao deve baixar a parcela | — | Nao deve baixar a parcela | `test_qa_financeiro_web.py::test_pagamento_com_acao_boleto_nao_deve_baixar_a_parcela` |
| comissão | Gerar comissao sem selecao deve avisar e voltar | — | Deve avisar e voltar | `test_qa_financeiro_web.py::test_gerar_comissao_sem_selecao_deve_avisar_e_voltar` |
| comissão | Gerar comissao com linha invalida deve mostrar o erro | — | Deve mostrar o erro | `test_qa_financeiro_web.py::test_gerar_comissao_com_linha_invalida_deve_mostrar_o_erro` |
| comissão | Gerar comissao valida deve criar fatura em rascunho e abri la | — | Deve criar fatura em rascunho e abri la | `test_qa_financeiro_web.py::test_gerar_comissao_valida_deve_criar_fatura_em_rascunho_e_abri_la` |
| pedidos e carrinho | Confirmar pedido pela rota deve mudar o estado e gerar carrinho | — | Deve mudar o estado e gerar carrinho | `test_qa_financeiro_web.py::test_confirmar_pedido_pela_rota_deve_mudar_o_estado_e_gerar_carrinho` |
| pedidos e carrinho | Confirmar e faturar deve abrir a fatura em rascunho | — | Deve abrir a fatura em rascunho | `test_qa_financeiro_web.py::test_confirmar_e_faturar_deve_abrir_a_fatura_em_rascunho` |
| pedidos e carrinho | Confirmar e faturar pedido inexistente deve voltar com erro | — | Deve voltar com erro | `test_qa_financeiro_web.py::test_confirmar_e_faturar_pedido_inexistente_deve_voltar_com_erro` |
| pedidos e carrinho | Botao faturas do pedido sem fatura avisa e com uma abre direto | — | Botao faturas do pedido sem fatura avisa e com uma abre direto | `test_qa_financeiro_web.py::test_botao_faturas_do_pedido_sem_fatura_avisa_e_com_uma_abre_direto` |
| pedidos e carrinho | Imprimir e pdf do pedido devem responder | — | Devem responder | `test_qa_financeiro_web.py::test_imprimir_e_pdf_do_pedido_devem_responder` |
| pedidos e carrinho | Carrinho pelas rotas conclui cancela e reabre | — | Carrinho pelas rotas conclui cancela e reabre | `test_qa_financeiro_web.py::test_carrinho_pelas_rotas_conclui_cancela_e_reabre` |
| pedidos e carrinho | Emitir nfe e nfce da fatura redirecionam para o fiscal | — | Emitir nfe e nfce da fatura redirecionam para o fiscal | `test_qa_financeiro_web.py::test_emitir_nfe_e_nfce_da_fatura_redirecionam_para_o_fiscal` |
| períodos | Atalhos de periodo devem devolver o intervalo correto | parametrizado | Devem devolver o intervalo correto | `test_qa_relatorios_web.py::test_atalhos_de_periodo_devem_devolver_o_intervalo_correto` |
| períodos | Atalho desconhecido ou personalizado deve devolver none | — | Deve devolver none | `test_qa_relatorios_web.py::test_atalho_desconhecido_ou_personalizado_deve_devolver_none` |
| períodos | Periodo deve completar datas e inverter quando de maior que ate | — | Deve completar datas e inverter quando de maior que ate | `test_qa_relatorios_web.py::test_periodo_deve_completar_datas_e_inverter_quando_de_maior_que_ate` |
| períodos | Nome do pdf deve trazer titulo e periodo | — | Deve trazer titulo e periodo | `test_qa_relatorios_web.py::test_nome_do_pdf_deve_trazer_titulo_e_periodo` |
| formatadores | Num cont deve formatar em reais com negativo entre parenteses | parametrizado | Deve formatar em reais com negativo entre parenteses | `test_qa_relatorios_web.py::test_num_cont_deve_formatar_em_reais_com_negativo_entre_parenteses` |
| formatadores | Pct cont deve formatar percentual com uma casa | parametrizado | Deve formatar percentual com uma casa | `test_qa_relatorios_web.py::test_pct_cont_deve_formatar_percentual_com_uma_casa` |
| formatadores | Data e uuid do filtro devem ignorar valor invalido | — | Devem ignorar valor invalido | `test_qa_relatorios_web.py::test_data_e_uuid_do_filtro_devem_ignorar_valor_invalido` |
| montagem sem movimento | Relatorios de empresa sem movimento devem vir vazios e equilibrados | — | Devem vir vazios e equilibrados | `test_qa_relatorios_web.py::test_relatorios_de_empresa_sem_movimento_devem_vir_vazios_e_equilibrados` |
| montagem sem movimento | Dre deve ignorar lancamento fora do periodo e incluir rascunho so se pedido | — | Deve ignorar lancamento fora do periodo e incluir rascunho so se pedido | `test_qa_relatorios_web.py::test_dre_deve_ignorar_lancamento_fora_do_periodo_e_incluir_rascunho_so_se_pedido` |
| montagem sem movimento | Razao de conta inexistente ou sem filtro nao deve quebrar | — | Nao deve quebrar | `test_qa_relatorios_web.py::test_razao_de_conta_inexistente_ou_sem_filtro_nao_deve_quebrar` |
| telas e PDF | Tela do relatorio deve abrir com padroes e link de pdf | parametrizado | Deve abrir com padroes e link de pdf | `test_qa_relatorios_web.py::test_tela_do_relatorio_deve_abrir_com_padroes_e_link_de_pdf` |
| telas e PDF | Pdf do relatorio deve vir como anexo pdf | parametrizado | Deve vir como anexo pdf | `test_qa_relatorios_web.py::test_pdf_do_relatorio_deve_vir_como_anexo_pdf` |
| telas e PDF | Pdf de relatorio desconhecido deve redirecionar para a dre | — | Deve redirecionar para a dre | `test_qa_relatorios_web.py::test_pdf_de_relatorio_desconhecido_deve_redirecionar_para_a_dre` |
| telas e PDF | Dre deve aceitar todas as combinacoes de filtro sem erro | parametrizado | Deve aceitar todas as combinacoes de filtro sem erro | `test_qa_relatorios_web.py::test_dre_deve_aceitar_todas_as_combinacoes_de_filtro_sem_erro` |
| telas e PDF | Balanco deve oferecer atalhos de data e aceitar posicao personalizada | — | Deve oferecer atalhos de data e aceitar posicao personalizada | `test_qa_relatorios_web.py::test_balanco_deve_oferecer_atalhos_de_data_e_aceitar_posicao_personalizada` |
| telas e PDF | Razao deve filtrar pela conta e mostrar os lancamentos | — | Deve filtrar pela conta e mostrar os lancamentos | `test_qa_relatorios_web.py::test_razao_deve_filtrar_pela_conta_e_mostrar_os_lancamentos` |
| telas e PDF | Dre da tela deve somar a receita lancada na empresa | — | Deve somar a receita lancada na empresa | `test_qa_relatorios_web.py::test_dre_da_tela_deve_somar_a_receita_lancada_na_empresa` |
| telas e PDF | Relatorios exigem login | — | Relatorios exigem login | `test_qa_relatorios_web.py::test_relatorios_exigem_login` |
| bancos | Banco deve ser criado lido e alterado pela tela | — | Deve ser criado lido e alterado pela tela | `test_qa_financeiro_cadastros_web.py::test_banco_deve_ser_criado_lido_e_alterado_pela_tela` |
| bancos | Banco sem campo obrigatorio deve reabrir o formulario com erro | dados: {'codigo': '', 'nome': 'Sem código'}; {'codigo': '999', 'nome': ''}; {} | Deve reabrir o formulario com erro | `test_qa_financeiro_cadastros_web.py::test_banco_sem_campo_obrigatorio_deve_reabrir_o_formulario_com_erro` |
| bancos | Banco de outra empresa nao deve abrir | — | Nao deve abrir | `test_qa_financeiro_cadastros_web.py::test_banco_de_outra_empresa_nao_deve_abrir` |
| contas bancárias e diários | Conta bancaria deve montar o nome ao salvar pela tela | — | Deve montar o nome ao salvar pela tela | `test_qa_financeiro_cadastros_web.py::test_conta_bancaria_deve_montar_o_nome_ao_salvar_pela_tela` |
| contas bancárias e diários | Diario deve ser criado com tipo e codigo e exigir os dois | — | Deve ser criado com tipo e codigo e exigir os dois | `test_qa_financeiro_cadastros_web.py::test_diario_deve_ser_criado_com_tipo_e_codigo_e_exigir_os_dois` |
| contas bancárias e diários | Diario com codigo duplicado deve ser tratado sem erro 500 | — | Deve ser tratado sem erro 500 | `test_qa_financeiro_cadastros_web.py::test_diario_com_codigo_duplicado_deve_ser_tratado_sem_erro_500` |
| plano de contas e grupos | Conta do plano deve ser criada com grupo calculado e exigir tipo | — | Deve ser criada com grupo calculado e exigir tipo | `test_qa_financeiro_cadastros_web.py::test_conta_do_plano_deve_ser_criada_com_grupo_calculado_e_exigir_tipo` |
| plano de contas e grupos | Grupo com prefixo final menor que o inicial deve ser recusado | — | Deve ser recusado | `test_qa_financeiro_cadastros_web.py::test_grupo_com_prefixo_final_menor_que_o_inicial_deve_ser_recusado` |
| plano de contas e grupos | Grupo sem nome deve ser recusado | — | Deve ser recusado | `test_qa_financeiro_cadastros_web.py::test_grupo_sem_nome_deve_ser_recusado` |
| plano de contas e grupos | Listas e formularios novos do financeiro abrem | — | Listas e formularios novos do financeiro abrem | `test_qa_financeiro_cadastros_web.py::test_listas_e_formularios_novos_do_financeiro_abrem` |

## Casos que já existiam (mantidos)

41 casos

| Grupo | Caso | Entrada | Resultado esperado | Arquivo::teste |
|---|---|---|---|---|
| — | Lancamento precisa fechar e trava depois | — | Lancamento precisa fechar e trava depois | `test_fatura.py::test_lancamento_precisa_fechar_e_trava_depois` |
| — | Venda confirma e lancar gera receber receita e custo | — | Venda confirma e lancar gera receber receita e custo | `test_fatura.py::test_venda_confirma_e_lancar_gera_receber_receita_e_custo` |
| — | Compra confirmada gera fatura de fornecedor | — | Compra confirmada gera fatura de fornecedor | `test_fatura.py::test_compra_confirmada_gera_fatura_de_fornecedor` |
| — | Entrada confirmada gera compra e fatura ligada | — | Entrada confirmada gera compra e fatura ligada | `test_fatura.py::test_entrada_confirmada_gera_compra_e_fatura_ligada` |
| — | Fatura adiada deixa a compra sem fatura ate pedir | — | Fatura adiada deixa a compra sem fatura ate pedir | `test_fatura.py::test_fatura_adiada_deixa_a_compra_sem_fatura_ate_pedir` |
| — | Fatura da empresa a nao aparece na b | — | Fatura da empresa a nao aparece na b | `test_fatura.py::test_fatura_da_empresa_a_nao_aparece_na_b` |
| — | Menus de venda compra e lancamento | — | Menus de venda compra e lancamento | `test_fatura.py::test_menus_de_venda_compra_e_lancamento` |
| — | Receita, CMV e estoque vêm do tipo do cadastro do produto (e não das contas padrão). | — | Receita, CMV e estoque vêm do tipo do cadastro do produto (e não das contas padrão). | `test_fatura.py::test_contas_do_tipo_de_produto_valem_na_venda_e_na_compra` |
| — | Comissao provisiona na fatura e a fatura de comissao baixa a provisao | — | Comissao provisiona na fatura e a fatura de comissao baixa a provisao | `test_fatura.py::test_comissao_provisiona_na_fatura_e_a_fatura_de_comissao_baixa_a_provisao` |
| — | Pagar e receber baixam a linha da fatura com banco e fecham parcelas | — | Pagar e receber baixam a linha da fatura com banco e fecham parcelas | `test_fatura.py::test_pagar_e_receber_baixam_a_linha_da_fatura_com_banco_e_fecham_parcelas` |
| — | Baixa parcial desconta do residual e so fecha quando zera | — | Baixa parcial desconta do residual e so fecha quando zera | `test_fatura.py::test_baixa_parcial_desconta_do_residual_e_so_fecha_quando_zera` |
| — | Pagar a mais lanca a diferenca na conta de despesa e a menos pode virar desconto | — | Pode virar desconto | `test_fatura.py::test_pagar_a_mais_lanca_a_diferenca_na_conta_de_despesa_e_a_menos_pode_virar_desconto` |
| — | Boleto da parcela guarda codigo e pdf em tabela propria | — | Boleto da parcela guarda codigo e pdf em tabela propria | `test_fatura.py::test_boleto_da_parcela_guarda_codigo_e_pdf_em_tabela_propria` |
| — | Financeiro vai para a nuvem com parcelas pagas e pdf do boleto | — | Financeiro vai para a nuvem com parcelas pagas e pdf do boleto | `test_fatura.py::test_financeiro_vai_para_a_nuvem_com_parcelas_pagas_e_pdf_do_boleto` |
| — | Confirmar pedido gera o carrinho que controla entrega e recebimento | — | Confirmar pedido gera o carrinho que controla entrega e recebimento | `test_fatura.py::test_confirmar_pedido_gera_o_carrinho_que_controla_entrega_e_recebimento` |
| — | Padroes e resumo | — | Padroes e resumo | `test_pagamentos.py::test_padroes_e_resumo` |
| — | Parcelas somam o total e a ultima absorve o arredondamento | — | Parcelas somam o total e a ultima absorve o arredondamento | `test_pagamentos.py::test_parcelas_somam_o_total_e_a_ultima_absorve_o_arredondamento` |
| — | Condicao precisa somar cem por cento | — | Condicao precisa somar cem por cento | `test_pagamentos.py::test_condicao_precisa_somar_cem_por_cento` |
| — | Telas de pagamentos do administrador | — | Telas de pagamentos do administrador | `test_pagamentos.py::test_telas_de_pagamentos_do_administrador` |
| — | Dre na ordem da lei com subtotais e resultado que fecha | — | Dre na ordem da lei com subtotais e resultado que fecha | `test_dre.py::test_dre_na_ordem_da_lei_com_subtotais_e_resultado_que_fecha` |
| — | Percentual da receita liquida e ocultar blocos zerados | — | Percentual da receita liquida e ocultar blocos zerados | `test_dre.py::test_percentual_da_receita_liquida_e_ocultar_blocos_zerados` |
| — | Comparacao com periodo anterior e variacao | — | Comparacao com periodo anterior e variacao | `test_dre.py::test_comparacao_com_periodo_anterior_e_variacao` |
| — | Mes a mes fecha com o periodo inteiro | — | Mes a mes fecha com o periodo inteiro | `test_dre.py::test_mes_a_mes_fecha_com_o_periodo_inteiro` |
| — | Rascunho e diario so entram se pedidos | — | Rascunho e diario so entram se pedidos | `test_dre.py::test_rascunho_e_diario_so_entram_se_pedidos` |
| — | Detalhe esconde linhas e cada conta tem pai | — | Detalhe esconde linhas e cada conta tem pai | `test_dre.py::test_detalhe_esconde_linhas_e_cada_conta_tem_pai` |
| — | Periodo anterior | parametrizado | Periodo anterior | `test_dre.py::test_periodo_anterior` |
| — | Mesmo periodo do ano anterior e atalhos | — | Mesmo periodo do ano anterior e atalhos | `test_dre.py::test_mesmo_periodo_do_ano_anterior_e_atalhos` |
| — | O valor do relatório abre os itens de diário e a soma deles é o próprio valor (por coluna, conta e grupo). | — | O valor do relatório abre os itens de diário e a soma deles é o próprio valor (por coluna, conta e grupo). | `test_dre.py::test_valor_clicado_fecha_com_os_itens_de_diario` |
| — | Relatorios seguem o plano e ignoram rascunho | — | Relatorios seguem o plano e ignoram rascunho | `test_relatorios_financeiros.py::test_relatorios_seguem_o_plano_e_ignoram_rascunho` |
| — | Prefixo como no odoo | — | Prefixo como no odoo | `test_plano_contas.py::test_prefixo_como_no_odoo` |
| — | Grupo pelo prefixo pai e conciliacao | — | Grupo pelo prefixo pai e conciliacao | `test_plano_contas.py::test_grupo_pelo_prefixo_pai_e_conciliacao` |
| — | Plano padrao deixa clientes e bancos de fora | — | Plano padrao deixa clientes e bancos de fora | `test_plano_contas.py::test_plano_padrao_deixa_clientes_e_bancos_de_fora` |
| — | Menu e telas | — | Menu e telas | `test_plano_contas.py::test_menu_e_telas` |
| — | Regra abre contas no grupo da empresa | — | Regra abre contas no grupo da empresa | `test_contas_cliente.py::test_regra_abre_contas_no_grupo_da_empresa` |
| — | Pedido de venda usa a sequencia configurada | — | Pedido de venda usa a sequencia configurada | `test_sequencias_fatura.py::test_pedido_de_venda_usa_a_sequencia_configurada` |
| — | Pedidos em rascunho abrem a janela de produtos | — | Pedidos em rascunho abrem a janela de produtos | `test_sequencias_fatura.py::test_pedidos_em_rascunho_abrem_a_janela_de_produtos` |
| — | Confirmar e faturar comissao bloqueio e impressao | — | Confirmar e faturar comissao bloqueio e impressao | `test_sequencias_fatura.py::test_confirmar_e_faturar_comissao_bloqueio_e_impressao` |
| — | Fatura gera parcelas pela condicao e confere a soma | — | Fatura gera parcelas pela condicao e confere a soma | `test_sequencias_fatura.py::test_fatura_gera_parcelas_pela_condicao_e_confere_a_soma` |
| — | Contrapartida usa a conta do proprio parceiro | — | Contrapartida usa a conta do proprio parceiro | `test_sequencias_fatura.py::test_contrapartida_usa_a_conta_do_proprio_parceiro` |
| — | Botao faturas do pedido abre a fatura | — | Botao faturas do pedido abre a fatura | `test_sequencias_fatura.py::test_botao_faturas_do_pedido_abre_a_fatura` |
| — | Contabilizacao soma debitos e creditos | — | Contabilizacao soma debitos e creditos | `test_sequencias_fatura.py::test_contabilizacao_soma_debitos_e_creditos` |

## Cobertura e achados

- `mooduo_fatura` e `mooduo_financeiro` já passavam de 88% de linhas antes deste trabalho; o buraco real estava nas
  **regras de borda** (valor zero/negativo/máximo, data inválida, parcelas que não fecham, baixa repetida,
  concorrência) e nas **rotas HTTP** (`fatura_web.py` 41%, `financeiro_web.py` 29%). Os testes novos miram nisso.
- Concorrência usa duas ou mais conexões reais (threads) numa empresa criada só para o teste (`tests/qa_helpers.py`),
  que é apagada ao final. A baixa simultânea da mesma parcela e a primeira numeração simultânea de uma empresa
  nova revelaram bugs reais (BUG-003 e BUG-005, corrigidos).
- Estorno depois da baixa (BUG-001 e BUG-002) segue **aberto**: os testes estão como `xfail(strict=True)` e
  viram falha vermelha no dia em que o comportamento for corrigido (aí é só remover o `xfail`).
- Fora do escopo desta rodada: cálculo de imposto na entrada de NF-e (ver `docs/qa/entrada.md`).

