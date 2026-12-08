# Mooduo

ERP + PDV híbrido (local-first + nuvem) e multi-empresa para varejo, restaurantes e prestadores de serviço.
A arquitetura completa está em [`docs/Mooduo_Arquitetura_Hibrida.md`](docs/Mooduo_Arquitetura_Hibrida.md).

> **Situação:** primeira fatia executável (v0.1.0): `mooduo_core` + `mooduo_sync` (lado do nó) + nuvem simulada.
> PDV, fiscal, restaurante e OS ainda são só manifestos ("Em breve" na tela de Módulos).

## Rodar no Windows (Docker Desktop)

Pré-requisito: [Docker Desktop](https://www.docker.com/products/docker-desktop/) instalado e aberto.

```powershell
cd C:\PROJETOS
git clone https://github.com/ItaloCarriel/mooduo.git
cd mooduo
copy .env.example .env        # opcional: tudo tem valor padrão
docker compose up --build
```

Quando aparecer `Uvicorn running on http://0.0.0.0:8080` (porta interna do container), abra:

| O quê | Endereço |
|---|---|
| **Mooduo (nó local)** | http://localhost:8080 |
| Nuvem simulada (eventos recebidos por empresa) | http://localhost:8090 |
| Saúde (JSON) | http://localhost:8080/health |
| PostgreSQL 16 (opcional, p/ DBeaver/pgAdmin) | `localhost:5433`, usuário `postgres`, senha `postgres` |

A porta do Mooduo no navegador é a de `MOODUO_PORT` no `.env` (padrão 8080, como no `.env.example` e no `docker-compose.yml`). Na máquina de execução compartilhada (`C:\PROJETOS\mooduo`) ela é 8180, definida por `MOODUO_PORT=8180` no `.env`. A porta 8069 **não** é usada de propósito, para não confundir com o Odoo.

**Logins de demonstração** (no desenvolvimento local a senha de ana, bruno e carla é `mooduo`; com `MOODUO_AMBIENTE=producao` o seed gera uma senha aleatória para eles, a menos que `MOODUO_DEMO_PASSWORD` esteja definida):

| Usuário | Empresas que acessa |
|---|---|
| `admin` | A, B e C (use o seletor no topo e "Ver todas") |
| `ana` | Empresa A · Empório Central (varejo) |
| `bruno` | Empresa B · Cantina da Praça (restaurante, filial da A) |
| `carla` | Empresa C · Oficina Técnica Norte (serviços) |

Parar: `Ctrl+C` e depois `docker compose down`. Zerar o banco e recriar a demonstração: `docker compose down -v`.

### Ver o "híbrido" funcionando

1. Cadastre um produto: o indicador no topo mostra **"1 registro aguardando envio"**.
2. Em até 20 s (ou clicando em **Sincronização → Enviar agora**) ele vai para a nuvem e o indicador volta a **"Tudo sincronizado"**. Confira em http://localhost:8090.
3. Simule a internet caindo: `docker compose stop cloud`. Continue cadastrando: tudo é salvo e o topo mostra **"Operando local"**.
4. `docker compose start cloud`: os registros pendentes são enviados sozinhos, sem duplicar.

### Logs de erro

Tudo fica salvo para revisar depois:

* **Arquivos** em `./logs` (montado em `/app/logs`), JSON-lines, rotação 10 MB × 10:
  `app.log` (INFO+, inclui cada requisição com o código), `errors.log` (ERROR com traceback completo),
  `cloud.log` / `cloud-errors.log` (stub de nuvem).
* **Banco**: tabela `mooduo_log_erro` (erros iguais somam ocorrências) — tela
  **Configurações › Técnico › Logs de erro** (só administradores), com filtros e "Marcar como corrigido".
* Erro inesperado mostra "Algo deu errado. Código: XXXX" — o código é o `request_id` da linha do log.
* Erros do navegador (JavaScript, promessas, `fetch` que falhou) chegam por `POST /api/log/client`.
* Senhas, tokens e segredos dos formulários aparecem como `***`.

Exportar os erros recentes:

```powershell
docker compose exec app python -m mooduo logs --since 6h            # texto
docker compose exec app python -m mooduo logs --since 6h --json     # JSON (só os novos)
docker compose exec app python -m mooduo logs --since 2026-11-17T08:00 --json --arquivos --todas
```

`--since` aceita `30m`, `6h`, `2d`, `1w` ou data/hora (sem fuso = fuso do servidor). Também há
`GET /api/log/erros?since=6h` (admin, JSON).

### Testes

```powershell
.\scripts\test.ps1            # roda o pytest dentro do container, contra o Postgres do compose
```

Linux/macOS/WSL: `make test` (ou `./scripts/test.sh`). Sem Docker: `pip install -r requirements-dev.txt pgserver` e `python -m pytest` (sobe um PostgreSQL embutido), ou defina `MOODUO_TEST_ADMIN_DATABASE_URL`.
Em qualquer caso defina o papel só de teste, `MOODUO_TEST_DB_USER` e `MOODUO_TEST_DB_PASSWORD` (veja `.env.example`): os testes recusam `mooduo_app`.

## O que já existe

| Item | Onde |
|---|---|
| Manifesto de módulo `mooduo_module.yaml`, dependência implícita do núcleo, ordem topológica determinística, ciclo/ausência detectados, `auto_install`, propagação de desinstalação | `mooduo/modules/manifest.py` |
| Ciclo de vida: estado por módulo (`mooduo_module_state`), migrações SQL versionadas por módulo (`mooduo_migration`) | `mooduo/modules/installer.py` |
| ORM próprio fino: `create_batch` (API primária), `create`, `write` com versão, `archive` (soft delete), `search` com **filtros tipados** (`Filter.eq/in_/ilike/and_/or_…`, strings recusadas), `_compute_display_name`, recordsets | `mooduo/orm/` |
| `clock.now()` com fuso (nunca `utcnow()`), HLC, **UUIDv7** gerado no nó | `mooduo/clock.py`, `mooduo/uuid7.py` |
| Empresas (CNPJ, matriz `parent_id`, grupo), usuários com empresas permitidas + empresa ativa | `mooduo_core` |
| Produto e Cliente com `company_id` nulo = **compartilhado** (`shared` gerado), compartilhamento seletivo (`core_compartilhamento`) | `mooduo_core` |
| Regras por empresa no **ORM** e no **PostgreSQL** (RLS `FORCE` lendo `mooduo.allowed_company_ids`, definido por transação) | `mooduo_core/migrations/0001_core.sql` |
| Outbox gravada **na mesma transação** do cadastro, com `idempotency_key`, `company_id`, `payload_sha256`, HLC | `mooduo_sync` |
| Relay idempotente (`FOR UPDATE SKIP LOCKED`, lotes por empresa, backoff exponencial quando sem internet) | `mooduo_sync/models.py` |
| Nuvem simulada: inbox com `ON CONFLICT DO NOTHING`, rejeição de `company_mismatch`, conferência de SHA-256, versão monotônica | `cloud_stub/app.py` |
| Interface pt-BR com a identidade do Brand Book | `mooduo/web/` |
| **Notas recebidas (DF-e)**: busca NF-e e CT-e na SEFAZ por NSU (ponteiro por empresa e serviço, sem duplicar), XML guardado no banco com RLS, docZip ilegível em quarentena, bloqueio 656 respeitado, certificado A1 (TLS mútuo) e manifestação do destinatário assinada. Tela em `/dfe`; `python -m mooduo dfe` para rodar por agendador | `mooduo/addons/mooduo_dfe/` |

### Por que esta stack

Python 3.12 + FastAPI + **psycopg 3** (sem SQLAlchemy): o documento pede um ORM próprio e fino sobre SQL, com os padrões do
Odoo 19 (lote, domínios tipados, regras de registro). Usar o psycopg direto deixa o SQL de RLS, `FOR UPDATE SKIP LOCKED` e
outbox explícito e testável. Jinja2 renderizado no servidor mantém a primeira fatia sem build de front-end. PostgreSQL 16.

### Segurança multi-empresa (duas barreiras)

1. O ORM aplica a regra de registro: transacionais exigem `company_id ∈ empresas permitidas`; cadastros aceitam
   global (`NULL`), da empresa ou compartilhado com ela.
2. O banco repete a regra com **RLS FORCE**. A aplicação conecta como `mooduo_app` (`NOSUPERUSER NOBYPASSRLS`, dono
   das tabelas), e cada transação faz `set_config('mooduo.allowed_company_ids', …, true)`. Mesmo um SQL escrito à mão
   não enxerga nem grava em outra empresa. Só o *bootstrap* usa o superusuário, para criar o papel e o banco.

## Interface

- Uma tarefa principal por tela, com botão primário grande (≥ 56 px).
- No máximo 5 campos por seção visível; o opcional fica em "Mais detalhes".
- Palavras simples: "3 registros aguardando envio", "Operando local", "Na nuvem".
- Avisos rápidos: verde para sucesso, vermelho com o que fazer em caso de erro, âmbar calmo quando estiver sem internet.
- Botões mostram "Salvando…" enquanto processam. Só ações destrutivas (Arquivar) pedem confirmação.
- O indicador de sincronização fica sempre visível no topo (cor, ponto e texto) e se atualiza a cada 10 s.
- As cores seguem o Brand Book: Verde Mooduo `#0B6B57`, Azul Nuvem `#2F5BD3`, Grafite e Papel. A tipografia é **Inter**
  (única fonte da interface, servida localmente em `mooduo_design/assets/fonts/`, licença OFL, funciona sem internet) e
  JetBrains Mono só para código e chaves fiscais. As variáveis `--mooduo-*` ficam em `mooduo_design/tokens/` (reserva em
  `mooduo/web/static/mooduo.css`). Valores em R$ e números usam algarismos tabulares.

## Estrutura

```
docker-compose.yml   Dockerfile   .env.example   Makefile   scripts/test.ps1
mooduo/
  orm/               fields, domain (Filter), env (empresa ativa/permitidas), model (create_batch…)
  modules/           manifest (dependências), installer (estado + migrações)
  addons/
    mooduo_core/     mooduo_module.yaml · migrations/0001_core.sql · models.py
    mooduo_sync/     mooduo_module.yaml · migrations/0001_sync.sql · models.py (outbox + relay)
    mooduo_fiscal_br, mooduo_financeiro, mooduo_pos_base, mooduo_pos_retail,
    mooduo_pos_restaurant, mooduo_service      (só manifestos — planejados)
  web/               app.py (FastAPI), templates/, static/
  seed.py            3 empresas, 4 usuários, produtos e clientes de demonstração
cloud_stub/          receptor de nuvem simulado (porta 8090)
tests/               pytest: manifestos, ORM, isolamento entre empresas, outbox, relay, telas
docs/                documento de arquitetura
```

## Ainda não feito (próximas fatias)

- PDV varejo/restaurante, fiscal (NFC-e/NF-e/NFS-e), financeiro e OS: só existem como manifestos.
- Listas de preço por empresa (`core_lista_preco_item`): hoje há um `preco_base` no produto.
- Lado nuvem → nó (inbox aplicada, cursor por stream, conflitos "nuvem vence" auditados).
- mTLS/assinatura Ed25519 entre nó e nuvem; verificação de assinatura de empresas por nó na nuvem.
- Migrações com `down` (rollback), desinstalação bloqueada por outbox pendente, criptografia em repouso e backup agendado.
- Edição de produto/cliente pela tela (a API do ORM já tem `write`).

## PDV varejo: fluxo do caixa

Módulos `mooduo_pos_base` (caixa, sessão, venda e pagamento) e `mooduo_pos_retail` (estoque do terminal, serviço e telas), em `/pdv`.

- **Abrir:** escolha o terminal e informe o fundo de troco. Um caixa aberto por terminal; quem entra opera o mesmo caixa.
- **Vender:** busque o produto (F2) e adicione. Produto por peso (kg, g, ton) aceita casas decimais; a leitura da balança entra no campo de leitura.
- **Descontos:** acima do limite da empresa (Configurações › PDV), precisa de grupo que pode autorizar desconto.
- **Finalizar (F4):** informe as formas. Os pagamentos somam o total; troco só em dinheiro. Crediário exige cliente e gera título a receber em aberto.
- **Suspender, retomar, descartar:** a venda em andamento fica na lista de suspensas do terminal.
- **Sangria e suprimento:** exigem motivo com pelo menos 3 caracteres.
- **Cancelar venda paga:** só quem tem a permissão de cancelar (grupo em PDV). Exige justificativa de 15 a 255 caracteres; estorna o estoque e os pagamentos e grava no log.
- **Fechar caixa:** conte cada forma. A diferença entre o sistema e o contado fica registrada na sessão.
- **Sem conexão:** em "Vender sem conexão" (ou quando a internet cai), o catálogo e as vendas ficam no navegador (IndexedDB). Ao voltar a conexão, as vendas são enviadas e não duplicam. Abrir e fechar o caixa, crediário, cancelamento e sangria pedem conexão.
