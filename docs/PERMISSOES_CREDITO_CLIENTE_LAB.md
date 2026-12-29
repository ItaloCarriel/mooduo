# Crédito cadastral do cliente (recorte de laboratório)

Direito `clientes.credito`, ainda não ofertado como liberação funcional completa.
Protege alterações de `credito_autorizado`, `limite_credito`, `solicitar_autorizacao_venda`
e `carencia_dias`, inclusive criação em lote e campos adicionados por ganchos.
Usa ACL, regra de registro e RLS nativos, direito real do usuário e empresa ativa.
Uma conta técnica ou `acesso.sistema()` não equivale à permissão humana. Não libera
escrita em outro CNPJ, em parceiro compartilhado, nem transfere um cliente com crédito
configurado. Campos de crédito idênticos ao estado persistido não exigem o direito
em um formulário completo; os valores são comparados sob lock, sem arredondar
antes da autorização. Cadastro rápido à vista e geração automática de parceiro
por empresa/usuário não atribuem crédito e não precisam dessa liberação.

A guarda cobre create, write, validação final dos valores preparados e `_do_write`
ante/depois de ganchos. Transações reversíveis impedem gravação parcial de lotes e
revertem efeitos de ganchos rejeitados. O recorte não altera venda, cobrança,
limites de desconto, credenciais, saldos derivados, arquivamento comum nem leitura.
Não é cobertura de SQL/replicação, importações remotas, condições comerciais
completas, reclassificação de parceiro ou concorrência de revogação. Uma política
integral ainda precisa testar formulários, importador, SafeModel, MCP, sites e
fluxos de venda/PDV offline; não habilitar em instalações existentes. Os novos
casos puros e integração PostgreSQL exercitam negação, direito, empresa, lote e hook.

## Regressão de canais

Os cenários PostgreSQL agora exercitam importação nativa (linha alterada,
valor igual e outra empresa), SafeModel (criação/edição comum e protegida),
saneamento do formulário, contrato MCP de contatos e criação/reutilização
do visitante no serviço do site. O contrato MCP não oferece os quatro
campos de crédito, mesmo que estejam marcados em configuração adulterada
ou o usuário possua direito de crédito. São testes de serviços, não um
teste HTTP autenticado nem prova de equivalência no PDV offline. Nenhuma
API externa é chamada; fixtures descartáveis, sem alterar o runtime.

A próxima regressão cobre as entradas HTTP de cliente completo e rápido
à vista (CSRF, gravação com direito, revogação na mesma sessão, valor
igual e edição cadastral comum). O teste do serviço do caixa resolve um
consumidor sintético, sem atribuir crédito, e reaproveita cadastro já
existente. Não inclui finalizar a venda, pagamento ou sincronizar offline,
nem libera outros direitos de condições comerciais ou saldos.
