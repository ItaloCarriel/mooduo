# Integração do site comercial ao Cloud — etapa de contrato

Dependência: candidato integrado #427, head 1820348 (site aprovado #399, chat #400, páginas dos módulos #401 e formulário trial #426). Não substitui o portal Cloud ou a base de teste; não altera layouts, rotas, DNS ou produção.

## Contrato implementado

`mooduo.site_publico.cloud_conteudo` fornece cliente HTTP síncrono server-only, inerte por padrão. Habilitar exige `MOODUO_SITE_CLOUD_ENABLED=1` e arquivos absolutos de credenciais protegidos (0400/0600, sem symlink), provisionados separadamente:

- `MOODUO_SITE_CLOUD_READ_TOKEN_FILE`: leitura de /internal/site/v1/publicacao.
- `MOODUO_SITE_CLOUD_INGEST_TOKEN_FILE`: POST /internal/site/v1/leads e /internal/site/v1/tickets.

Host HTTPS fixo cloud.mooduo.com.br, validação TLS padrão, sem redirects, proxies ambientais, corpo remoto em erros ou repetição automática. Nunca colocar token no navegador. GET valida estrutura exata versão 1, revisão positiva, data UTC, ETag SHA256, máximo de resposta e campos públicos permitidos. POST valida UUIDv4, revisão SHA256 de consentimento e campos específicos; sucesso exige HTTP 202 e request_id UUIDv4. Erros 403/409/422/429/503, limites de protocolo e Retry-After tratados, outros estados falham fechados. Mensagens públicas não devem prometer sucesso em erro ou timeout. Repetição só com mesma chave de idempotência e payload, não automaticamente.

## Arquitetura para publicação

O app existente `mooduo.site_publico.app` serve HTML estático de publicação numérica e ponteiro `atual`; não tem acesso a banco. `mooduo.site_publico.paginas.renderizar(DadosSite)` usa layout editorial validado, tema, imagens e campos escapados. Próxima fase: publicador separado (não servidor web) consulta Cloud com ETag, combina dados públicos validados com layout/tema/imagens legais aprovados, renderiza em volume staging, valida links, documentos legais e revisão, troca ponteiro atomicamente somente após sucesso. Última publicação íntegra continua disponível em indisponibilidade temporária; na ausência de snapshot válido, mostra manutenção 503, nunca inventa plano ou preço. O serviço público lê volume readonly, não contém Docker socket, DB de clientes, conta admin, credenciais Cloud de edição nem serviço SMTP. Separar ingress do Cloud e provisionamento.

O formulário existente de teste já usa POST /internal/trials e revisão dupla de privacidade/termos. Não duplicar. Deve continuar bloqueado até prova ponta-a-ponta em homologação: confirmação e-mail, instância de teste individual/isolada, criação dos dados e usuário, ACL, link one-use e expiração de 72h. Site não recebe senha nem envia email diretamente. Cloud é origem de CRM e fila de chamados.

Contato legado persiste arquivos JSON: **não foi redirecionado** neste recorte. Integrar com POST leads apenas após sessão/nonce de uso por formulário, validação Origin/CSRF, revisão da política vigente, limite de corpo e idempotência durável; Cloud recebe e-mail/nome/empresa/telefone/mensagem apenas, não IP/UserAgent. Tickets usam fluxo separado com assunto, confirmação e referência opaca. Sem fallback causando duplicação ou falsa confirmação. Novo formulário de suporte exige aprovação visual.

## Prévia de navegação (proposta textual, sem alterar design)

Manter logotipo, hero, cores/etiquetas, módulos, integrações, rodapé e tipografia do #399 aprovado. Cabeçalho: Soluções | Planos | Blog | Treinamentos | Representantes | Suporte, com CTA Testar grátis por 3 dias condicionado a readiness real. Planos exibe valores e periodicidade publicados via Cloud, sem preço inventado; condições explicadas na seção do plano. Blog usa cards editoriais com título e resumo e detalhe; Treinamento apresenta título, resumo e link HTTPS; Representantes agrupa contatos públicos autorizados por região; Suporte mostra informações da empresa e formulário de chamados. No mobile, manter menu recolhível/cards responsivos. Não mostrar seção vazia sem publicação; mostrar indisponibilidade de ação quando necessária. Rótulos e mensagens críticas visíveis, ajuda discreta acessível. Desenhos desktop/mobile e aprovação são necessários antes de alterar o visual.

## Infraestrutura de publicação

Container público separado na VPS; candidato #427 testado no CI e imagem validada, mas não publicado. Confirmar versão integrada, volume inicial válido, endpoints HTTPS health/HTML/404, limites e CSP, sem portas administrativas públicas. Somente após validação e autorização de implantação: rotas apex e www mooduo.com.br para container público, TLS, preservar DNS mail e MX e hosts cloud, app, homologacao. Não fazer DNS sem deploy saudável. Plano de rollback remove somente novas rotas e preserva outros vhosts, snapshot e Cloud.

## Testes

8 ensaios locais em memória passaram (MockTransport), publicação 200/304 e 503, chave extra, 429, lead válido, redirect rejeitado e token ausente. Sem rede externa, SMTP, criação de clientes ou alteração de layout. Workflow de CI da branch aguarda execução; implantação e integração real continuam pendentes.
