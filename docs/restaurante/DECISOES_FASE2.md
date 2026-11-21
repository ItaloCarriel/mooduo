# Módulo de restaurante — Fase 2: decisões

Base: [PESQUISA_FASE1.md](PESQUISA_FASE1.md). A stack foi confirmada pelo usuário: **seguir o Mooduo** (Python/FastAPI).
As demais perguntas da Fase 1 ficaram com a opção recomendada; qualquer uma pode ser trocada antes do incremento que depende dela.

| # | Decisão | Escolha | Por quê | Onde pesa depois |
|---|---|---|---|---|
| 1 | Stack | Mooduo: Python/FastAPI, PostgreSQL com RLS, telas Jinja + JS enxuto (**confirmada**) | Mesmo login, banco, sincronização e fiscal dos outros módulos | Contraria "Node/React" do pedido original, por escolha do usuário |
| 2 | PDV | Próprio, dentro do Mooduo | NFC-e, financeiro e estoque já existem; POS dos EUA não cobre fiscal brasileiro | `mooduo_pos_base` vira a venda/sessão de caixa |
| 3 | Porte | Uma loja por empresa (rede = várias empresas do Mooduo) | O RLS por empresa já isola; sem Redis no nó | Cardápio por empresa; "cardápio da rede" fica para depois |
| 4 | Delivery | iFood direto, depois agregador. **Feito só com polling a cada 30 s** (o iFood aceita polling na homologação); webhook não implementado | Idempotência pelo código do evento, que só é confirmado ao iFood depois de tratado | Webhook fica para quando houver volume que peça tempo real |
| 5 | Pix | Interface de gateway; **Mercado Pago** na primeira versão (cobrança com uma chamada só), com mock nos testes; o aviso do gateway só dispara a conferência | Troca de gateway sem mexer na comanda | Incremento de pagamento |
| 6 | Primeiro incremento | Cardápio com modificadores + comanda + mesas | Sem isso nada mais existe; o KDS vem logo em seguida | Este incremento |
| 7 | Tempo real | WebSocket do FastAPI + PostgreSQL `LISTEN/NOTIFY` | Regra "KDS não faz polling"; sem dependência nova | Incremento do KDS |
| 8 | Preço | Snapshot na linha da comanda (descrição, preço e modificadores gravados no momento do pedido) | Mudar o cardápio não altera comanda aberta nem fechada | Já neste incremento |
| 9 | Idempotência | `client_request_id` único por empresa na comanda | Terminal que reenvia por queda de rede não duplica | Já neste incremento |
| 10 | Cancelamento | Item só cancela antes de entrar em preparo; depois, só gerente com motivo | Evita perda de insumo sem registro | Estado do item (`novo → enviado → preparando → pronto → entregue`) |

## Ordem dos incrementos

1. **Cardápio, modificadores, mesas e comanda** (este): cadastros, regras de pedido, snapshot de preço, idempotência, envio à cozinha (muda o estado do item).
2. **KDS**: estações, tela da cozinha por WebSocket, timer, "pronto" (bump), reenvio e cancelamento no KDS.
3. **Conta e pagamento** (feito): taxa de serviço, divisão igual, dinheiro/cartão/Pix, fechamento só com a conta quitada.
4. **Fatura e NFC-e do salão** (feito): comanda fechada vira pedido e fatura do consumidor final (CPF/CNPJ opcional); a NFC-e sai da fatura pelo emissor existente; a taxa de serviço fica fora da nota; as parcelas continuam sendo baixadas no Financeiro.
5. **Mesas no mapa e QR**, cardápio público.
6. **Delivery iFood** (feito, só polling) e agregador.
7. **Terminal offline** (feito): tela do garçom que guarda mesas e cardápio no aparelho, enfileira as operações com chave única e envia em lote ao voltar a conexão; o servidor não repete a chave já vista.
