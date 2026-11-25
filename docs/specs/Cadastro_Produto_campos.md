# Cadastro de Produto — mapa da especificação para os campos

Cada item de `docs/specs/Cadastro_Produto.md` e o campo que o guarda no modelo `core.produto`.
Os nomes descrevem o dado (nenhum nome físico do banco antigo). Fonte única: `mooduo/addons/mooduo_catalogo/campos.py` (o teste `tests/test_cadastro_produto.py` confere que todo item tem campo no modelo e no formulário).


## Cadastro

| Bloco | Item da especificação | Campo | Tipo | Observação |
|---|---|---|---|---|
| Identificação | Código interno (gerado pelo sistema) | `codigo_interno` | inteiro | gerado pelo banco, somente leitura |
| Identificação | Código visível ao operador | `sku` | texto |  |
| Identificação | Nome | `nome` | texto |  |
| Identificação | Código de barras | `gtin` | texto |  |
| Identificação | Código da empresa | `codigo_empresa` | texto |  |
| Identificação | Código original | `codigo_original` | texto |  |
| Identificação | Código do fornecedor | `codigo_fornecedor` | texto |  |
| Identificação | Referência do fornecedor | `referencia_fornecedor` | texto |  |
| Fiscal | NCM | `ncm_id` | busca → `fiscal.ncm` | só registros existentes e visíveis |
| Fiscal | CEST | `cest_id` | busca → `fiscal.cest` | só registros existentes e visíveis |
| Fiscal | Grupo de tributação | `grupo_tributacao_id` | busca → `fiscal.grupo_tributacao` | só registros existentes e visíveis |
| Embalagem | Grade | `grade` | texto |  |
| Embalagem | Unidade | `uom` | texto |  |
| Embalagem | Embalagem | `embalagem` | texto |  |
| Embalagem | Quantidade por embalagem | `quantidade_embalagem` | número |  |
| Embalagem | Peso líquido | `peso_liquido` | número |  |
| Embalagem | Peso bruto | `peso_bruto` | número |  |
| Classificação | Fabricante | `fabricante_id` | busca → `catalogo.fabricante` | só registros existentes e visíveis |
| Classificação | Marca | `marca_id` | busca → `catalogo.marca` | só registros existentes e visíveis |
| Classificação | Linha | `linha_id` | busca → `catalogo.linha` | só registros existentes e visíveis |
| Classificação | Sublinha | `sublinha_id` | busca → `catalogo.sublinha` | só registros existentes e visíveis |
| Outros dados | Cor | `cor` | texto |  |
| Outros dados | Localização | `localizacao` | texto |  |
| Fiscal | Tipo de produto | `tipo_produto` | lista de opções |  |
| Outros dados | Classe de desconto | `classe_desconto` | texto |  |
| Outros dados | Classe de comissão | `classe_comissao` | texto |  |
| Classificação | Categoria | `categoria` | texto |  |
| Observação | Observação | `observacao` | texto longo |  |

## Formação de Preço

| Bloco | Item da especificação | Campo | Tipo | Observação |
|---|---|---|---|---|
| Custos | Valor de compra | `valor_compra` | dinheiro |  |
| Custos | Compra média | `custo_medio_compra` | dinheiro |  |
| Custos | Compra anterior | `valor_compra_anterior` | dinheiro |  |
| Custos | IPI de compra | `ipi_compra_percentual` | número (%) |  |
| Custos | Custo fixo | `custo_fixo_percentual` | número (%) |  |
| Custos | Custo variável | `custo_variavel_percentual` | número (%) |  |
| Custos | Frete | `frete_percentual` | número (%) |  |
| Custos | Comissão de varejo | `comissao_varejo_percentual` | número (%) |  |
| Custos | Comissão de atacado | `comissao_atacado_percentual` | número (%) |  |
| Custos | Comissão geral | `comissao_geral_percentual` | número (%) |  |
| Custos | ICMS de compra | `icms_compra_percentual` | número (%) |  |
| Custos | ICMS de venda | `icms_venda_percentual` | número (%) |  |
| Custos | FECOEP | `fecoep_percentual` | número (%) |  |
| Custos | ICMS ST unitário de compra | `icms_st_compra_valor` | número |  |
| Custos | Custo de varejo | `custo_varejo` | dinheiro | calculado e guardado |
| Custos | Custo de atacado | `custo_atacado` | dinheiro | calculado e guardado |
| Preços | Preço de varejo | `preco_base` | número |  |
| Preços | Preço de atacado | `preco_atacado` | dinheiro |  |
| Preços | Preço a prazo | `preco_prazo` | dinheiro |  |
| Preços | Preço de caixa | `preco_caixa` | dinheiro |  |
| Preços | Preço de revendedor | `preco_revendedor` | dinheiro |  |
| Preços | Margem de varejo | `margem_varejo` | número (%) |  |
| Preços | Margem de atacado | `margem_atacado` | número (%) |  |
| Preços | Margem de revenda | `margem_revenda` | número (%) |  |
| Preços | Percentual de atacado | `percentual_atacado` | número (%) |  |
| Preços | Quantidade mínima de atacado | `quantidade_minima_atacado` | número |  |
| Preços | Desconto à vista | `desconto_avista_percentual` | número (%) |  |
| Preços extras | Preço de varejo extra 1 | `preco_varejo_extra_1` | dinheiro |  |
| Preços extras | Preço de varejo extra 2 | `preco_varejo_extra_2` | dinheiro |  |
| Preços extras | Preço de atacado extra 1 | `preco_atacado_extra_1` | dinheiro |  |
| Preços extras | Preço de atacado extra 2 | `preco_atacado_extra_2` | dinheiro |  |
| Promoção | Em promoção | `em_promocao` | sim/não |  |
| Promoção | Valor da promoção | `preco_promocao` | dinheiro |  |
| Promoção | Percentual da promoção | `percentual_promocao` | número (%) |  |
| Promoção | Data inicial | `promocao_inicio` | data |  |
| Promoção | Data final | `promocao_fim` | data |  |

## Tributação de Saída

| Bloco | Item da especificação | Campo | Tipo | Observação |
|---|---|---|---|---|
| ICMS | Origem | `origem_mercadoria` | lista de opções |  |
| ICMS | CST/CSOSN | `icms_cst_csosn` | lista de opções |  |
| ICMS | Classificação fiscal | `classificacao_fiscal` | texto |  |
| ICMS | Alíquota | `icms_aliquota` | número (%) |  |
| ICMS | Alíquota de crédito | `icms_aliquota_credito` | número (%) |  |
| ICMS | FECOEP | `icms_fecoep_percentual` | número (%) |  |
| ICMS | Redução da base de cálculo | `icms_reducao_base_percentual` | número (%) | CST 20; ver docs/fiscal/REDUCAO_BASE_ICMS.md |
| ICMS | Fundamento da redução | `icms_reducao_base_fundamento` | texto |  |
| ICMS | Condição da redução | `icms_reducao_base_condicao` | texto longo |  |
| ICMS | Código do selo | `codigo_selo` | texto |  |
| ICMS | Enquadramento de IPI | `ipi_enquadramento` | texto |  |
| Redução por UF | Grade de redução por UF (UF, redução ICMS, redução ST, consumidor/contribuinte/produtor rural) | `reducoes_uf_ids` | grade → `catalogo.produto_reducao_uf` |  |
| ICMS próprio/ST | Modalidade ICMS | `icms_modalidade_bc` | lista de opções |  |
| ICMS próprio/ST | Modalidade ST | `icms_st_modalidade_bc` | lista de opções |  |
| ICMS próprio/ST | MVA | `icms_st_mva_percentual` | número (%) |  |
| ICMS próprio/ST | Alíquota ST | `icms_st_aliquota` | número (%) |  |
| Monofásico/combustível | Ad rem retido | `combustivel_ad_rem_icms_retido` | número |  |
| Monofásico/combustível | % biodiesel | `biodiesel_percentual` | número (%) |  |
| Monofásico/combustível | Grade origem do combustível (indicador, UF, percentual) | `origens_combustivel_ids` | grade → `catalogo.produto_origem_combustivel` |  |
| Desoneração | Motivo | `desoneracao_motivo` | lista de opções |  |
| Desoneração | Alíquota | `desoneracao_aliquota` | número (%) |  |
| Desoneração | Deduz ICMS desonerado | `deduz_icms_desonerado` | sim/não |  |
| IBPT | Nacional | `ibpt_aliquota_nacional` | número (%) |  |
| IBPT | Importada | `ibpt_aliquota_importada` | número (%) |  |
| Reforma tributária | CST IBS/CBS | `ibs_cbs_cst` | lista de opções | calculado e guardado |
| Reforma tributária | Classe tributária | `ibs_cbs_classe_tributaria` | texto | calculado e guardado |
| Reforma tributária | % CBS | `cbs_percentual` | número (%) | calculado e guardado |
| Reforma tributária | Redução CBS | `cbs_reducao_percentual` | número (%) | calculado e guardado |
| Reforma tributária | Redução IBS UF | `ibs_uf_reducao_percentual` | número (%) | calculado e guardado |
| Reforma tributária | Redução IBS município | `ibs_municipio_reducao_percentual` | número (%) | calculado e guardado |
| Reforma tributária | CST IS | `imposto_seletivo_cst` | texto |  |
| Reforma tributária | Classe IS | `imposto_seletivo_classe_tributaria` | texto |  |
| Reforma tributária | Usar tributação padrão | `usar_tributacao_padrao` | sim/não |  |

## PIS/COFINS/IPI

| Bloco | Item da especificação | Campo | Tipo | Observação |
|---|---|---|---|---|
| Saída | CST PIS | `pis_cst_saida` | lista de opções |  |
| Saída | CST COFINS | `cofins_cst_saida` | lista de opções |  |
| Saída | % PIS | `pis_percentual_saida` | número (%) |  |
| Saída | % COFINS | `cofins_percentual_saida` | número (%) |  |
| Saída | CST IPI | `ipi_cst_saida` | lista de opções |  |
| Saída | Tipo alíquota IPI | `ipi_tipo_aliquota_saida` | lista de opções |  |
| Saída | CFOP | `cfop_saida` | texto |  |
| Saída | Natureza da receita | `natureza_receita` | texto |  |
| Entrada | CST PIS | `pis_cst_entrada` | lista de opções |  |
| Entrada | CST COFINS | `cofins_cst_entrada` | lista de opções |  |
| Entrada | % PIS | `pis_percentual_entrada` | número (%) |  |
| Entrada | % COFINS | `cofins_percentual_entrada` | número (%) |  |
| Entrada | CST IPI | `ipi_cst_entrada` | lista de opções |  |
| Entrada | Tipo alíquota IPI | `ipi_tipo_aliquota_entrada` | lista de opções |  |
| Entrada | % IPI | `ipi_percentual_entrada` | número (%) |  |
| Entrada | CFOP | `cfop_entrada` | texto |  |

## Outros

| Bloco | Item da especificação | Campo | Tipo | Observação |
|---|---|---|---|---|
| Estoque/prazo | Estoque máximo | `estoque_maximo` | número |  |
| Estoque/prazo | Estoque mínimo | `estoque_minimo` | número |  |
| Estoque/prazo | Dias de venda | `dias_venda` | inteiro |  |
| Estoque/prazo | Dias de reposição | `dias_reposicao` | inteiro |  |
| Estoque/prazo | Dias do período | `dias_periodo` | inteiro |  |
| Estoque/prazo | Saídas do período | `saidas_periodo` | número |  |
| Estoque/prazo | Dias de vencimento na balança | `dias_validade_balanca` | inteiro |  |
| Estoque/prazo | Data da última compra | `ultima_compra_data` | data |  |
| Estoque/prazo | Quantidade da última compra | `ultima_compra_quantidade` | número |  |
| Estoque/prazo | Desconto máximo | `desconto_maximo_percentual` | número (%) |  |
| Estoque/prazo | Registro Anvisa | `registro_anvisa` | texto |  |
| ANP/GLP | Descrição ANP | `anp_descricao` | texto |  |
| ANP/GLP | % GLP | `glp_percentual` | número (%) |  |
| ANP/GLP | % gás nacional | `gas_natural_nacional_percentual` | número (%) |  |
| ANP/GLP | % gás importado | `gas_natural_importado_percentual` | número (%) |  |
| ANP/GLP | Valor por kg | `glp_valor_kg` | número |  |
| Espécies de pagamento | Grade de espécies de pagamento | `especies_pagamento_ids` | grade → `catalogo.produto_especie_pagamento` |  |

## Opções Sim/Não

| Bloco | Item da especificação | Campo | Tipo | Observação |
|---|---|---|---|---|
| Situação | Inativo | `inativo` | sim/não |  |
| Situação | Data em que ficou inativo | `inativo_desde` | data e hora | somente leitura |
| Controles | Controla validade | `controla_validade` | sim/não |  |
| Controles | Controla série | `controla_serie` | sim/não |  |
| Venda | Permite alterar descrição na venda | `permite_alterar_descricao` | sim/não |  |
| Tipo | Mão de obra | `mao_de_obra` | sim/não |  |
| Farmácia | Controlado | `controlado` | sim/não |  |
| Tipo | Combustível | `combustivel` | sim/não |  |
| Farmácia | Antibiótico | `antibiotico` | sim/não |  |
| Farmácia | Farmácia Popular | `farmacia_popular` | sim/não |  |
| Tipo | De terceiros | `de_terceiros` | sim/não |  |
| Balança | Balança | `balanca` | sim/não |  |
| Balança | Balança checkout | `balanca_checkout` | sim/não |  |
| Balança | Balança por peso | `balanca_por_peso` | sim/não |  |
| Balança | Fracionado | `fracionado` | sim/não |  |
| Tipo | Diversos | `diversos` | sim/não |  |
| Comissão | Não gera comissão | `nao_gera_comissao` | sim/não |  |
| Comissão | Não gera comissão na promoção | `nao_gera_comissao_promocao` | sim/não |  |
| Comissão | Não gera comissão na Farmácia Popular | `nao_gera_comissao_farmacia_popular` | sim/não |  |
| Comissão | Usa comissão variável | `usa_comissao_variavel` | sim/não |  |
| Comissão | Usa comissão do produto | `usa_comissao_produto` | sim/não |  |
| Venda | Não valida estoque | `nao_valida_estoque` | sim/não |  |
| Venda | Não valida GTIN | `nao_valida_gtin` | sim/não |  |
| Venda | Não permite desconto | `nao_permite_desconto` | sim/não |  |
| Caixa (PAF) | IPPT | `ippt` | lista de opções |  |
| Caixa (PAF) | IAT | `iat` | lista de opções |  |
| Farmácia | Código da guia da farmácia | `codigo_guia_farmacia` | texto |  |
| Controles | Agrotóxico | `agrotoxico` | sim/não |  |
| Caixa (PAF) | Situação ABC | `situacao_abc` | lista de opções |  |
| Controles | Quantidade de produção | `quantidade_producao` | número |  |
| Controles | Não desconta na OS | `nao_desconta_ordem_servico` | sim/não |  |
| Venda | Código de barras para abatimento na nota | `codigo_barras_abatimento` | texto |  |

## Grades do Produto

| Bloco | Item da especificação | Campo | Tipo | Observação |
|---|---|---|---|---|
| Semelhantes | Semelhantes (código de barras, descrição, quantidade, valor unitário, principal) | `semelhantes_ids` | grade → `catalogo.produto_semelhante` |  |
| Replicação de preço por filial | Replicação de preço por filial (% e valor de varejo e de atacado) | `precos_filial_ids` | grade → `catalogo.produto_preco_filial` |  |
| Referência de fornecedor | Referência de fornecedor (aberta por botão) | `referencias_fornecedor_ids` | grade → `catalogo.produto_referencia_fornecedor` |  |

## Somente Leitura

| Bloco | Item da especificação | Campo | Tipo | Observação |
|---|---|---|---|---|
| Registro | Data de cadastro | `local_created_at` | data e hora | somente leitura |
| Registro | Firma | `empresa_cadastro_id` | busca → `core.company` | somente leitura |
| Registro | Data da última alteração | `local_updated_at` | data e hora | somente leitura |
| Registro | Data da última alteração de preço | `preco_alterado_em` | data e hora | somente leitura |
| Estoque | Estoque atual | `estoque_atual` | número | somente leitura |
| Replicação | Marca de enviado na replicação | `enviado_replicacao` | sim/não | calculado |
| Estoque | Data da última importação de estoque | `estoque_importado_em` | data e hora | somente leitura |

## Grades (linhas do produto)

Gravadas junto com o produto e enviadas dentro do evento `core.produto.alterado`.

- **Redução por UF** — `reducoes_uf_ids` → `catalogo.produto_reducao_uf`: `uf` (UF), `reducao_icms_percentual` (Redução do ICMS (%)), `reducao_st_percentual` (Redução da ST (%)), `aplica_consumidor` (Consumidor), `aplica_contribuinte` (Contribuinte), `aplica_produtor_rural` (Produtor rural)
- **Origem do combustível** — `origens_combustivel_ids` → `catalogo.produto_origem_combustivel`: `indicador_importacao` (Indicador), `uf` (UF de origem), `percentual_originario_uf` (Percentual (%))
- **Formas de pagamento aceitas** — `especies_pagamento_ids` → `catalogo.produto_especie_pagamento`: `especie` (Forma de pagamento)
- **Produtos semelhantes** — `semelhantes_ids` → `catalogo.produto_semelhante`: `codigo_barras` (Código de barras), `descricao` (Descrição), `quantidade` (Quantidade), `valor_unitario` (Valor unitário), `principal` (Principal)
- **Preço por filial** — `precos_filial_ids` → `catalogo.produto_preco_filial`: `filial_id` (Filial), `varejo_percentual` (Varejo (%)), `varejo_valor` (Varejo (R$)), `atacado_percentual` (Atacado (%)), `atacado_valor` (Atacado (R$))
- **Referências de fornecedor** — `referencias_fornecedor_ids` → `catalogo.produto_referencia_fornecedor`: `fornecedor_id` (Fornecedor), `referencia` (Código no fornecedor), `descricao` (Descrição no fornecedor), `unidade_compra` (Unidade de compra), `fator_conversao` (Fator de conversão)

## Tabelas de apoio (buscas)

- **NCM** — `fiscal.ncm`: `codigo`, `descricao`, `ibpt_aliquota_nacional`, `ibpt_aliquota_importada`
- **CEST** — `fiscal.cest`: `codigo`, `descricao`, `segmento`, `ncm_id`
- **Grupo de tributação** — `fiscal.grupo_tributacao`: `nome`, `padrao`, `ibs_cbs_cst`, `ibs_cbs_classe_tributaria`, `cbs_percentual`, `cbs_reducao_percentual`, `ibs_uf_reducao_percentual`, `ibs_municipio_reducao_percentual`, `observacao`
- **Fabricante** — `catalogo.fabricante`: `nome`, `cnpj`
- **Marca** — `catalogo.marca`: `nome`, `fabricante_id`
- **Linha de produtos** — `catalogo.linha`: `nome`
- **Sublinha de produtos** — `catalogo.sublinha`: `nome`, `linha_id`

## Cálculos

- **Custo de varejo / atacado** (`custo_varejo`, `custo_atacado`): valor de compra × (1 + (IPI de compra + frete + custo fixo + custo variável + comissão de varejo ou de atacado + comissão geral + ICMS de venda + FECOEP − ICMS de compra) ÷ 100) + ICMS ST unitário de compra.
- **Preço ↔ margem** (ao salvar): mudou só a margem → preço = custo × (1 + margem ÷ 100); mudou o preço ou o custo → margem = (preço ÷ custo − 1) × 100. Vale para varejo (`preco_base`/`margem_varejo`), atacado (`preco_atacado`/`margem_atacado`) e revenda (`preco_revendedor`/`margem_revenda`, sobre o custo de varejo).
- **Percentual de atacado**: preço de atacado = varejo × (1 − % ÷ 100).
- **Promoção**: desconto (%) ↔ preço promocional; a data final não pode ser antes da inicial; `promocao_vigente` e `preco_venda_atual` (calculados) dizem o preço do dia.
- **Reforma tributária**: CST IBS/CBS, classe tributária, % CBS e reduções vêm do grupo de tributação e são travados no produto; mudar o grupo atualiza os produtos. "Usar tributação padrão" escolhe o grupo marcado como padrão.
- **Auditoria**: `local_updated_at` (toda alteração), `preco_alterado_em` (quando algum preço muda), `inativo_desde` (quando fica inativo), `empresa_cadastro_id` (empresa ativa na criação).

## PDV

`GET /api/pdv/produtos[?q=&alterados_desde=]` e `GET /api/pdv/produtos/{código de barras | código | código interno}`: código de barras (inclusive dos semelhantes), nome, unidade, preços, promoção, estoque, NCM, CEST, CFOP e tributação (ICMS, PIS/COFINS, IBPT, IBS/CBS, Imposto Seletivo). Só a empresa ativa.
