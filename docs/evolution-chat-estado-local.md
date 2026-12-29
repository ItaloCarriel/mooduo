# Evolution: favoritos e não lidas por operador (laboratório)

Este recorte não registra rotas HTTP, não muda o chat nativo e não envia nenhuma
confirmação de leitura ao WhatsApp. Não está exposto nem ativado. Apenas conversas
individuais do vínculo piloto vigente; nenhum grupo, importação ou busca externa.

## Contrato para integração futura

- `resumir(env, [UUID, ...])`: chamada de leitura na lista existente, depois de
  autenticação e seleção de empresa ativa. Retorna dicionário indexado pelo UUID,
  `favorita` (booleano) e `nao_lidas` (contagem real de entradas locais ainda não
  vistas por aquele operador). Máximo 100 conversas já autorizadas; outra empresa,
  vínculo anterior ou UUID ausente não retorna estado. Contadores referem-se às
  conversas da janela da lista; não chamar isso de total global sem paginação.
- `favoritar(env, conversa, bool)`: POST autenticado com proteção CSRF nativa,
  ação explícita; recebe o valor desejado, não alterna silenciosamente.
- `marcar_visiveis(env, conversa, [UUID das entradas renderizadas])`: POST autenticado
  com CSRF, após abertura explícita da conversa ativa e somente quando o documento
  estiver visível, os IDs estiverem efetivamente renderizados/visíveis no painel
  aberto e aquele painel ainda pertencer à conversa escolhida. Máximo 100 IDs por
  pedido. Não disparar de GET, polling em segundo plano, notificações de presença
  ou confirmações do provedor; descartar resposta obsoleta e troca de conversa.
  Não aceitar número da ordem, relógio, empresa, conta ou usuário do formulário.
  O cliente deve enviar UUID das entradas que o servidor já apresentou; não
  incluir saídas, IDs de outro painel nem selecionar toda a caixa de entrada.
  Pode reconhecer lotes adicionais quando o operador abrir/rolar explicitamente
  o histórico. Não inventar leitura de mensagens que nunca chegaram ao Mooduo.
- Rotas candidatas: `POST /chat/evolution/{conversa}/favorita` e
  `POST /chat/evolution/{conversa}/vistos`, com sessão, CSRF e transação do
  servidor, retorno de erro legível e rollback em `ChatErro`. A lista GET apenas
  agrega `resumir` aos resultados atuais. Testar autorização/CSRF e as abas em
  navegador antes de habilitar. Não exibir chip com zero fictício se o serviço
  estiver indisponível. Grupos devem permanecer desabilitados no piloto.

## Ordem e concorrência

A migração 0013 adiciona `ordem_local` gerada no banco, não derivada do horário
informado pelo provedor e nunca exposta na API. Trigger adquire lock da conversa
exata antes de alocar a próxima sequência (`CACHE 1`) e preserva escopo/ordem
imutáveis. O caminho existente de ingestão trava a conta antes da conversa e
continua deduplicando IDs do provedor. O serviço mutável usa a mesma ordem de
locks. Saídas podem consumir números, mas só entradas participam da contagem e
cursor. Replays de ID, rollback e lacunas da sequência não criam novos itens.

O cursor por usuário só avança pelo prefixo contíguo de entradas reconhecidas.
O conjunto esparso acima do cursor registra precisamente IDs renderizados até
preencher as lacunas; entradas novas e atrasadas ficam não lidas independentemente
de timestamps, e uma janela de 100 itens não marca o restante como lido. Após
compactação, o conjunto esparso é removido abaixo do cursor. Favoritos não mudam
a leitura. RLS ENABLE/FORCE exige usuário da transação e empresa ativa declarada
pelo serviço, além da empresa permitida; FKs conferem cada conversa/conta e tipo
entrada. `_admin` revalida administrador ativo e vínculo de empresa, `_config`
a configuração/pin vigente, `_conta` a conta ativa e `_conversa` o UUID exato.

## Migração e validação

**Não aplicar em produção neste recorte.** O `ADD COLUMN ... DEFAULT nextval()`
reescreve fisicamente `wa_evo_item` e exige lock exclusivo; a criação de índices
adiciona custo. Não relaxa FORCE RLS. Mensagens preexistentes recebem ordens locais
em ordem física não histórica e contam originalmente como não lidas (não há
prova de leitura antiga); nenhuma leitura histórica é inventada. Antes de deploy,
medir volume/lock em cópia sintética ou backup isolado e avaliar janela operacional.
Se alto volume, preferir migração futura em fases: coluna nullable + trigger,
backfill em lotes sob scope/lock, sem habilitar a UI até completar e validar a
ordem/constraints, finalize NOT NULL e índices ajustados ao volume. Não improvisar
migração em produção. Aplicar apenas após CI PostgreSQL e teste integrado de rotas.
