# Perfis de conversas Evolution existentes (piloto opt-in)

O preenchimento dos nomes pelo webhook não é retroativo. O cache de perfis
resolve nomes e avatares de conversas já existentes sem esperar nova mensagem.
Não importa agenda, mensagens, grupos, status, dados de negócios, histórico
ou outros dados do WhatsApp. Não envia mensagens. Não altera vínculos do CRM.

- **Contrato upstream**: [Evolution API 2.3.8, channel.service.ts, fetchContacts](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/services/channel.service.ts#L467-L506)
  filtra por instanceId e remoteJid exato. Requisição tem where.remoteJid
  com JID PN completo e offset=2 para detectar resposta ambígua. O retorno é
  aceito apenas para a instância exata e uma linha individual. Campo pushName
  pode estar indisponível; o número continua como fallback.
- [Rota fetchProfilePictureUrl](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/routes/chat.router.ts#L95-L103)
  com corpo number; [Baileys handler](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/integrations/channel/whatsapp/whatsapp.baileys.service.ts#L1875-L1884)
  retorna wuid e URL ou null. Só o wuid PN idêntico é aceito, nunca LID
  nem heurística de nono dígito.
- Não usa fetchProfile, que no upstream consulta também status e dados
  comerciais. Não usa findMessages, findChats nem consultas sem filtro.
- O cliente abre explicitamente a tela Evolution e faz uma única passagem
  de até 16 conversas já listadas, priorizando a selecionada, espaçada.
  A cada tentativa o servidor valida admin e empresa, conversa/conta e
  pins, um claim por conta, máximo 10 tentativas por minuto e 64 entradas.
  A consulta não faz parte do polling de estado, nem da rota de imagem.
- A cada consulta verifica antes/depois a identidade live com fetchInstances
  filtrado por instância. A reserva é durável, confirmada em transação nova
  antes da consulta, e a gravação revalida contexto, credencial e token
  após a rede. Prazo total 12s em filhos isolados; lease 25s, sem retry
  automático da operação. Tentativa expirada vira negativo, preservando
  contagem no minuto. Cache positivo máximo 1h; negativo 10min.
- URL volátil, nunca persistida, logada, enviada ao navegador nem usada como
  URL do avatar. CDN aceita somente HTTPS pps.whatsapp.net:443 /v/ (host de
  exemplo do projeto Evolution GO, **não** uma garantia de retorno em todo
  ambiente). A-only público, IP pinado, SNI e CA, sem redirect/proxy,
  limite de bytes/MIME, worker separado do provider sem chave. PNG 192px
  recodificado com Pillow, sem metadados; limite 128 KiB. Nenhuma foto
  exposta sem autorização do contato/conversa/conta local.
- RLS ENABLE/FORCE, FK composta inclui número exato. Cache privado separado
  de mensagens e registros CRM, sem ORM/sync. Purge em worker exclusivamente de retenção,
  sem rede nem ganchos ORM; remove expirados e contas inativas. Leitura recusa expiração
  imediatamente. Prioridade: nome/foto válidos no cadastro Mooduo,
  nome autenticado do webhook, nome provider cache, fallback número/iniciais.
- Flag MOODUO_WA_EVOLUTION_CHAT_PROFILE padrão desligada; exige limpeza
  recente e bem-sucedida (até 120 s), independentemente do scheduler geral.
  Worker roda a cada 60 s somente com pin de empresa válido, inclusive se a
  flag for desligada para expirar o cache anterior. Falha de limpeza desativa
  novas consultas e exposição do cache. Restrita aos pins existentes do piloto. Nenhum fetch real em teste.
  Perfis que o provedor não disponibiliza mantêm fallback.
- Testes: 44 casos puros na implementação real e SQL das constraints em
  PostgreSQL WASM: RLS, FK de contato, lease único, TTL, byte cap. Teste
  HTTP/PG integrado sintético cobre conversa preexistente, CSRF/ACL,
  cache, leitura de avatar, isolamento, purge e operação sem envio.
  Validação PG real/CI ainda pendente. Não habilitar nem publicar até
  autorização de release e testes concluídos.
