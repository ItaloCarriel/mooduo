# Treinamentos — Fase 1: catálogo administrativo

## Instalação e uso

1. O administrador instala **Treinamentos** em Apps. O módulo é opcional, não é instalado pelo ramo de atividade e só é ligado na empresa escolhida. Em Configurações → Módulos por empresa é possível desligá-lo sem apagar dados. A desinstalação mantém o histórico, conforme o instalador nativo.
2. Em Configurações → Usuários e empresas / Grupos de acesso, atribua **Treinamentos → Instrutor** ou **Administrador** apenas às pessoas autorizadas. O grupo Usuário não é padrão e nesta fase não dá acesso ao catálogo administrativo. O administrador do sistema também pode administrar os cursos das empresas às quais está vinculado. O instrutor administra somente cursos atribuídos a ele, na empresa ativa.
3. No aplicativo, use **Cursos → Novo**. Cadastre título, descrição, capa, categoria, etiquetas, nível, idioma, duração, modalidade, responsável, visibilidade, política de inscrição, pré-requisitos e regra de conclusão.
4. Na ficha, aba Conteúdo, crie seções e depois lições. A ordenação é numérica (ordem, identificador como desempate). A lição pode ser artigo, imagem, PDF, vídeo do YouTube/Vimeo ou arquivo MP4/WebM. Marque as obrigatórias. O artigo aceita formatação simples, e imagens são recodificadas.
5. **Publicar** exige ao menos uma lição e, quando aplicável, ao menos uma obrigatória. Uma versão publicada fica imutável. **Nova versão** cria cópia em rascunho, mantendo a versão anterior publicada. **Duplicar** cria outro curso em rascunho. **Arquivar** retira o curso do catálogo operacional sem destruir conteúdo ou histórico. Apenas seções vazias e lições de rascunhos podem ser removidas.

A tela usa navegação, busca, filtros, ícones de visão, abas e ajuda contextual do Mooduo. Celular exibe Kanban, sem tabela de lista. Não há dependência do Odoo nem ativos externos.

## Arquitetura e modelo de dados

Python/FastAPI/Jinja, PostgreSQL, migração incremental e `env_of`/sessão/CSRF do núcleo. Os registros compõem um agregado versionado: `trein_curso` (identidade, responsável, estado, pointer à versão publicada), `trein_versao` (metadados, capa, revisão otimista), `trein_secao`, `trein_licao`, `trein_prerequisito` e `trein_evento` (ator, ação, instante, versão, alvo). As chaves compostas incluem empresa, curso e versão; a publicação congela o conteúdo com triggers. A auditoria é append-only. Os dados são guardados em PostgreSQL e incluídos no backup da empresa.

**Decisão de fronteira:** como nos fluxos de Ponto e WhatsApp, as tabelas do agregado são privadas do serviço. O manifesto não as publica como modelos de CRUD genérico, Studio, importador ou MCP. O ORM geral tem permissões permissivas por omissão quando não há ACL; não é usado para modificar versões, mídias ou registros de auditoria. As ações tipadas do serviço verificam a empresa ativa, associação do usuário ativo à empresa, ausência de perfil portal, grupo nativo e curso sob responsabilidade. RLS FORCE por empresa e chaves estrangeiras compostas são barreiras adicionais. O serviço nunca usa `acesso.sistema()` para conceder acesso. O usuário sem papel de gestão não recebe dados. Não há cópia de dados entre empresas autorizadas simultaneamente: é necessário trabalhar na empresa ativa.

Criação, edição, conteúdo, publicação e eventos são transacionais. O bloqueio da linha do curso e o número de revisão evitam sobrescrever um rascunho editado simultaneamente. Publicação e arquivamento são serializados por empresa para validar dependências. Uma publicação com pré-requisito arquivado ou cadeia circular é recusada. As permissões são relidas em cada ação; não se promete revogação durante o milissegundo de uma ação já em execução, nem acesso de empresas filiais por herança.

Armazenamento privado: capa até 4 MB, arquivo de lição até 5 MB, versão até 100 MB de mídias, 200 seções/500 lições. Imagens JPEG/PNG/WEBP são decodificadas e recodificadas para JPEG; SVG/HTML ativo não é aceito. PDF e contêiner de vídeo têm formato detectado por assinatura e tamanho; não se declara antivírus nem validação de todos os codecs. Documentos e vídeo são downloads privados com `nosniff`, sem cache. Imagens recodificadas são exibidas mediante autenticação. URL de vídeo é HTTPS em host permitido; não há fetch/iframe do servidor. Artigo usa uma allowlist de tags editoriais, nenhum atributo arbitrário, e escapa texto. Sem sincronização offline nesta fase.

## Rotas / ações

| Método | Rota | Uso |
| --- | --- | --- |
| GET | `/treinamentos/cursos` | Lista, Kanban, painel e filtros |
| GET/POST | `/treinamentos/cursos/novo` | Criação de rascunho |
| GET | `/treinamentos/cursos/{curso}?versao={versao}` | Ficha e versões, conteúdo e histórico |
| GET/POST | `/treinamentos/cursos/{curso}/versoes/{versao}/editar` | Metadados, capa e requisitos |
| GET/POST | `/treinamentos/cursos/{curso}/versoes/{versao}/{secao ou licao}/novo` | Criação de conteúdo |
| GET/POST | `/treinamentos/cursos/{curso}/versoes/{versao}/{secao ou licao}/{id}/editar` | Edição de conteúdo |
| POST | `/treinamentos/cursos/{curso}/versoes/{versao}/{secao ou licao}/{id}/remover` | Remoção de conteúdo em rascunho |
| POST | `/treinamentos/cursos/{curso}/publicar/{versao}` | Publicação |
| POST | `/treinamentos/cursos/{curso}/nova-versao`, `/duplicar/{versao}`, `/arquivar` (sob o mesmo curso) | Ações explícitas |
| GET | `/treinamentos/cursos/{curso}/versoes/{versao}/capa` e `/licao/{licao}/arquivo` | Mídia privada, autorizada por curso/versão |
| GET/POST | `/api/treinamentos/cursos` | Listagem/criação JSON (sem upload) |
| GET | `/api/treinamentos/cursos/{curso}` | Detalhe JSON |
| POST | `/api/treinamentos/cursos/{curso}/acoes/{acao}` | `editar`, `publicar`, `nova-versao`, `duplicar`, `arquivar`, `salvar-secao`, `salvar-licao`, `remover-secao`, `remover-licao` |

A API usa sessão autenticada e CSRF (não OAuth/MCP nesta fase). JSON limitado a 160 KB; não aceita nomes arbitrários de modelos ou comandos SQL. `editar` recebe metadados completos; a criação e alteração de conteúdo em rascunho enviam `versao_id` e `revisao` conforme o último GET, e `id` para alterar/remover conteúdo existente. Uploads usam os formulários multipart. Erros de autorização, identificadores inexistentes e validação são distintos (403, 404, 422). Visibilidade, políticas e conclusão são metadados; `avaliacao` bloqueia publicação até o motor de quizzes existir. A publicação não abre uma página pública nem autoriza inscrição automática.

## Testes e próximas fases

`tests/test_treinamentos_puro.py` valida conteúdo, URL, mídia, manifesto, papéis e compilação dos templates. `tests/test_treinamentos_pg.py` usa PostgreSQL de teste, verifica versão congelada, duplicação, revisão obsoleta, isolamento por empresa/usuário, módulos desligados, RLS/FK, ciclos, histórico e o fluxo HTTP com sessão, CSRF e Kanban mobile. Não usa dados reais. Para CI, executar a suíte integral conforme o repositório. Ainda não existe matrícula, progresso, emissão de certificados, turmas, avaliações, área pública ou envio de notificações. Fase 2 começa por inscrições e progresso vinculados à versão publicada, sem acessar rascunhos. Fases 3–6 seguem o plano aprovado.
