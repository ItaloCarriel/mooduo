# Avaliação de três dias na homologação existente (26/12/2026)

Revisão de arquitetura: o cliente em avaliação usa **homologacao.mooduo.com.br**,
sem criar instância, container, banco, volume ou DNS por solicitação. Clientes
pagantes continuam com infraestrutura própria. O site comercial mantém
formulário e identidade já aprovados.

## Recorte implementado (laboratório)
* Identidade trial marcada na conta e grant por usuário, empresa e solicitação;
  expiração de 72 horas, módulo escolhido, empresa única, não admin/developer.
* Consulta em sessão autenticada e na transação do ORM. Forma antiga de
  autorização global por arquivo/slug não é suficiente nem usada neste recorte.
* Só o hostname homologação via HTTPS e caminhos explícitos da política trial;
  sessão inválida expira sem bloquear outro usuário. Sem cache de respostas
  trial, sem websocket trial, não libera fiscal, pagamento, sync ou MCP.
* Feature inerte por padrão; `MOODUO_CLOUD_SHARED_TRIAL_LAB=1` exige
  banco `mooduo_test*` e cookies Secure obrigatórios. Não habilitar na homologação real.
* Grant com RLS FORCE e leitura do ator autenticado; escrita direta pelo
  papel runtime negada, inclusive TRUNCATE; alteração do marcador requer
  autoridade de banco privilegiada. Não existe ainda canal de criação.

* Políticas RLS RESTRICTIVE de catálogo (`core_produto` e `core_parceiro`):
  para ator trial, só empresa própria e grant persistido válido; proíbem
  dados globais e compartilhamento seletivo alheio para leitura e escrita.
  O prazo é conferido a cada comando SQL. Usuário normal mantém a política
  existente; contexto sem ator permanece reservado aos trabalhos internos.

## Bloqueios de publicação
O catálogo é apenas o primeiro recorte. Outras tabelas globais, relações
sem company_id, compartilhamentos, operações sem ator e rotas públicas
precisam de inventário e prova. A identidade GUC vem do servidor, não é
proteção contra código SQL arbitrário ou chamada interna que a descarte.
Não habilitar nenhum trial real até mapear esses caminhos.
A autoridade servidor-servidor precisa
ser criada com papel próprio/menor privilégio; superusuário só foi usado
como fixture. O dono das tabelas pode alterar DDL: este recorte não é
fronteira contra SQL arbitrário privilegiado.
Não criar contas reais, não habilitar recursos públicos e não usar o worker
que constrói novos ambientes de trial.

Próximo: inventariar tabelas sensíveis e referências públicas, expandir
RLS restritiva onde necessário, reforçar integridade de grants
e marcadores no provisionador e auditar caminhos sem sessão/efeitos automáticos.
Testar com 2 avaliações + usuário pré-existente, dados globais sintéticos,
ACL/RLS por empresa, expiração e revogação ainda com cookie. Depois integrar
Cloud: solicitação/confirmar e-mail → criar empresa/grant de maneira atômica
e idempotente → convite de senha único → ativação → revogar só o grant/conta.
O estado central não concede licença sem comprovação independente na homologação.
Nenhuma exclusão de dados, rota ou container é parte da expiração.

O envio SMTP do ERP/Cloud usa a VPS e credencial específica; o SMTP pessoal
por Gmail/Outlook é configuração independente. Não enviar e-mails reais
nesta validação. A implantação depende de prova de ponta a ponta e nova
aprovação.
