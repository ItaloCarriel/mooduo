# Padrões do Mooduo

Guia curto de como escrever código, telas e commits no Mooduo. Vale para código **novo** e para o que for
mexido; o que já existe é migrado aos poucos (sem renomear tabelas nem quebrar URLs). Decisões do Italo de
24/11/2026.

## 1. Fluxo de trabalho (obrigatório)

- **Nada direto em `main`.** Cada mudança nasce numa branch curta (`feat/…`, `fix/…`, `chore/…`) e entra por
  **Pull Request** no GitHub (`ItaloCarriel/mooduo`).
- **Sem trabalho acumulado sem commit.** Faça commits pequenos e frequentes; ao fim do dia a branch está
  empurrada (`git push -u origin <branch>`). Cópia de trabalho com dezenas de arquivos modificados por dias
  é o que mais gera conflito e perda de código.
- **Um assunto por PR.** Correção de bug, refatoração e mudança visual em PRs separados.
- **CI verde antes do merge.** O workflow `.github/workflows/ci.yml` roda `ruff check` (lint) e `pytest`
  com Postgres, em 4 grupos paralelos. Na PR roda só os testes afetados pelo diff
  (`scripts/ci_testes_afetados.py`; base comum como conftest, db, orm, seed ou migrações roda tudo); o push
  para o `main` roda a suíte inteira. Se o CI quebrar por algo fora do PR, registre no PR e abra uma issue.
- **Quando o CI passa a bloquear (decisão de 24/11/2026):** por enquanto o CI é só informativo, porque o
  `main` ainda tem falhas herdadas do WIP. Assim que o `main` passar inteiro (lint e testes), liga-se a
  proteção do branch `main` no GitHub exigindo os checks `lint` e `testes`. Não configurar antes disso.
- **Teste junto.** Toda correção de bug traz um teste que falharia sem a correção.
- **Migração nova = arquivo novo.** Nunca edite um `.sql` que já foi aplicado; crie o próximo número do
  módulo (`0012_…sql`). Migrações devem ser idempotentes (`IF NOT EXISTS`, `DROP … IF EXISTS`,
  `to_regclass`).
- **Fim de linha LF.** Configure `git config core.autocrlf input` no Windows.
- **Segredos fora do Git.** Senhas e chaves só no `.env` (veja `.env.example`); nunca em `seed.py`,
  testes ou docs.

### Mensagem de commit

Imperativo, em português, dizendo o porquê quando não for óbvio:
`fix(servicos): técnico sem papel cai para atendente fora do env`.

## 2. Código Python

- Python 3.12, FastAPI, psycopg 3, ORM próprio (`mooduo/orm`), Jinja2.
- **Lint:** `ruff check .` com `ruff.toml` (regras E/F/W, linha de até 120). Sem reformatação em massa:
  formate só o que você mexer.
- **Nomes:** termos do **domínio em pt-BR** (`ordem`, `cliente`, `faturar`, `situacao`); termos de
  **framework em inglês** (`router`, `request`, `model`, `view`, `env`, `create`, `search`). Não renomear
  tabelas/campos existentes.
- **Exceções:** nada de `except Exception: pass` silencioso. Ou trata algo específico, ou registra com
  `logger.exception` e explica com `# noqa: BLE001 — motivo`.
- **Banco:** sempre parâmetros (`%s`), nunca f-string com valor do usuário. Identificadores dinâmicos via
  `psycopg.sql.Identifier`.

## 3. Módulos (addons) e rotas

- Cada módulo vive em `mooduo/addons/mooduo_<nome>/` com `mooduo_module.yaml`, `models.py`, `views/`,
  `migrations/` e, quando tiver telas, **suas próprias rotas e templates**:
  - `mooduo/addons/mooduo_<nome>/web.py` com um `APIRouter`;
  - `mooduo/addons/mooduo_<nome>/templates/` para os HTML do módulo.
- `mooduo/web/app.py` fica só com o núcleo (login, menu, health, montagem dos routers). Tela nova **não**
  entra em `mooduo/web/`; tela existente é movida para o módulo quando for alterada (migração gradual).
- O site público é o módulo **`mooduo_website`**.

## 4. Multiempresa e segurança

- Toda tabela com `company_id` tem **RLS** (`ENABLE` + `FORCE`) com a política
  `company_id = ANY (mooduo_allowed_companies())`. Tabelas compartilháveis (`company_id` NULL = global)
  usam a variante de visibilidade. O teste `tests/test_rls_empresas.py` falha se uma tabela nova vier sem
  RLS.
- Acesso ao banco com empresa sempre dentro de `env_transaction` / `pooled_env`; conexão solta não vê
  dados de empresa.
- Rotas `/api/` exigem login (`load_context(request)`), salvo as públicas documentadas (health, site,
  links assinados).
- `MOODUO_SECRET_KEY` própria em produção (`MOODUO_AMBIENTE=producao` recusa a chave de exemplo). Trocar a
  chave: re-cifrar `core_company.cert_senha_enc` (a senha do certificado) com a chave nova antes de reiniciar.
- **CSRF** (`mooduo/web/csrf.py`): todo POST/PUT/PATCH/DELETE de quem está logado precisa do token da sessão,
  no cabeçalho `X-CSRF-Token` ou no campo `csrf_token`. O `/static/csrf.js` (carregado no `<head>`, sem
  `defer`) faz isso sozinho em fetch, XHR e formulários; em HTML gerado no servidor use `{{ csrf_campo() }}`.
  Página nova que não herda `base.html` precisa do `<meta name="csrf-token">` e do `csrf.js`. Rota nova
  pública, webhook ou API com token próprio entra em `ISENTOS_TOKEN`/`SEM_SESSAO` em `csrf.py`, com teste em
  `tests/test_csrf.py`. O campo `csrf_token` é tirado do corpo antes da rota: as rotas não o veem.
- Senhas do Postgres só no `.env`. Com o banco já criado, `POSTGRES_PASSWORD` não muda nada sozinha: troque
  com `ALTER ROLE` (postgres, mooduo_app, mooduo_cloud) junto com o `.env`.

## 5. Design (telas)

- **Visual oficial: a camada Apple** — `mooduo/web/static/tokens.css` (cores, espaços, raios, sombras) e
  `mooduo/web/static/apple.css` (componentes). O Brand Book (`docs/Mooduo_Design_System.md`) é referência
  secundária e deve seguir os tokens, não o contrário.
- **Fonte:** SF Pro no Mac/iPhone (fonte do sistema) e Inter nos demais, como já define a pilha em
  `tokens.css`.
- Use **variáveis dos tokens** (`var(--…)`), nunca cor/espaço fixo no HTML. Nada de `style=""` novo.
- Telas de cadastro seguem as views XML (form/list/kanban) do módulo; telas especiais reaproveitam os
  componentes da camada Apple.
- Mobile primeiro para telas de campo (técnico, garçom, PDV): alvos de toque ≥ 44 px.

## 6. Testes

- `pytest` com Postgres (local via pgserver ou `MOODUO_TEST_ADMIN_DATABASE_URL`).
- Teste não depende de serviço externo (SEFAZ, iFood, impressora); use dublês.
- Não importe `mooduo.web.app` no topo do arquivo de teste: importe dentro da fixture.
