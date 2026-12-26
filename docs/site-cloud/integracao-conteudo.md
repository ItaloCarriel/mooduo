# Integração do site comercial ao Cloud — etapa de contrato

Dependência: candidato integrado #427, head 1820348 (site aprovado #399, chat #400, páginas dos módulos #401 e formulário trial #426). Não substitui o portal Cloud ou a base de teste; não altera layouts, rotas, DNS ou produção.

## Contrato implementado

`mooduo.site_publico.cloud_conteudo` fornece cliente HTTP síncrono server-only, inerte por padrão. Habilitar exige `MOODUO_SITE_CLOUD_ENABLED=1` e arquivos absolutos de credenciais protegidos (0400/0600, sem symlink), provisionados separadamente:

- `MOODUO_SITE_CLOUD_READ_TOKEN_FILE`: leitura de /internal/site/v1/publicacao.
- `MOODUO_SITE_CLOUD_INGEST_TOKEN_FILE`: POST /internal/site/v1/leads e /internal/site/v1/tickets.

Host HTTPS fixo cloud.mooduo.com.br, validação TLS padrão, sem redirects, proxies ambientais, corpo remoto em erros ou repetição automática. Nunca colocar token no navegador. GET valida estrutura exata versão 1, revisão positiva, data UTC, ETag SHA256, máximo de resposta e campos públicos permitidos. POST valida UUIDv4, revisão SHA256 de consentimento e campos específicos; sucesso exige HTTP 202 e request_id UUIDv4. Erros 403/409/422/429/503, limites de protocolo e Retry-After tratados, outros estados falham fechados. Mensagens públicas não devem prometer sucesso em erro ou timeout. Repetição só com mesma chave de idempotência e payload, não automaticamente.

## Arquitetura para publicação

O app existente `mooduo.site_publico.app` serve HTML estático de publicação numérica e ponteiro `atual`; não tem acesso a banco. `mooduo.site_publico.paginas.renderizar(DadosSite)` usa layout editorial validado, tema, imagens e campos escapados. Próxima fase: publicador separado (não servidor web) consulta Cloud com ETag, combina dados públicos validados com layout/tema/imagens legais aprovados, renderiza em volume staging, valida links, documentos legais e revisão, troca ponteiro atomicamente somente após sucesso. Última publicação íntegra continua disponível em indisponibilidade temporária; na ausência de snapshot válido, mostra manutenção 503, nunca inventa plano ou preço. O serviço público lê volume readonly, não contém Docker socket, DB de clientes, conta admin, credenciais Cloud de edição nem serviço SMTP. Separar ingress do Cloud e provisionamento.

A etapa seguinte já prepara `cloud_publicador.publicar_cloud` em volume dedicado. Exige baseline DadosSite aprovada, titular CNPJ coincidente, documentos vigentes, preserva páginas, imagens, tema e layout. Somente contato/empresa/preço Cloud são sobrepostos; novos conteúdos continuam sem render até aprovação. Manifesto SHA256, lock de escritor, staging, fsync e ponteiro atômico; revisão antiga e volume inválido recusados. Ainda falta amarrar a baseline aprovada ao processo de publicação na VPS; não use volume do publicador legado.

O formulário existente de teste já usa POST /internal/trials e revisão dupla de privacidade/termos. Não duplicar. Deve continuar bloqueado até prova ponta-a-ponta em homologação: confirmação e-mail, instância de teste individual/isolada, criação dos dados e usuário, ACL, link one-use e expiração de 72h. Site não recebe senha nem envia email diretamente. Cloud é origem de CRM e fila de chamados.

Contato legado persiste arquivos JSON apenas quando Cloud desativado. Se Cloud estiver ativo, o POST legado retorna 503 explícito; não volta para fila do ERP. Backend opt-in MOODUO_SITE_CLOUD_INTAKE_ENABLED=1 disponibiliza GET /contato/cloud/sessao/{tipo} e POST /contato/cloud/{tipo} com nonce UUIDv4, cookie Secure/HttpOnly/SameSite Strict, HMAC, revisão privacy SHA256, Origin e limites de corpo; cliente deve preservar sessão/chave no retry. Lead e ticket separados; Cloud retorna somente request_id. Frontend existente ainda não chama essas rotas: aguarda integração de formulário e aprovação de visual de suporte. Não ativar antes de provas ponta-a-ponta.

## Prévia de navegação (sem alterar design)

Arquivo `docs/site-cloud/preview-comercial.html`: abra em checkout com os assets nativos e use #planos, #blog, #treinamento, #representantes, #suporte para desktop/mobile. Dados ilustrativos; ações bloqueadas, sem formulário operacional.

Manter logotipo, hero, cores/etiquetas, módulos, integrações, rodapé e tipografia do #399 aprovado. Cabeçalho: Soluções | Planos | Blog | Treinamentos | Representantes | Suporte, com CTA Testar grátis por 3 dias condicionado a readiness real. Planos exibe valores e periodicidade publicados via Cloud, sem preço inventado; condições explicadas na seção do plano. Blog usa cards editoriais com título e resumo e detalhe; Treinamento apresenta título, resumo e link HTTPS; Representantes agrupa contatos públicos autorizados por região; Suporte mostra informações da empresa e formulário de chamados. No mobile, manter menu recolhível/cards responsivos. Não mostrar seção vazia sem publicação; mostrar indisponibilidade de ação quando necessária. Rótulos e mensagens críticas visíveis, ajuda discreta acessível. Desenhos desktop/mobile e aprovação são necessários antes de alterar o visual.

## Infraestrutura de publicação

Container público separado na VPS; candidato #427 com CI aprovado, mas não publicado. Confirmar versão integrada, volume inicial válido, endpoints HTTPS health/HTML/404, limites e CSP, sem portas administrativas públicas. Somente após validação e autorização de implantação: rotas apex e www mooduo.com.br para container público, TLS, preservar DNS mail e MX e hosts cloud, app, homologacao. Não fazer DNS sem deploy saudável. Plano de rollback remove somente novas rotas e preserva outros vhosts, snapshot e Cloud.

## Testes

8 ensaios locais em memória passaram (MockTransport), publicação 200/304 e 503, chave extra, 429, lead válido, redirect rejeitado e token ausente. Teste cruzado real com FastAPI/TestClient e SQLite sintético do Cloud confirmou 503/200/304, lead/ticket 202, replay idempotente, 409/422, artigo de 12.000 caracteres e mensagem de 3.000, PII não em texto claro. 4 testes HTTP isolados do canal de atendimento local passaram (transporte falso); ajuste de preço e overlay puro aprovado. Sem rede externa, SMTP, criação de clientes ou publicação real. CI, validação real de filesystem/renderer, desenho de novas páginas e implantação permanecem pendentes.


## Etapa aprovada — páginas e fluxo de publicação

A aprovação da prévia comercial autoriza as páginas adicionais, não um
redesign da home. O renderer reaproveita a casca, tipografia, cores, cartões
e etiquetas nativos. A home, soluções e documentos existentes mantêm os
blocos aprovados. A publicação valida os dados Cloud e gera /planos,
 /blog e detalhes, /treinamentos, /representantes, /suporte e /secoes
quando houver dados publicados; seções sem dados não inventam conteúdo.
Condicionais e valores do plano vêm exclusivamente do documento Cloud.
Os documentos legais continuam da baseline aprovada e vinculados ao CNPJ.

A arquitetura operacional usa dois comandos distintos. Em ambiente editorial
central restrito e revisado, exporte o layout aprovado sem preço/contato antigos
ou credenciais (arquivo privado novo e SHA256):

```sh
python -m mooduo.site_publico exportar-layout-cloud \
  --empresa <UUID-da-empresa-institucional> --layout /layout/aprovado.json
```

O publicador sem acesso a banco recebe arquivo readonly e hash revisado.
Em volume exclusivo (já criado e com permissão de escrita apenas para o
publicador), a cada rodada agendada pelo operador:

```sh
python -m mooduo.site_publico publicar-cloud --layout /layout/aprovado.json \
  --layout-sha256 <hash-aprovado> --dir /app/data/site-cloud
```

Configure MOODUO_SITE_CLOUD_ENABLED=1 e o arquivo privado de token READ
no publicador. O webserver usa o snapshot em volume readonly com
MOODUO_SITE_SNAPSHOT_DIR=/app/data/site-cloud, sem acesso ao banco central.
Se o Cloud retornar 304, não reescreve o snapshot; nova edição do layout
aprovado exige uma nova revisão Cloud. Se falhar, não substitui o último
snapshot. A revisão é monotônica e o manifesto garante a consistência
da publicação em disco. Sem snapshot válido, não atender o domínio.
Nenhuma dessas ações foi executada em produção.

O formulário nativo mantém os rótulos e disposição do site; o novo suporte
usa a mesma linguagem. Ambos obtêm uma sessão pelo backend, comparam a
revisão legal publicada, e só mostram protocolo após HTTP 202 válido.
Se a sessão expirar, o canal falhar ou a política mudar, o erro é visível.
Retry de falha incerta preserva conteúdo e chave idempotente; sucesso não
pode ser reenviado pela mesma tela. Não existe fallback local no modo Cloud.
Form sem JS fica desabilitado com aviso. MOODUO_SITE_CLOUD_INTAKE_ENABLED=1
só deve ser ativado depois de testes ponta-a-ponta no Cloud e configuração
de consentimentos válidos. O fluxo /teste continua independente, com flag,
allowlist de apps, autenticação e readiness existentes. Não publicar CTA
até homologação real com e-mail, isolamento e expiração testados.

A suíte local sintética aproveita o renderer e o filesystem reais.
O workflow 'Site Cloud visual e formulário' roda Chromium em Ubuntu 24.04
com screenshots 1440/390 e FastAPI interceptado por Playwright, sem rede externa.
