# InfinitePay — módulo instalável

Implementação inicial em `mooduo_infinitepay`, dependente de `mooduo_fatura`.
Instalar em Apps, abrir Financeiro > InfinitePay e cadastrar a conta por empresa. Piloto restrito
a administradores. Configurar a API Key no ambiente do **processo app** com nome
`MOODUO_INFINITEPAY_<IDENTIFICADOR>`; cadastrar apenas o nome da variável na tela.
Reiniciar o processo para carregar alterações do ambiente. Não preencher a chave no banco.

No Docker Compose, o `.env` apenas fornece valores para interpolação: variáveis novas
não chegam automaticamente ao app. Mapear cada nome no `environment` de um override
de implantação, por exemplo `MOODUO_INFINITEPAY_EMPRESA: ${MOODUO_INFINITEPAY_EMPRESA}`.
O valor continua exclusivamente no `.env` fora do Git; não copiar a chave para o YAML.

O diário deve representar o recebível/conta InfinitePay da mesma empresa. O valor
bruto baixa o título; o repasse líquido e a tarifa são conciliados posteriormente
pelo fluxo de extrato. O checkout não registra automaticamente taxas estimadas.

O servidor precisa ter HTTPS público e agendador habilitado. A reserva do envio é
confirmada antes da chamada externa. O worker envia até dez links e confere até vinte
avisos por empresa por ciclo. A API Key habilita pagamento único e expiração em 24h.
O aviso e o retorno do comprador persistem somente os identificadores necessários;
o worker confirma pelo `payment_check`. A baixa e o vínculo da transação são atômicos.
Não registrar payloads de cliente, cabeçalhos nem credenciais em logs.

Estados: fila, enviando, aberta, incerta, divergência e baixada. Envio interrompido
permanece em enviando/incerta para conferência, sem retransmissão automática. Saldo
alterado, pagamento adicional ou valor não confirmado ficam em divergência. A consulta
com falha de rede é repetida com espera progressiva até oito tentativas. O histórico
mantém a confirmação recebida e o vínculo da baixa. No piloto, a resolução de cobrança
incerta/expirada e a reemissão exigem procedimento operacional; não há liberação
automática de outro link. Não há reversão financeira automática por evento de estorno.

## Contas a pagar e DDA

Banco ainda não definido pelo responsável. Os contratos `BoletoDDA`,
`ResultadoPagamento` e `PagamentosApi` estão em `mooduo_fatura/pagamentos_api.py`.
Nenhum adaptador de saída está homologado ou habilitado. Esta entrega não consulta
DDA nem paga boletos. A API pública InfinitePay não oferece essas operações.

A implementação do banco escolhido deverá incluir: vínculo do boleto DDA com título
da empresa sem criar duplicata automaticamente; conferência de beneficiário, valor
e vencimento; aprovação explícita do pagamento; idempotência persistida antes do
envio; consulta após timeout; baixa somente após confirmação do banco; comprovante
e tratamento de recusas, cancelamentos e pagamentos manuais concorrentes. DDA
sozinho nunca autoriza um débito.

## Validação e ativação

- Contrato sem rede: `python -m unittest tests.test_infinitepay_cliente`.
- Fluxo com banco: `MOODUO_TEST_DB_NAME=mooduo_test_codex`, executar
  `python -m pytest tests/test_infinitepay_fluxo.py` com credenciais do papel de testes.
- Homologar Pix, cartão e estorno com conta de piloto e HTTPS; a InfinitePay não tem sandbox.
- Não ativar em produção antes dos testes de banco, revisão e homologação real.

Contrato oficial consultado em 09/12/2026:
https://www.infinitepay.io/checkout-documentacao
