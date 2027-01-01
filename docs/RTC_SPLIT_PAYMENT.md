# Split payment RTC — recorte de conciliação (27/12/2026)

## Evidência normativa

- [LC 214 compilada](https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp214compilado.htm),
  arts. 31–35, com alterações da LC 227/2026, e
  [Decreto 12.955/2026](https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2026/decreto/d12955.htm)
  (arts. 28–35): a segregação e o recolhimento são atribuições dos participantes dos arranjos
  de pagamento. O originador fornece informações de vínculo e tributos conforme o procedimento.
  A liquidação, e não apenas a aprovação ou emissão do documento, é o evento financeiro relevante.
  Parcelamento pelo fornecedor exige observar a proporcionalidade na liquidação de cada parcela;
  a antecipação de recebíveis não afasta essa obrigação. O procedimento simplificado possui regras
  próprias, portanto não inferir valores retidos diretamente do imposto destacado na nota.
- [Comunicado conjunto de 24/12](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/comunicado-conjunto-receita-federal-do-brasil-2013-rfb-e-comite-gestor-do-ibs-2013-cgibs/):
  início efetivo da incidência/cobrança em 01/03/2027, sujeito ao acompanhamento dos atos e
  implementação gradual; destaque de teste em janeiro/fevereiro não é retenção nem recolhimento.
- [ATC 17 de 17/12](https://www.cgibs.gov.br/upload/arquivos/202612/21073949-ato-tecnico-conjunto-atc-17-assinado-assinado-assinado-assinado.pdf)
  e [CGIBS Split Payment](https://www.cgibs.gov.br/split-payment).
  Downloads conferidos em 27/12:
  [OpenAPI v1.2.0](https://www.cgibs.gov.br/upload/arquivos/202612/21082226-split-payment-openapi-v1-2-0.zip),
  SHA-256 0cd289c54b833a3abd0e6328ce7e6da90fea1822638b125da424cc55363eaad7;
  [manual integração v1.2.0](https://www.cgibs.gov.br/upload/arquivos/202612/21082231-split-payment-manual-de-integracao-v1-2-0.zip),
  SHA-256 fd8fe6619a8b0cdf06399eaa04f5877ba81709f8dd844fcf42f909b3a7cf9301.
  OpenAPI publicado requer mTLS e assinatura JWS conforme manual de segurança;
  arranjos listados incluem boleto, Pix dinâmico/estático/automático, TED e TEF.
  Não há endpoint de cartão nesta versão; não confundir previsão normativa com
  interface técnica publicada. API PSP não é a API de apuração assistida do contribuinte.

## Auditoria de integração existente

Revisão do código em main 4fafe12ba27c207662ac151484021b33b877f2b5:

- PDV: `pos.pagamento` guarda valor aplicado/recebido, troco, NSU/autorização, título e
  parcela. Não representa evidência da segregação/recolhimento.
- Mercado Pago e-commerce: `_preferencia` envia valor total e external_reference;
  `confirmar_um` confirma aprovação/credenciamento e rejeita estorno/divergência;
  `tentar_baixa` usa `online._baixa`, cujo residual precisa coincidir com o valor bruto.
- InfinitePay: `/links` e `/payment_check` confirmam valor, meio, número de parcelas;
  não expõem segregação tributária. Restaurante Pix: status `approved` não é extrato de
  liquidação fiscal.
- A documentação oficial do Mercado Pago para [Split 1:N](https://www.mercadopago.com.br/developers/en/docs/checkout-api-orders/resources/split-payments-1-n)
  e [Split 1:1](https://www.mercadopago.com.br/developers/pt/docs/split-payments/split-1-1/integration-configuration/create-configuration)
  trata de repasse/comissões entre contas de marketplace; não é split tributário RTC.
  [Mercado Pago](https://www.mercadopago.com.br/blog/impostos-vendas-online-o-que-muda)
  e [InfinitePay](https://www.infinitepay.io/blog/ibs-e-cbs) publicam orientação fiscal,
  não contrato de API para o ERP. Não foi encontrada documentação pública específica de
  segregação tributária desses provedores em 27/12. O [checkout InfinitePay](https://www.infinitepay.io/checkout-documentacao)
  não basta para afirmar suporte.

## O que este recorte implementa e o que falta

`mooduo.integrations.split_payment_rtc` contém somente projeções internas imutáveis e
conferência pura de **uma transação de um documento**, com empresa, conta PSP e referências
exatas; valores explícitos inteiros em centavos, sem cálculo fiscal, prova externa identificada
por hash/data, conferência bruto = líquido + tarifa + IBS segregado + CBS segregada;
parcelas parciais, rejeição de excesso, reentrega idêntica e colisão de ID,
estorno separado para revisão. Estado `valores_conferidos` indica consistência aritmética
e de vínculos, não autenticidade do arquivo, pagamento do tributo, crédito apropriado,
compensação ou liquidação contábil. Ausência de evidência nunca autoriza baixa.
Os exemplos de teste são dados fictícios sem proporcionalidade fiscal presumida.
Não há scheduler, persistência real, chamada HTTP, credencial, configuração, interface,
alteração fiscal ou ativação desta funcionalidade.

Próximos passos antes de integrar em produção:

1. Obter contrato fiscal do PSP contratado e comprovar elegibilidade de ambiente/instrumento,
   origem dos identificadores de autorização/vínculo/documento e extrato autenticado.
   Não transmitir diretamente ao hub CGIBS/RFB nem usar token de apuração CBS como credencial PSP.
2. Modelar estados separados de aprovação, liquidação, segregação, recolhimento,
   discrepância/apuração e eventual estorno aprovado. Conciliar conta bancária, recebível,
   tarifa, segregação e recolhimento confirmado, sem dupla baixa de venda ou de imposto.
   Cobrir pagamentos parciais/múltiplos documentos, troco, múltiplos instrumentos,
   antecipação, ajuste, retenção a maior e indisponibilidade.
3. Persistência transacional, idempotência global por empresa, conta e evento do PSP,
   autorização/ACL e isolamento, evidência original protegida com identificação do
   documento e data; não reutilizar hash como prova de autenticidade. Tratar histórico
   append-only, regressão e estorno sem recalcular documento autorizado.
4. Homologar ponta a ponta com PSP, Fiscal, Financeiro, PDV e e-commerce usando empresa
   fictícia, sem cobrança real; publicar somente após validação. Layouts novos precisam
   de prévia no padrão Mooduo.
