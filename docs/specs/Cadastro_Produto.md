# Especificação — Cadastro de Produto (retaguarda)

Implemente o cadastro de produto da retaguarda. A tela se chama Cadastro de Produto. O produto tem um código interno, gerado pelo sistema, e um código visível para o operador.

Não use os nomes físicos do banco antigo. Nomeie cada campo pelo que ele representa. Busca de NCM, CEST, fabricante, marca, linha, sublinha e grupo de tributação só seleciona um cadastro já existente.

Organize a tela nestas abas.

## CADASTRO
Nome, código de barras, código da empresa, código original, código do fornecedor, referência do fornecedor, NCM, CEST, grupo de tributação, grade, unidade, embalagem, quantidade por embalagem, peso líquido, peso bruto, fabricante, marca, linha, sublinha, cor, localização, tipo de produto, classe de desconto, classe de comissão, categoria e observação.

## FORMAÇÃO DE PREÇO
Custos: valor de compra, compra média, compra anterior, IPI de compra, custo fixo, custo variável, frete, comissão de varejo, comissão de atacado, comissão geral, ICMS de compra, ICMS de venda, FECOEP, ICMS ST unitário de compra, custo de varejo e custo de atacado.
Preços: varejo, atacado, a prazo, caixa, revendedor, margem de varejo, margem de atacado, margem de revenda, percentual de atacado, quantidade mínima de atacado e desconto à vista.
Guarde também dois preços extras de varejo e dois de atacado, fora da grade principal.
Promoção: se está em promoção, valor, percentual, data inicial e data final.

## TRIBUTAÇÃO DE SAÍDA
ICMS: origem, CST ou CSOSN, classificação fiscal, alíquota, alíquota de crédito, FECOEP, código do selo e enquadramento de IPI.
Redução por estado, em grade: UF, redução de ICMS, redução de ST, e se vale para consumidor, contribuinte e produtor rural.
ICMS próprio e substituição: modalidade do ICMS, modalidade da ST, MVA e alíquota da ST.
Monofásico e combustível: ad rem retido, percentual de biodiesel e origem do combustível. Grade da origem: indicador, UF e percentual daquela UF.
Desoneração: motivo, alíquota e se deduz o ICMS desonerado.
IBPT: alíquota nacional e alíquota importada.
Reforma tributária: CST de IBS/CBS, classe tributária, percentual de CBS, redução de CBS, redução de IBS da UF e redução de IBS do município. Esses valores vêm do grupo de tributação e ficam bloqueados para edição manual. No produto, grave também o CST do Imposto Seletivo e a classe tributária do Imposto Seletivo. Há a opção de usar a tributação padrão.

## PIS, COFINS E IPI
Separe entrada e saída.
Saída: CST de PIS, CST de COFINS, percentuais de PIS e COFINS, CST de IPI, tipo de alíquota do IPI, CFOP e natureza da receita.
Entrada: CST de PIS, CST de COFINS, percentuais de PIS e COFINS, CST de IPI, tipo de alíquota do IPI, percentual de IPI e CFOP.

## OUTROS
Estoque e prazo: estoque máximo, estoque mínimo, dias de venda, dias de reposição, dias do período, saídas do período, dias de vencimento na balança, data da última compra, quantidade da última compra, desconto máximo e registro na Anvisa.
ANP e GLP: descrição ANP, percentual de GLP, percentual de gás nacional, percentual de gás importado e valor por quilograma.
Espécies de pagamento permitidas para o produto, em grade.

## OPÇÕES, SIM OU NÃO
Inativo, com a data em que ficou inativo. Controla validade. Controla série. Permite alterar a descrição na venda. Mão de obra. Controlado. Combustível. Antibiótico. Farmácia Popular. De terceiros. Balança. Balança de checkout. Balança por peso. Fracionado. Diversos. Não gera comissão. Não gera comissão na promoção. Não gera comissão na Farmácia Popular. Usa comissão variável. Usa a comissão cadastrada no produto. Não valida estoque. Não valida GTIN. Não permite desconto.
Também: IPPT, IAT, código da guia da farmácia, agrotóxico, situação ABC, quantidade de produção, não desconta na ordem de serviço e código de barras para abatimento na nota.

## GRADES DO PRODUTO
Semelhantes: código de barras, descrição, quantidade, valor unitário e qual é o principal.
Replicação de preço por filial: percentual e valor de varejo e de atacado.
Referência de fornecedor, aberta por um botão.

## SOMENTE LEITURA
Data de cadastro, firma, data da última alteração, data da última alteração de preço, estoque atual, marca de enviado na replicação e data da última importação de estoque.

## Uso no PDV
O PDV usa este cadastro na venda: código de barras, nome, unidade, preços, promoção, estoque, NCM, CFOP e tributação. O cadastro completo fica na retaguarda.
