# Campanhas de Promoções no Catálogo

Referência: aprovação visual de 22/12/2026. Este documento separa o que é
entregue em cada etapa do que só será habilitado depois dos testes de integração.

## Contrato de preço e segurança

- A vigência usa instantes com fuso horário: início inclusivo, fim exclusivo.
  Rascunho nunca calcula preços; liberar uma campanha futura produz Agendada.
  A situação Ativa/Encerrada deriva do relógio, sem depender de cron.
- Uma campanha tem canais, prioridade, cumulatividade, condições por cliente,
  forma de pagamento, cupom e valor mínimo. Regras por produto/categoria
  calculam percentuais, valor fixo, preço unitário fixo, leve N/pague M ou brinde.
- O cálculo é em Decimal; o desconto não pode produzir uma linha zero;
  preço mínimo e margem mínima são validados. Brinde não é linha de venda
  gratuita: devolve intenção para um fluxo próprio de estoque/fiscal.
- O motor é puro e não grava nada. Aplica apenas regras da empresa do contexto.
  Maior prioridade primeiro; somente campanhas explicitamente acumuláveis
  podem compor descontos. Uma campanha aplica no máximo uma regra por linha.
  A especificidade produto vence categoria dentro da mesma campanha.
- O resultado discrimina campanha/regra, desconto, item e quantidade elegível;
  o preço-base do produto não é substituído.
- Não afirme que quota está reservada só porque simulou. O saldo precisa ser
  fornecido por uma camada transacional, que trava, valida, grava uso e garante
  idempotência por venda. Offline não deve aplicar campanha limitada sem saldo
  de reserva previamente garantido.
- As condições de forma de pagamento devem ser reavaliadas ao fechar o pedido.
  Pagamento misto só qualifica se todas as formas estiverem permitidas.

## Entregas e critérios de aceite

1. Motor puro: regras, conflitos, limites, arredondamento, vigência, isolamento e
   testes. Este estágio não ativa menus ou campanhas na produção.
2. Persistência com ORM e política de multiempresa; formulários nativos, lista
   ordenável, busca, Kanban (mobile padrão) e painel com drill-down. Gestor
   autorizado libera/pausa; alteração de regra ativa deve ser versionada.
3. Integração de preços: PDV online, pedidos de venda, e-commerce incluindo
   vitrine/carrinho/finalização; decidir e testar compatibilidade com o preço
   promocional existente por produto, tabelas de preços e cupom de Entregas.
   Recalcular antes de cobrar, não depois. Salvar snapshot comercial e trilha
   de uso em transação; nenhuma linha negativa ou zero.
4. Offline e marketplaces: snapshot de regras validado, expiração, cotas
   reservadas e sincronização com adaptadores realmente disponíveis; não
   anunciar canal externo como integrado antes do teste de ponta a ponta.
5. Relatórios e painel: receita efetivamente concluída, descontos líquidos,
   quantidades, margem com custo histórico disponível, comparação com período
   anterior. Cancelamentos/estornos devem reduzir os totais corretos.

Nenhum deploy parcial. Todos os fluxos de pagamento e fiscal usam exclusivamente
dados sintéticos durante os testes; não transmitir NF-e ou cobrar de verdade.

### Reserva transacional (etapa 3, infraestrutura)

`promocoes_uso.reservar` é chamada pelo adaptador autorizado dentro da mesma
transação do documento, com itens, custos e contexto obtidos pelo servidor.
O preço esperado deve coincidir com a nova simulação. O identificador de
tentativa do documento deve ser estável; uma repetição idêntica devolve o
snapshot, mas um carrinho diferente exige outra tentativa. Reservas e usos
confirmados consomem cota; apenas liberação sem cobrança ou estorno integral
comprovado devolvem cota. A reserva não vence automaticamente enquanto o resultado
de uma cobrança puder estar pendente. O adaptador precisa reconciliar essas
tentativas. Brinde e estorno parcial ainda exigem seus respectivos contratos.
O serviço não confirma pagamento, não transmite documentos fiscais e não é uma
rota HTTP. Nenhum canal está disponível só pela existência deste serviço.

### Adaptador de e-commerce (em validação)

A vitrine calcula ofertas de uma unidade sem reservar cota. O carrinho calcula
quantidade, valor mínimo e cupom no servidor, sobre o preço da tabela do site;
o preço cadastrado não muda. O checkout verifica novamente o total exibido,
a precisão comercial das linhas e o resultado sob trava antes da reserva
do pagamento. A reserva e o pedido são atômicos; o gateway só confirma após
a validação de valor e identidade que já existia, sem recálculo após cobrança.
Cancelamento manual sem pagamento libera a cota apenas quando não há pedido de
venda vinculado ainda válido. Pedido web encaminhado leva o preço comercial
congelado. A futura integração das vendas deve evitar recalcular campanhas
em pedidos originados da loja.

Ainda não se consideram condições de grupo de cliente ERP ou forma de
pagamento ERP no e-commerce: os identificadores públicos não equivalem a
`core.parceiro` e `pgto.forma`, e não é permitido presumir vínculo por e-mail.
Brindes e estorno financeiro parcial/gateway aguardam fluxo próprio. Nenhuma
campanha deve ser liberada em produção enquanto as integrações estiverem
incompletas.

### Caixa conectado e convivência com a ficha de produto (em validação)

O preço de canal positivo é a base. Se a promoção antiga da ficha está vigente
e reduz esse preço, ela prevalece (datas antigas inclusivas); nenhuma campanha
nova acumula sobre ela. Uma lista de preços mais barata nunca é aumentada. A
campanha nova tem início inclusivo/fim exclusivo por instante. A mesma regra
é aplicada à vitrine e ao PDV conectado. O PDV não acumula automaticamente
campanha com descontos manuais existentes. O painel do caixa cota antes da
cobrança; ao escolher/remover formas ou cupom, recalcula no servidor. A
finalização compara a soma das formas efetivas ao preço recalculado, reserva
e aplica descontos exatos por linha, confirma o uso somente após gravar a
venda e fatura. Se uma forma da composição não é elegível, o benefício de
pagamento não se aplica. A devolução integral local permite estornar uso.
O PDV offline não aplica nova campanha, nem reprecifica venda já paga
durante a sincronização; reservas offline e brindes ainda não habilitados.
A integração de Vendas deve identificar pedidos gerados por PDV/ecommerce
e preservar seus preços, sem novo desconto.

### Pedido de venda interno (em validação)

O formulário usa seu diálogo nativo de confirmação, com valores anterior,
desconto e final incluindo frete. Um identificador da composição cotada inclui
cliente, forma, condição, itens, valores e benefícios. Se qualquer condição
mudar, o pedido continua rascunho até nova confirmação; API sem aceitação
explícita não aplica campanhas silenciosamente. A reserva acontece na
confirmação, na transação do pedido; os valores unitários efetivos têm seis
casas e são conferidos pela soma por linha e total. Desconto manual e cupom
monetário de Entregas continuam sem acumulação automática. Pedido encaminhado
da loja, PDV e demais fluxos que já negociaram preços não recebem novamente
campanhas; para utilização registrada da loja conferimos itens e total contra
o snapshot. Na venda interna a reserva só passa a confirmada quando a fatura
de venda é lançada, evidenciando faturamento, não recebimento de dinheiro.
A fatura em rascunho não é receita e editar valores promocionais faz o
lançamento ser recusado. O cancelamento isolado da fatura rascunho não libera
cota enquanto o pedido segue válido; cancelamento integral do pedido e
estornos, inclusive parciais, ainda exigem reconciliação própria.

A reserva do pedido interno agora inclui o frete, cliente, forma, condição e
cupom contratados, vinculados ao identificador imutável do ledger. Refaturar
após cancelar uma fatura em rascunho não autoriza trocar esses valores:
o lançamento recusa mudança nos dados comerciais aceitos e mantém a
reserva. A prévia de vitrine também é testada contra o histórico integral
antes e depois (inclusive quando há reservas legítimas de outras compras).

### Cancelamento de pedido interno sem faturamento (em validação)

O pedido promocional confirmado recebe a ação nativa Cancelar pedido após
cancelar a fatura em rascunho. Não libera a cota se ainda houver fatura válida,
documento fiscal, cobrança/baixa histórica ou entrega registrada. A reserva,
os carrinhos não entregues, as parcelas remanescentes e o estado do pedido são
encerrados juntos, com isolamento da empresa e transação. Não permite reabrir
o pedido ou a entrega cancelados e não faz nenhuma chamada a SEFAZ/gateway.
A operação repetida não devolve cota novamente. Esta ação não se aplica a
venda faturada, pedido originário da loja nem devolução parcial.

### Devoluções contábeis em Vendas (em validação)

O painel considera a coorte de utilizações confirmadas no período selecionado
e desconta as devoluções atualmente lançadas vinculadas às linhas da fatura
interna. Uma devolução estornada deixa de deduzir o resultado. Receita de
mercadoria volta pelo valor efetivamente lançado, desconto pelo bruto
proporcional menos o líquido devolvido e margem pelo custo unitário histórico.
O histórico de utilizações e a quantidade originalmente beneficiada seguem
imutáveis; a coorte não é um balancete com posição retroativa de devoluções.
Nem devolução contábil parcial/integral nem o seu estorno provam reembolso no
gateway ou liberam cota. Uma fatura integralmente estornada com documento de estorno lançado também
deixa de compor receita, sem duplicar a dedução das devoluções. Reconciliação
de cancelamento de venda faturada para liberar cota e dos canais externos
ainda aguardam integração dedicada.

### Formas permitidas e cupom da venda interna (em validação)

A condição de pagamento aceita uma coleção explícita de formas ativas da
empresa. O servidor exige que todas as formas do pagamento misto pertençam a
essa coleção. O antigo campo singular é migrado e aceito somente como entrada
de compatibilidade, convertida para a coleção; não há acumulação implícita.
Formas de outra empresa ou inativas não podem ser configuradas.
O cupom do Catálogo é separado em `venda.pedido.cupom_promocao`, no formulário
nativo, sem reaproveitar o código ou desconto monetário do cupom de Entregas.
A confirmação inclui o cupom no token e snapshot e recusa cotação obsoleta.

### Grupo de cliente na loja (em validação)

Em Site → Configuração → Vínculos comerciais, o administrador escolhe uma
conta existente da loja e vincula explicitamente um cliente ativo do ERP da
mesma empresa. O e-mail nunca é utilizado como prova de vínculo. Desvincular,
arquivar o cadastro/grupo ou revogar a sessão impede novos benefícios. Não
concede acesso a documentos ou dados do cliente ERP. O grupo elegível deriva
do vínculo e da sessão autenticada, incluindo vitrine, carrinho, frete e
checkout; visitantes não têm grupo. O fechamento bloqueia a conta e as
relações comerciais enquanto reserva o preço, guarda apenas os IDs no
snapshot interno e recusa um total desatualizado. A mudança posterior não
altera pedidos já aceitos. A relação de contas não é usada para alterar o
fluxo de cadastro/faturamento ERP de pedidos existentes. Formas de pagamento
no e-commerce ainda requerem mapeamento explícito próprio.
