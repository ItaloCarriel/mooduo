# Permissões operacionais — recorte de laboratório

O cadastro de grupos de acesso existente é a fonte: a coluna opcional
codigo_operacao dá um identificador estável a um grupo do sistema. Não
cria outra relação usuário/grupo, não atribui grupos automaticamente e
não modifica direitos existentes. A regra de banco impede grupo de
liberação de se tornar padrão para novos usuários.

O catálogo contém 126 liberações propostas em 26 addons técnicos. Ele
não é um recurso habilitado. A disponibilidade deve filtrar instalado
e habilitado na empresa, sem apagar associações ao desinstalar/desligar.
Direitos CRUD e regras de registro continuam independentes das ações.
A UI será baseada no formulário e grupos existentes.

Apenas duas operações têm pontos de validação inicial: retirada de item
e redução de quantidade na camada de ORM de venda no PDV. A policy de
laboratório exige usuário ativo, empresa ativa autorizada, módulo
instalado/habilitado e grupo efetivo ativo. Não usa o fallback permissivo
do legado. O administrador global passa apenas nessa empresa, não em
módulo desativado. Um usuário do portal não é um operador de PDV.
Não concede direitos a atores sem identificação. Herança percorre apenas
grupos ativos e é consultada no momento da decisão.

A opção MOODUO_ACESSO_OPERACIONAL_LAB=1 é estritamente para banco
descartável mooduo_test*. NÃO habilitar fora do laboratório, nem dar
merge parcial para disponibilizar como segurança completa. A migração
não cria grupo em produção; a preparação grupos_do_lab exige esse
modo explícito. Os pontos normais mantêm o comportamento legado.

Pendente: prova PostgreSQL integrada, rastreio de exclusão/redução,
controle de mutações por outras superfícies, offline e conciliação,
aprovação de supervisor, limite e liberação explícita de descontos,
proteção de custo/margem e derivados de todos os canais, matriz de ACL
por modelo e regras por registro, tela aprovada e grupos iniciais com
migração e comparação de impacto. O catálogo enumera requisitos, não
direitos funcionais já suportados. Nada deve alterar produção nesta
etapa.

## Rastreio de retirada e redução (segundo recorte)

A camada ORM do laboratório trava a venda antes da linha e relê a
quantidade antes de autorizar; um objeto antigo não pode transformar
uma redução em falso aumento. A mutação e seu registro em
`pos_auditoria_item` são executados no mesmo savepoint, inclusive para um
lote. O histórico preserva os IDs da venda, item, produto, empresa e
operador, valores antes/depois e horário do banco. A exclusão de item
não elimina o histórico. RLS limita as empresas e gatilhos impedem
UPDATE, DELETE e TRUNCATE de rotina. Não é prova contra administradores
com capacidade de remover gatilhos ou modificar o banco.

O motivo opcional pode ser recebido pelo serviço/ORM (3–255 caracteres);
nenhum motivo humano é inventado quando não foi fornecido. A coleta
obrigatória pelo checkout, autorização de supervisor, testes concorrentes
com duas conexões independentes, sincronização/offline, descarte e
operações SQL externas continuam pendentes. Não há interface de
consulta, e a tabela não integra o catálogo de modelos/exports.
Nenhuma alteração na política legada na ausência do opt-in.

## Descarte explícito e retenção (terceiro recorte)

No laboratório, venda com itens só pode ser descartada pelo direito
`pdv.descartar`. A venda/itens permanecem registrados e o snapshot
`pos_auditoria_descarte` guarda estado, número de linhas e subtotal,
operador, empresa, motivo se informado e horário. O estado descartado
não pode voltar a rascunho nem receber novos itens. A inclusão usa a
mesma trava da venda que o descarte e a alteração de quantidade.
A retomada automática exige que o rascunho continue vazio sob essa
trava, inclusive se o operador puder descartar vendas manualmente.
O teste adicional usa duas conexões independentes com leitura antiga
para tentar reduzir sem direito. Não processa cobrança nem documento fiscal.
A disputa com finalização e o bloqueio de todas as entradas offline/SQL
ainda precisam de prova separada. Nada disso ativa a política em produção.
