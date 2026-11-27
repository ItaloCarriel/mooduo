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

## Lacunas conhecidas

* A taxa de serviço do restaurante paga no caixa não entra na fatura da comanda: o valor fica na gaveta sem lançamento
  de receita (não há regra contábil para a taxa de serviço).
* Juros e multa no recebimento de título continuam no Financeiro (o caixa recebe até o saldo da parcela).
* Ordens de serviço e pacotes do pet shop entram no caixa como títulos (fatura); não há atalho “receber esta OS”
  na tela da OS.
