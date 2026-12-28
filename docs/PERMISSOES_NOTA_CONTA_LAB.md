# Nota interna de conta contábil (laboratório)

Direito proposto `financeiro.editar_observacao_conta`: exclusivamente
`observacao` de uma conta existente e própria da empresa ativa. Exige
ACL de leitura e escrita, regra nativa de registro, RLS e grupo ativo.
Não concede acesso a estrutura, grupo, tipo, conciliação, código, nome,
saldos, arquivamento ou contas compartilhadas. Não é uma extensão de
`financeiro.configurar_contas`; não é ofertado no formulário nem atribuído
automaticamente.

A proteção abrange write, _do_write e valores finais após ganchos. O
write normal trava e relê a linha. O gancho nativo deriva classificação,
grupo e conciliação mesmo para alteração da nota; só se admitem os
derivados quando comprovadamente iguais aos valores já persistidos.
Se o cadastro precisa de reclassificação, a nota falha fechada, em vez
de corrigir estrutura sem permissão. Escopo privado associado a env,
registro e nota não autoriza outras escritas nem uso de acesso.sistema.
A tentativa de campos mistos e o acesso direto sem o escopo são recusados.

Recorte de campo, não administração integral do plano: as criações
(seed, fatura, serviço, PDV, Studio), reclassificação automática, CLI
e demais mutações que não alteram notas mantêm a ACL nativa. Os testes
integrados usam reclassificação real e criação fallback da fatura,
sem criar exceções para código estrutural. Não se declara que as demais
alterações estejam auditadas nem que formulário com payload completo
seja apto a oferecer esta liberação. Criar conta com observação continua
sujeito à ACL de criação nativa; é distinta de alterar nota existente.
Revogação concorrente, SQL e automações entre modelos seguem em revisão.
