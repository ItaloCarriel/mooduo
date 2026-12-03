# Controle de caixa unificado (SM-24)

Um modelo só para todos os caixas da empresa. Tela: **PDV › Controle de caixa** (`/pdv/controle`).
Código: `mooduo/addons/mooduo_pos_base/caixa.py` (serviço), `mooduo/web/caixa_controle_web.py` (telas),
migração `mooduo_pos_base/0006_tipos_de_caixa.sql`. Testes: `tests/test_caixa_controle.py`.

## Tipos de caixa (`fin.caixa.tipo`)

| Tipo | Vende no PDV | Recebe títulos | Comandas | Uso |
|---|---|---|---|---|
| `pdv` (padrão) | sim | não | não | caixa do PDV com NFC-e (todos os caixas antigos ficaram neste tipo) |
| `balcao` | sim | sim | não | venda de balcão e recebimento dos pedidos/faturas do balcão (oficina, material de construção) |
| `recebimento` | não | sim | não | crediário, boletos, ordens de serviço, pacotes do pet shop, faturas |
| `comandas` | não | sim | sim | restaurante: o pagamento da comanda entra sozinho na sessão aberta |
| `outros` | não | sim | não | tesouraria, cofre, evento |

Sugestão por segmento (`caixa.TIPOS_POR_SEGMENTO`, o primeiro é o sugerido): varejo → pdv, balcão, recebimento;
vestuário → pdv, recebimento; pet shop → pdv, recebimento; oficina → balcão, recebimento; restaurante e lanchonete →
comandas, pdv; serviços → recebimento, balcão. `tipos_do_segmento()` aceita o segmento da empresa (`varejo`,
`restaurante`, `servicos`) e subsegmentos como `varejo.petshop` ou `Varejo > Oficina Mecânica`.

## Turno (sessão)

Todos os tipos usam `fin.sessao_caixa` (uma aberta por caixa) e `fin.movimento_caixa`:

* **Abertura** com fundo de troco (`caixa.abrir`). Lança caixa geral → gaveta (`auto:pdv_abertura:<sessão>`).
* **Sangria** (limitada ao dinheiro da gaveta) e **suprimento** (`auto:pdv_sangria|pdv_suprimento:<movimento>`).
* **Transferência**: para o banco (sangria + `tesouraria.transferir`, `auto:deposito_caixa_banco:caixa:<movimento>`) ou
  para outro caixa aberto (sangria aqui + suprimento lá, ligados por `origem_id`).
* **Recebimento de título** (`caixa.receber_titulo`): baixa a parcela pelo Financeiro (`pagar_ou_receber`) num diário de
  caixa por forma (dinheiro → conta da gaveta, PIX → banco, cartão → a receber da operadora; diários `CXGAV`, `CXPIX`,
  `CXCCR`, `CXCDB`, `CXBOL` criados no primeiro uso) e grava o movimento `recebimento`. A `chave` evita receber duas
  vezes (clique duplo). **Estorno** (`estornar_recebimento`) estorna a baixa e a parcela volta a ficar em aberto.
* **Comandas**: `rest.pagamento` pago entra como `venda` na sessão do caixa de comandas aberto; quando a comanda vira
  fatura, esses pagamentos baixam a fatura (até o valor dela).
* **Fechamento**: conferência por forma (sistema x contado = diferença em `fin.sessao_forma`). No dinheiro a diferença
  vira quebra (`auto:pdv_quebra_falta|pdv_quebra_sobra:<conferência>`) e o contado volta ao caixa geral
  (`auto:pdv_recolhimento_fechamento:<conferência>`).
* **Relatório do turno**: `/pdv/controle/sessao/<id>/relatorio` (leitura X com o caixa aberto). O cupom de leitura X e
  o de fechamento da impressora do caixa mostram também comandas e recebimentos.

O caixa com computador vinculado só opera naquele computador (mesma regra do PDV, `/pdv/terminais`). Caixa sem
computador (recebimento no escritório) opera em qualquer um. Caixas de recebimento e comandas não aparecem na lista de
venda do PDV (`/pdv`).

## Rotas

| Rota | Tela/ação |
|---|---|
| `GET /pdv/controle` | caixas da loja, tipo, situação, dinheiro na gaveta, abrir; últimos fechamentos |
| `POST /pdv/controle/{caixa}/abrir` | abre com fundo de troco |
| `GET /pdv/controle/sessao/{sessão}` | turno aberto: receber título (busca por cliente, CPF/CNPJ, fatura), sangria, suprimento, transferir, movimentos |
| `POST …/sangria`, `…/suprimento`, `…/transferir`, `…/receber`, `…/estornar/{movimento}` | ações do turno |
| `GET/POST /pdv/controle/sessao/{sessão}/fechar` | conferência e fechamento |
| `GET /pdv/controle/sessao/{sessão}/relatorio` | relatório do turno |
| `GET /pdv/controle/os/{ordem}` | atalho "Receber no caixa" da OS (serviços e pet shop): abre o turno de balcão ou recebimento do usuário com os títulos da OS; sem caixa aberto, orienta a abrir |
| `POST /pdv/controle/os/{ordem}/lancar` | OS ainda aberta: lança o recebimento (fatura), como o botão Receber da OS, e volta ao caixa |

## Fase 2 (taxa de serviço, juros e multa, atalho da OS)

### Taxa de serviço das comandas
* Comanda fechada com pagamentos no caixa de comandas: o consumo é pago primeiro (na ordem dos pagamentos, como a baixa
  da fatura) e o que passa do consumo, até a taxa, é taxa de serviço. A parte fica em `fin_movimento_caixa.taxa_servico`.
* Lançamento `auto:taxa_servico_comanda:<comanda>` (uma vez por comanda, `lancamentos_auto.lancar_taxa_servico`):
  débito na conta da forma (gaveta, banco do PIX ou operadora do cartão, as mesmas da venda do PDV) contra a receita da
  regra **taxa_servico_comanda** (Financeiro › Regras contábeis; padrão `3.1.01.001.011 RECEITA DE TAXA DE SERVIÇO
  (COMANDAS)`, criada no plano). A taxa continua fora da fatura e da NFC-e.
* Relatório do turno: "Vendas" sem a taxa e "Taxa de serviço" à parte; a leitura X/fechamento da impressora mostra
  "Taxa de servico".

### Juros e multa no recebimento pelo caixa
* Cálculo único no Financeiro: `fatura.servico.encargos_de_atraso(parcela)`. A parcela pode ter `multa_pct` e
  `juros_mes_pct` próprios (formulário da parcela › Juros e multa por atraso); vazio vale Configurações › Financeiro ›
  Juros e multa por atraso (`financeiro.multa_atraso` padrão 2%, `financeiro.juros_mora_mes` padrão 1% a.m.,
  `financeiro.carencia_atraso` padrão 0 dia). Multa uma vez; juros simples pró-rata (mês de 30 dias).
* O caixa mostra juros e multa do título vencido e cobra o calculado. Valor menor (desconto) ou zero (isenção) só para
  administrador do sistema, do PDV ou do Financeiro (`caixa.pode_dispensar_encargos`); o dispensado fica no movimento
  (`desconto_encargos`) e no relatório. Valor acima do calculado é recusado.
* Baixa: `pagar_ou_receber(..., encargos={"juros", "multa"})` baixa o principal da parcela e lança juros na conta de
  juros recebidos (Configurações › Financeiro; sem ela, regra `juros_recebidos`, 3.4.01.001.001) e multa na regra
  `multa_recebida` (3.4.01.001.006). O caixa recebe principal + encargos; a chave do recebimento continua evitando
  pagamento em dobro. O estorno estorna a baixa inteira (principal, juros e multa) e tira o total da conferência.

### Atalho "Receber no caixa" na OS
* Botão na OS aberta (lança o recebimento e recebe) e na OS recebida com parcela em aberto; vale para as OS do pet shop
  (são `svc.ordem`). Abre o turno de **balcão** ou **recebimento** aberto pelo usuário já filtrado nas parcelas da OS.
  Sem caixa aberto, leva ao painel com a orientação para abrir um. Aparece só com o PDV (controle de caixa) instalado.

## Lacunas conhecidas

* O atalho da OS só aparece com o módulo PDV Varejo instalado (o controle de caixa mora nele).
* A tela de baixa do Financeiro continua com a "diferença" livre (não sugere juros e multa); o cálculo
  `encargos_de_atraso` já está pronto para ela usar.
* Taxa de serviço de comanda paga fora do caixa de comandas (sem caixa aberto ou pelo aplicativo) não gera lançamento.
