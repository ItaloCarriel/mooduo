# Desconto na origem da ordem de serviço (laboratório)

Recorte do PR de auditoria operacional. O direito `servicos.desconto` é
independente de `vendas.desconto`; não integra o catálogo de operações
conectadas globalmente nem concede acesso ao módulo, aos registros ou ao
recebimento. Só opera com `MOODUO_ACESSO_OPERACIONAL_LAB=1` e banco
`mooduo_test*`, com grupos preparados explicitamente, sem adesão automática.

- Cabeçalho: peças e serviços separados. Valida ator/empresa ativa e teto
  efetivo sobre linhas, incluindo as alterações de grade antes do UPDATE.
- Itens: criação, edição e chamada direta de escrita; valida percentual,
  teto do tipo e limite individual. Nova linha com desconto herdado também
  exige concessão. Manter/reduzir desconto existente continua sujeito aos
  limites e ACL nativos.
- Trava pais em ordem de ID antes de itens, relê vínculo e registros sob
  ACL/RLS. Se a linha foi movida ou reclassificada desde a leitura, a
  mutação de desconto não usa a nova origem silenciosamente. Mudança de
  pai, empresa, tipo ou produto/código com descontos
  existentes/herdados fica bloqueada neste recorte, inclusive para quem
  tem a concessão. Não confia em hooks, contexto sistema ou referência
  textual de origem como autorização.
- Validação antes/depois dos hooks e da grade, com savepoint, para que uma
  recusa não deixe alterações parciais.

Não cobre autorização geral de exclusão ou preço, sincronização/replicação, cancelamento,
recebimento, venda/fatura derivada, estoque ou emissão fiscal. Não ativar em
produção. Recebimento com desconto exige futura trilha de proveniência e
revisão específica antes de qualquer mudança. Testes do recorte usam OS
sintética aberta e nunca a recebem.


Limitação conservadora: a grade é processada antes da gravação do cabeçalho.
Se uma redução do desconto de cabeçalho e um aumento de item no mesmo
salvamento ultrapassarem o limite sobre o cabeçalho anterior, a operação
é recusada e revertida; primeiro salve a redução, depois o aumento. Uma
transição conjunta precisa de avaliação da grade final e locks completos,
não de relaxamento do limite durante a transação.


Pré-validação isolada da cópia de desconto: `receber` trava e relê a
origem com a regra nativa no laboratório. Antes de procurar/criar
a conta de serviço, exige o direito **atual** `vendas.desconto`, ACL de
criação da venda/linha e alteração do pedido, empresa ativa e limite
individual para os descontos efetivos que serão copiados. Usa exatamente
esses percentuais na grade; a autorização nativa de criação continua
obrigatória. Não concede autorização derivada de uma OS anteriormente
aprovada. O teste de autoridade interrompe a execução na entrada da rotina
de conta, sem criar conta, venda, fatura, estoque ou documento fiscal.
No balcão, a mesma pré-validação adquire a trava da OS e recusa
permissão insuficiente antes do lançamento de comissões. O recebimento
revalida após essa etapa. Os testes interrompem na entrada da comissão
ou da conta; não comprovam o fluxo inteiro de recebimento. A prova da origem e das alterações de preço/quantidade,
a autorização do próprio recebimento e o tratamento de efeitos posteriores
continuam pendentes. Modo fora do laboratório inalterado.


Aumento de abatimento nominal: editar quantidade ou preço unitário de uma
linha com desconto próprio/herdado trava a origem, relê a linha e exige a
concessão atual de Serviços, inclusive se o percentual não aumenta. Compara
valores antes e após arredondamento de armazenamento, reavalia o limite atual
em caso de aumento e repete depois dos hooks. Reduzir o abatimento continua
permitido pela ACL existente. Não é controle geral do preço de venda nem prova
de cálculo/total fiscal. Exclusão de item adquire a mesma sequência de locks
antes da conferência da OS aberta e da exclusão nativa; não autoriza exclusão
pela concessão de desconto, nem cria direito novo. A grade e o método de
exclusão usam a mesma ACL/RLS. Alterações via sincronização e operações de
cancelamento/recebimento integral ainda exigem revisão.


Subtotal da linha: mesmo alteração textual adquire os locks nativos e relê
a linha antes do hook que calcula o total. Na criação e após os hooks de
gravação, recusa subtotal divergente da fórmula nativa (quantidade × preço
com percentual da linha). Escrita interna que altera a base sem corrigir o
total é recusada. Não define política geral de preço/comissão nem substitui
a conciliação de arredondamentos, venda, fiscal ou sincronização.

A precisão persistida também é conferida: quantidade (4 casas), preço
unitário (6) e desconto da linha (4) são arredondados como no numeric do
PostgreSQL. Se o subtotal nativo em centavos mudar após esse arredondamento,
a mutação é recusada com mensagem para revisar as casas decimais, sem
alterar silenciosamente quantidade, preço ou desconto. Valores excedentes
de precisão que não causam divergência monetária permanecem válidos neste
recorte. Não é validação global de comissão, tributação ou faturamento.

Entrada de recebimento: direito parcial independente `servicos.receber`,
preparado somente no laboratório, sem autoatribuição nem exposição como
direito global concluído. Antes de efeitos de faturamento ou de balcão,
exige ator real ativo, empresa ativa, módulo instalado/habilitado, papel
nativo de recebimento e ACL/RLS de leitura/escrita da OS. Relê a origem
sob a mesma trava dos itens e confere a concessão novamente. O balcão
exige que o operador do caixa seja o próprio ator; também vale para
comanda já faturada. O caminho de faturamento automático chega à mesma
guarda, sem autorização implícita pelo contexto de sistema. O teste
integrado interrompe antes de comissão/conta/fatura/baixa; não comprova
o recebimento inteiro nem autorização para baixar títulos financeiros
diretamente, alterar estado/vínculos da OS, estornar, emitir nota ou
processar sincronização.

### Cancelamento não faturado (recorte parcial)

O grupo não atribuído automaticamente `servicos.cancelar` protege a entrada
em `cancelar` e a gravação da fase cancelada pelo ORM (inclusive após hooks).
Exige ator real, grupo ativo, papel nativo de atendente/gerente, ACL/RLS,
empresa ativa e OS aberta relida sob lock, sem fatura. Criação diretamente
cancelada é recusada. O recorte não cobre reabertura, exclusão da OS,
estorno financeiro, sync ou edição de vínculos. Não expõe a permissão
como cobertura completa.


A escrita direta de estado/situação de cancelamento fica bloqueada mesmo
com o grupo no laboratório. Somente a ação nativa, com escopo interno
vinculado à mesma sessão, OS e situação de fase cancelada, pode efetuar a
transição. Estado e histórico de justificativa são atômicos no savepoint.
Criação com situação cancelada e estado aberto também é recusada. Não cobre
reabertura, estorno, edição do cadastro de situações ou sincronização.

### Administração dos papéis de Serviços (recorte independente)

A tela de acesso e de tokens exige gerente (servico_web.bloqueio e
acesso_web._gerente), mas essa decisão não era aplicada pelo modelo
`svc.papel`, que tem somente o hook de validação do cadastro. Uma ACL
genérica de escrita não deve permitir que o atendente promova a si próprio.
O laboratório verifica gerente nativo ou administrador ativo, usuário
interno, vínculo real à empresa ativa e módulo instalado/habilitado,
antes de criar/alterar/arquivar e novamente após hooks. A ACL e a regra
nativas continuam necessárias; lotes usam savepoint. Sem usuário ou em
contexto sistema, a alteração não é autorizada. O modelo não possui
semente nativa de papéis; a ausência de cadastro conserva o papel
atendente. Permite pôr um acesso inativo, inclusive para um usuário que
saiu da empresa, sem transferir o acesso a outro CNPJ.

Não muda o comportamento legado nem concede papel ou grupo. A configuração
de tipo/situação/transição ainda exige decisão de autoridade e análise da
semente (garantir_tipos, garantir_situacoes e presets de ramos). A revisão
desses cadastros deve abordar sincronização, preços, comissões, aprovação,
estoque e emissão automática; não restringir suas sementes por este
recorte. A prova de revogação simultânea entre transações, regras de
leitura dos técnicos, vínculos de funcionário e administração de tokens
também continua pendente. Cenários de teste são sintéticos; sem emitir,
receber, cancelar ou movimentar estoque real.
