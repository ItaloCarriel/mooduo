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
