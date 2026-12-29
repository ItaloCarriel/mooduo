# Integração de interface, recibos e caixa por operador (laboratório)

**Rascunho; não publicar/ativar por consequência da integração.** Combina os
heads verificados dos PRs #469 (recibos), #470 (visual) e #471 (estado local),
sobre dc501e9. Não muda o vínculo, a ativação de recebimento, a política de
autorização do primeiro envio, a tentativa de envio, a conferência manual,
nem o armazenamento/download de mídia. Não transmite confirmação de leitura
ao WhatsApp, não importa histórico, não cria grupos ou presença fictícia.

## Flags independentes e desabilitadas por padrão

- `MOODUO_WA_EVOLUTION_CHAT_LOCAL_STATE=1`: favoritos e contadores reais por
  operador, limite de até 100 conversas autorizadas na lista. O contador do filtro
  considera conversas carregadas/pesquisadas, não o total global da conta.
- `MOODUO_WA_EVOLUTION_CHAT_RECEIPTS=1`: exibe somente recibos autenticados
  persistidos por #469. Entrega e leitura distintas, sem horário inventado:
  MESSAGES_UPDATE do Evolution não fornece esse instante. Aceita pelo provedor
  é um único check neutro, não comprova entrega. Não se alteram eventos, flags
  de mídia ou webhook ao iniciar; qualquer upgrade exige autorização específica.
- Com flags desligadas, não há ações/requisições de estado local nem recibos
  inventados. Timestamp, direção e tipo da última mensagem são dados locais
  reais, independentes dessas flags.

## Exposição na interface, não leitura humana

GET /chat/evolution/estado e SSR retornam somente conversas/mensagens
autorizadas, com cache privado no-store. Quando a flag local está ligada,
SSR/poll emitem snapshot assinado de até 100 UUIDs de **entradas** retornadas,
com validade de 60 s, derivação de chave ligada ao token CSRF da sessão e claims
de operador, empresa ativa, conta e conversa. Não inclui o segredo ou CSRF em
texto no snapshot. O servidor verifica autenticidade, validade, vínculo atual sob
lock e que o lote é subset exato do snapshot, e o serviço PostgreSQL verifica
cada UUID de entrada. Replays válidos são idempotentes; novos/atrasados jamais
são marcados por ordem extrapolada.

O browser só faz POST /chat/evolution/{id}/lidas quando a URL da conversa está
aberta, documento visível/focado, balão de entrada efetivamente intersectado,
sem modal/oclusão no ponto visível e com permanência breve (350 ms). IDs
renderizados mas fora da área visível, mensagens enviadas, lista sem conversa,
documento oculto e componentes desconectados não são marcados. Isso comprova
exposição geométrica na interface, **não** que alguém leu ou compreendeu a
mensagem. Ninguém recebe recibo por esse POST.

POST /chat/evolution/{id}/favorita recebe booleano desejado, não alternância.
Ambas as mutações requerem sessão atual, autorização nativa, administrador,
empresa/conta/conversa ativas, CSRF header explícito, origem compatível,
JSON estrito limitado a 16 KiB e máximo de 100 UUIDs. Nenhum campo de
empresa, usuário, conta, ordem ou horário é aceito do cliente.

## Migração/release

0012 e 0013 foram preservadas, com FORCE RLS, chaves compostas e ordem
transacional por conversa. 0013 reescreve histórico/coluna e bloqueia a tabela:
medir duração, espaço e contenção em laboratório com volume representativo
antes de qualquer deployment. Verificar ACL/RLS, migração e restauração/backup,
flags em off, rollback compatível e homologação isolada. Não executar em
produção nem ligar flags só porque o PR foi integrado.

Validação local: unidade de assinatura/CSRF/limites e SSR/JS, Chromium com
dados exclusivamente sintéticos, visibilidade/favoritos e preservação de áudio.
A suíte HTTP/PG inclui isolamento/rotacionamento de conta e sessão, cross-CSRF,
não exposição de IDs fora do snapshot, receipt flag independente e per-operator.
O PostgreSQL local foi bloqueado pelo sandbox AF_UNIX, portanto exigir CI PG
verde para o head exato e teste de homologação autorizado antes de release.
