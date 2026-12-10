# InfinitePay — módulo instalável

Implementação inicial em `mooduo_infinitepay`, dependente de `mooduo_fatura`.
Instalar em Apps, abrir Financeiro > InfinitePay e cadastrar a conta por empresa. Piloto restrito
a administradores.

## Chave da API por empresa

A API Key é cadastrada na tela da conta, no campo "Chave da API" (senha). Ao salvar, o servidor
cifra a chave e guarda só o texto cifrado, por empresa, em `infinitepay_credencial`. Depois de
salva, a tela mostra "Chave cadastrada em <data>" e os botões Alterar e Remover. Nenhuma tela, resposta,
log ou erro mostra a chave ou parte dela. Cada cadastrar, alterar ou remover entra em
`infinitepay_credencial_historico` com quem fez e quando, sem valor.

A cifra é Fernet (AES com HMAC, autenticada). Basta inserir a chave da API na tela:
o Mooduo cria automaticamente a chave de proteção da instalação no primeiro cadastro,
sem alteração no `.env` ou reinício. No Docker, a chave fica em `/app/data/infinitepay_master_key`
no volume persistente `mooduo_data`, separada do banco. Preserve o volume ao recriar o
container. Backups que precisem restaurar a integração devem proteger também esse arquivo,
separadamente do dump. Réplicas do mesmo ambiente devem usar o mesmo armazenamento persistente para a chave.

Credenciais já salvas com `MOODUO_CHAVE_CIFRA_INFINITEPAY` continuam usando o segredo
antigo. Mantenha-o nesses ambientes. O sistema não substitui chaves ilegíveis automaticamente.
Com uma credencial cadastrada, falhas de leitura não usam a variável de fallback do piloto.

## Variável de ambiente do piloto (legado)

Contas criadas antes desta versão usam a variável `MOODUO_INFINITEPAY_<IDENTIFICADOR>` do processo app,
guardada no campo de conta `segredo_ref`. Esse fallback continua valendo apenas para empresas que não têm
chave cadastrada. Para essas contas, o `.env` só fornece a variável por interpolação, então ela precisa ser
mapeada no `environment` de um override de implantação, por exemplo
`MOODUO_INFINITEPAY_EMPRESA: ${MOODUO_INFINITEPAY_EMPRESA}`. Reiniciar o processo para carregar alterações.
Cadastrar a chave pela tela é o caminho recomendado; ao cadastrar, o fallback deixa de ser usado.

O diário deve representar o recebível/conta InfinitePay da mesma empresa. O valor
bruto baixa o título; o repasse líquido e a tarifa são conciliados posteriormente
pelo fluxo de extrato. O checkout não registra automaticamente taxas estimadas.

## Gerar link na fatura

Selecione no rascunho da fatura de cliente o mesmo diário bancário ou de caixa
configurado na conta InfinitePay ativa desta empresa, e então lance a fatura.
O botão **Link de pagamento InfinitePay** aparece na fatura lançada enquanto
houver uma parcela a receber elegível. O pedido de venda não oferece criação de
link. O painel **Financeiro → InfinitePay** continua disponível para consultar
cobranças, inclusive as emitidas antes da regra de diário.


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
- Chave da API (cifra, banco, modelo, migração e reverso, acesso e telas): `python -m pytest tests/test_infinitepay_chave.py`.
- Fluxo com banco: `MOODUO_TEST_DB_NAME=mooduo_test_codex`, executar
  `python -m pytest tests/test_infinitepay_fluxo.py` com credenciais do papel de testes.
- Homologar Pix, cartão e estorno com conta de piloto e HTTPS; a InfinitePay não tem sandbox.
- Não ativar em produção antes dos testes de banco, revisão e homologação real.

Contrato oficial consultado em 09/12/2026:
https://www.infinitepay.io/checkout-documentacao
