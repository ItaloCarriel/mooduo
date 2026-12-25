# Promoções do Catálogo — matriz de aceite

Data: 25/12/2026. Rascunho PR #422. Referência: requisitos originais de 22/12
(configuração, distribuição de canais, conflitos, avaliação, ciclo e limites).
A revisão visual e os testes são distintos de publicação. O último CI integral
comprovado antes desta correção é [51726136996](https://github.com/ItaloCarriel/mooduo/actions/runs/51726136996),
head `095870a`, lint, planejamento, quatro grupos e agregador verdes.
O novo head deve repetir os testes.

| Requisito | Implementação e evidência no PR | Aceite pendente |
|---|---|---|
| Cadastro de campanhas | List, Form, Search, Kanban nativos; vigência, cupom, prioridade, canais, grupo, formas, quantidade, valor mínimo, preço/margem e limite; testes `test_promocoes_cadastro` | Conferência visual real desktop/mobile do pacote completo. |
| Benefícios | Percentual, desconto em reais, preço fixo e Leve N/Pague M; motor puro e cotas transacionais (`test_promocoes_motor`, `test_promocoes_uso`). | Não equivale a faixas percentuais arbitrárias ou hierarquia de campanhas aninhadas. |
| Controle de conflitos | Prioridade, exclusão e acumulação explícita, especificidade produto/categoria, piso e margem. Correção desta rodada preserva os pisos de campanhas já concedidas quando outra acumula; aviso nativo de possível sobreposição ao liberar. | CI do novo head; conferência visual da mensagem. |
| Cliente e condições | Grupo ERP, conta de loja vinculada explicitamente, formas ERP e pagamento misto, cupons específicos; `test_pdv_promocoes`, `test_ecommerce_promocoes` e casos de vínculo/mapeamento. | Fidelidade por frequência/inatividade e segmentação automática demandam regra de negócio própria; não assumir que grupo manual implica CRM comportamental. |
| Vendas internas | Cotação explícita, dados e frete congelados, reserva/lançamento, cancelamento sem faturamento, devolução contábil e estorno no painel. `test_venda_promocoes`. | Reembolso integral da venda faturada depende de conciliação real fiscal, estoque e financeira. |
| PDV conectado | Cotação antes do pagamento, composição de formas, snapshot, revalidação da reserva, devolução em dinheiro comprovada; demais meios não devolvem cota sem prova. `test_pdv_promocoes`. | Verificar tela nativa e negociação de formas, sem cobrar de verdade. |
| Loja | Vitrine, carrinho, checkout, reserva, entrega ao ERP sem repetir desconto, cancelamento manual e conciliação de reembolso Mercado Pago comprovado sob restrições; `test_ecommerce_promocoes` e testes de gateway sintéticos. | InfinitePay sem evidência de refund não libera cota; comprovação integral para pedidos faturados. |
| Brinde | Intenção e estoque/fiscal estudados, snapshots e provas laboratoriais, guardas e CI PostgreSQL reais. | **Bloqueado para operação**: separação dono/migrador, runtime, writer fiscal e autenticação independente; compatibilidade de Estúdio/instalação/usuários. Não vender brinde nem lançar linha de preço zero. |
| PDV offline | Reserva de cesta exata, assinatura após commit, registro local/reconciliação experimental; testes de concorrência e validação criptográfica. | **Bloqueado para cobrança**: identidade e relógio confiáveis independentes do navegador, consumo durável e conciliação segura; IndexedDB não é atestado. |
| Marketplaces | Canal externo rejeitado antes de reserva; auditoria do módulo 99Food confirmou apenas consulta/status e quarentena de webhook, sem adaptador de preços. | **Bloqueado**: escolher marketplace, contrato oficial de preços/campanhas, credenciais e homologação. Não declarar integração. |
| Painel e histórico | Dados de usos confirmados, receita/desconto/quantidades/margem histórica, comparação de períodos, canal, status, drill-down e exclusão de estornos. `test_promocoes_relatorios` verifica rota e mobile sem List. | Visual real 1440/390 com valores sintéticos e conferência de filtros/drill-down. |

## Decisões operacionais necessárias

1. Brindes: a migração do modelo de propriedade do banco é transversal ao ERP,
   não simples opção de promoção. O laboratório comprova separação real de
   logins, proteção de metadados e recibo de revisão inerte; não autoriza DDL
   produtivo. Planejar uma release independente da infraestrutura, com
   compatibilidade integral de Estúdio, instalação, permissões e rollback.
2. Offline: especificar terminal confiável e serviço local com proteção
   independente (ou outra arquitetura de confiança verificável). Sem essa
   capacidade, nenhum preço promocional assinado autoriza cobrança offline.
3. Marketplace: identificar o canal efetivamente contratado e seu contrato de
   publicação de ofertas. 99Food existente não implica API de promoções.
4. Faixas progressivas e CRM comportamental: definir se a campanha usa níveis
   por quantidade/valor com regra para todas as unidades ou apenas excedentes,
   e os critérios de segmentação. Leve N/Pague M e grupos já são distintos.

O pacote não é integralmente aceito nem pode ser publicado parcialmente.
Nenhuma operação externa, cobrança, documento fiscal real, configuração
de papéis produtivos, deploy ou alteração de dados reais foi feita.

### Revisão da rodada seguinte: isolamento e prévia real

No CI 51733912049, todos os novos testes de promoções passaram; o único erro
foi o saldo da OS em Oficina. O teste de emissão de voucher offline
`test_emissao_so_apos_commit_e_retry_duravel` comitava um depósito Loja
marcado padrão por `_loja`, no mesmo shard. O seletor de depósito ativo
padrão da OS ordena por nome: Loja precede Oficina. A fixture do voucher
agora mantém o ponto explícito do caixa, sem marcá-lo como padrão; a
fixture da OS isola o padrão Oficina dentro do rollback e confirma o
seletor real antes de faturar. Sem mudança na lógica de estoque ou nos
asserts de baixa/estorno.

A suíte visual `tests/test_promocoes_visual.py` roda em laboratório
dedicado com PostgreSQL, login nativo sintético e Chromium. O workflow
`Prévia Promoções` é restrito à branch deste PR e publica apenas capturas
PNG fictícias por sete dias, sem credenciais ou dados produtivos. Verifica
Lista, Kanban, Form, abas, aviso de sobreposição acionado pela ficha,
painel, drill-down e Kanban automático em 390px, sem tráfego externo.
O resultado visual precisa ser conferido efetivamente; não é dado como
aprovado pela simples existência do teste. Não liberar até a confirmação.

### Evidência visual em 25/12

O head `4ee8cc9` passou o CI integral 51749368416 e o laboratório Chromium
51749368437: dez capturas sintéticas com login e HTTP reais, PostgreSQL de
teste, aviso de sobreposição com exatamente um POST e situação persistida,
drill-down e Kanban automático em 390 px sem rolagem horizontal. A inspeção
das capturas detectou uma ambiguidade: o valor Decimal 2.000 era exibido
literalmente como '2.000' em português, parecendo duas mil unidades. A
correção localiza apenas esse indicador, preservando frações e sem alterar
o leiaute, os cálculos ou o banco. O próximo CI deve comprovar a correção,
incluindo asserções no painel desktop e móvel. Não equivale à aprovação
visual do usuário nem resolução dos bloqueios operacionais acima.

### Aceite visual e laboratórios isolados em 25/12

O head 8e1d3f2 passou o CI integral 51756897372 e a prévia 51756897301.
As dez capturas reais foram apresentadas e o visual aprovado pelo proprietário,
com autorização específica de validação em laboratório isolado, não publicação.

- [Infraestrutura fiscal de brindes](Promocoes_Infra_Release_Lab.md):
  PR #428, head 0205905, CI 51790879166 integral verde (6.905 testes,
  5 ignorados, 13 subtestes). PostgreSQL descartável demonstrou quatro
  papéis independentes, instalação, proteção de grants por coluna e
  associação indireta, histórico e reversão física do Studio. A adoção
  segue bloqueada até release transversal e verificação de identidade.
- [Terminal offline](Promocoes_Terminal_Lab.md): head 7764241, cinco
  testes reais em SQLite descartável e lint aprovados, incluindo
  concorrência entre conexões, persistência/reinício, replay e assinaturas
  adulteradas. Serviço, relógio físico, proteção contra clonagem,
  armazenamento de chaves, transporte local, PostgreSQL e pagamento ainda
  não foram validados. Recibo permanece sem autorização de cobrança.
- Marketplace contratado e regras de faixas/CRM continuam pendentes;
  não presumir integração nem modificar a produção.

As duas linhas de laboratório são reunidas no draft para repetir CI integral.
Não há ativação fiscal, emissão, pagamento, merge à main ou deploy.

### Desconto percentual por faixas de quantidade (laboratório)

Tipo novo, separado de Leve N/Pague M. Faixas configuradas em linhas da
campanha, de 1 a 50, quantidades e percentuais estritamente crescentes.
A quantidade é a da linha elegível, não o total de produtos distintos do
carrinho; o mínimo do pedido continua sendo condição independente. Não se
presume faixas por valor. A quantidade mínima da regra continua aplicável.

Exemplo: a partir de 5 unidades, 10%; a partir de 10, 20%; preço unitário
R$20, 12 unidades. **Todas**: 20% sobre 12 (R$48; total R$192).
**Excedentes**: as primeiras 5 sem desconto; de >5 a 10, 5 unidades a 10%;
acima de 10, 2 a 20% (R$18; total R$222). Em 5 exatas, excedente = zero.
Quantidade fracionária segue os mesmos limites. Arredonda uma única vez,
em centavos, a soma da linha; sem empilhar as faixas sobre a mesma unidade.

Cota mede unidades beneficiadas (12 ou 7 no exemplo); cota insuficiente
nega o benefício deste item por inteiro, sem truncar a faixa, mantendo
outros descontos elegíveis. O motor mantém os pisos e margens históricos da
linha, precedência e idempotência de reserva. Campanhas liberadas não
admitem edição de modo, níveis ou exclusão. Rejeição ou falta de faixa
não altera preço-base. Sem operação real ou publicação.


### Condição de cliente identificado

Na aba Condições, a campanha pode exigir um **cliente cadastrado e ativo
na empresa**. No PDV, documento avulso e consumidor final genérico (inclusive
CPF zero) não qualificam; em vendas internas, o cadastro real do pedido
qualifica; no e-commerce, exige conta autenticada com vínculo administrativo
explícito a esse cadastro. E-mail igual, cadastro inativo/fornecedor exclusivo,
cliente de outra empresa e conta visitante nunca habilitam a condição. Não
é necessário coletar CPF/CNPJ adicional nem inferir a identidade pelo e-mail.
O contexto e a impressão da cotação vinculam apenas o ID interno e a reserva
reconfere o cadastro ativo sob trava; a decisão fica no snapshot, sem emitir
novo documento ou alterar preços-base. Campanhas sem a opção preservam as
condições existentes. Offline permanece sem identidade atestada, portanto
não aplica a condição. Não representa ainda CRM comportamental/fidelidade
por compras, categorias preferidas ou inatividade.
