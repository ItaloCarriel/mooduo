# Mooduo — Documento de Arquitetura Híbrida (Local-First + Cloud, Multi-Company)

> **Versão:** 1.0 · **Data:** 17/11/2026 · **Status:** proposta para implementação
> **Escopo:** varejo em geral, prestadores de serviço e restaurantes (salão, balcão/retirada, delivery).
> **Fora de escopo:** farmácias, postos de combustível, indústria.
> **Referência de design:** padrões arquiteturais do Odoo 19 (branch `19.0` do repositório `odoo/odoo` e documentação `odoo.com/documentation/19.0`), recriados em stack própria. O Mooduo **não** reutiliza código do Odoo.

---

## Sumário

0. [Leitura rápida e decisões-chave](#0-leitura-rápida-e-decisões-chave)
1. [Correções às premissas do briefing](#1-correções-às-premissas-do-briefing)
2. [Visão geral da arquitetura](#2-visão-geral-da-arquitetura)
3. [Seção A — Mapa de Engenharia Reversa: Odoo 19 → Mooduo](#seção-a--mapa-de-engenharia-reversa-odoo-19--mooduo)
4. [Seção B — Arquitetura de Módulos](#seção-b--arquitetura-de-módulos-do-mooduo)
5. [Seção C — Modelo de Dados, Multi-Company e Sincronização](#seção-c--modelo-de-dados-com-multi-company-e-sincronização)
6. [Seção D — Fluxos Críticos Offline e Multi-Company](#seção-d--fluxos-críticos-com-operação-offline-e-multi-company)
7. [Seção E — Requisitos Não-Funcionais](#seção-e--requisitos-não-funcionais-postgresql--multi-company--híbrido)
8. [Seção F — Diretrizes para a IA/Time de Implementação](#seção-f--diretrizes-para-a-ia-de-implementação)
9. [Seção G — Riscos e Mitigações](#seção-g--riscos-específicos-e-mitigações)
10. [Checklist final: “híbrido de verdade com multi-company”](#checklist-final-híbrido-de-verdade-com-multi-company)
11. [Glossário](#glossário)
12. [Fontes](#fontes)

---

## 0. Leitura rápida e decisões-chave

| # | Decisão | Resumo |
|---|---------|--------|
| D1 | **Nó local = fonte de verdade operacional** | Cada instalação (loja, restaurante, base de prestador) roda PostgreSQL 15+ e o servidor Mooduo na LAN. Venda, mesa, OS, caixa e emissão fiscal em contingência funcionam sem internet. |
| D2 | **Nuvem = consolidação, gestão remota e cadastros mestres** | Relatórios multi-company, backup off-site, portal do contador, agendamento, catálogo mestre e transmissão fiscal assíncrona quando aplicável. A nuvem **nunca** é pré-requisito para operar. |
| D3 | **Empresa = estabelecimento fiscal (CNPJ de 14 dígitos)** | `company` modela o estabelecimento com IE/IM próprias; `parent_id` modela matriz/filiais e grupo econômico (equivalente às *branches* de `res.company` no Odoo 19). |
| D4 | **`company_id` transversal, com integridade no banco** | Obrigatório (`NOT NULL`) em toda entidade transacional; chaves estrangeiras **compostas** `(company_id, id)` impedem referência cruzada entre empresas (equivalente estrutural ao `check_company` do Odoo); **RLS do PostgreSQL** como segunda barreira atrás das *record rules* do ORM. |
| D5 | **Outbox transacional + relay HTTPS** | O evento é gravado na mesma transação do documento; um *relay* envia lotes para a nuvem via HTTPS/mTLS. Replicação lógica nativa do PostgreSQL **não** é exposta para a internet; ela é opcional apenas como mecanismo interno de captura (CDC) dentro do nó. |
| D6 | **UUIDv7 + chave de idempotência + HLC** | Todo documento tem UUID imutável gerado no nó; todo evento tem `event_id` (UUIDv7) e `idempotency_key` determinística; ordenação causal por *Hybrid Logical Clock*, não pelo relógio de parede. |
| D7 | **Conflitos determinísticos** | Cadastros: nuvem vence, com auditoria da versão local perdida. Transações: local vence; documentos fechados são imutáveis e só se corrigem por documento compensatório. |
| D8 | **Fiscal assinado localmente** | O nó possui o certificado A1 da empresa (cofre local criptografado) e assina NFC-e/NF-e localmente; NFC-e usa contingência offline `tpEmis=9`. NFS-e (padrão nacional) é enfileirada e transmitida quando houver conectividade, pois depende da Sefin Nacional para ser gerada. |

---

## 1. Correções às premissas do briefing

Pesquisa feita no código-fonte do branch `19.0` e na documentação oficial 19.0 em 17/11/2026. Os pontos abaixo ajustam afirmações do briefing; o restante do documento já considera as correções.

| # | Premissa do briefing | O que foi verificado | Impacto no Mooduo |
|---|----------------------|----------------------|-------------------|
| C1 | "PostgreSQL 15+, conforme baseline do Odoo 19" | O baseline do Odoo 19 é **PostgreSQL 13**: `MIN_PG_VERSION = 13` em `odoo/release.py`, e a documentação de instalação diz "Changed in version 19: Minimum requirement updated from PostgreSQL 12 to PostgreSQL 13". A versão 15+ só é citada para a extensão `pgvector` (recursos de IA). | Mantemos **PostgreSQL 15+**, mas por **decisão própria** do Mooduo: `MERGE` (upsert idempotente na inbox), replicação lógica com filtro de linhas/colunas por publicação (útil para CDC por `company_id`), `UNIQUE NULLS NOT DISTINCT` e melhorias de RLS/performance. |
| C2 | "`l10n_br_sale` é módulo comunitário" | No repositório oficial (Community, LGPL-3) o módulo se chama **`l10n_br_sales`** (autor "Odoo S.A.", `depends: ['l10n_br', 'sale']`, `auto_install: True`). Na Community 19.0 existem só `l10n_br`, `l10n_br_sales` e `l10n_br_website_sale`. Um `l10n_br_sale` (singular) existe no ecossistema da comunidade (OCA `l10n-brazil`), que é outro projeto. | O padrão extraído é o mesmo: **módulo-ponte** fino entre "vendas" e "fiscal BR". No Mooduo isso vira `mooduo_fiscal_br` + pontes `auto_install` (ver Seção B). |
| C3 | "Odoo 19 tem NF-e, NFS-e, CFOP, NCM e Avalara" | Correto, mas a emissão eletrônica e o cálculo ficam em módulos **Enterprise** (`l10n_br_avatax`, `l10n_br_edi`, `l10n_br_edi_pos`, `l10n_br_edi_sale`…) e **dependem do Avalara via IAP** (créditos por operação; "calcular impostos e emitir uma nota na mesma transação de PDV consome dois créditos"). A NFS-e só é emitida com impostos calculados pelo Avalara. | O fiscal do Odoo depende de **API em nuvem** para calcular e emitir, o que não serve para local-first. O Mooduo tem **motor tributário local** (tabelas versionadas distribuídas pela nuvem) e **assinatura local**; um provedor externo é opcional e ligado por adaptador. |
| C4 | "Cálculo de IBS/CBS" como algo do Odoo 19 | A página 19.0 da localização Brasil **não menciona IBS/CBS** (consulta de 17/11/2026). Pela documentação, o tratamento estaria a cargo do Avalara. | IBS/CBS é requisito **nativo** do Mooduo: grupo `IBSCBS` por item (CST, `cClassTrib`, alíquotas UF/município/CBS), conforme NT 2025.002-RTC (ver §B, `mooduo_fiscal_br`). |
| C5 | "Offline do Odoo 19 limitado ao POS, não cobre a retaguarda" | Em parte. O POS 19 guarda pedidos no **IndexedDB** do navegador (`data_service.js`, conjuntos `pendingOrder.create/write/delete` em `pos_store.js`) e sincroniza com deduplicação por `uuid` (`pos.order._process_order` busca o pedido existente pelo `uuid`). Porém o Odoo é **um único servidor**: numa instalação on-premise na LAN, a retaguarda também funciona sem internet. O que **não existe** é (a) sincronização nativa entre servidores (loja ↔ nuvem) e (b) fiscal BR offline, porque depende do Avalara. | O diferencial real do Mooduo é **multi-nó com sincronização assíncrona** + **fiscal offline** + **retaguarda operacional no nó** (estoque, caixa, OS, compras básicas). |
| C6 | Convenções "do Odoo 19" (`model_create_multi`, `_compute_display_name`, `<list>`, domínios) | São convenções **vigentes** no 19, mas foram introduzidas antes: `name_get()` foi descontinuado no 16.4/17; `<tree>` virou `<list>` no 18.0; a API `odoo.Domain` surgiu no 18.1 (changelog do ORM). No 19, `Domain` está em `odoo/orm/domains.py`, com `Domain.AND/OR` e `optimize()`. | Sem impacto no desenho; só a atribuição de versão foi corrigida. |
| C7 | "Transações inter-company" | O recurso está documentado no 19.0 (Multi-company → Inter-company transactions), mas as regras automáticas que espelham documentos são **Enterprise** (não estão no repositório Community). | O Mooduo implementa inter-company como **módulo próprio** (`mooduo_intercompany`) orientado a eventos. |
| C8 | "PostgreSQL 15+ com replicação lógica **para outbox**" | Replicação lógica nativa exige conexão PostgreSQL↔PostgreSQL, acopla schemas e não faz autorização por empresa/tenant na nuvem. | Outbox **em tabela** + relay HTTPS (D5). Replicação lógica/`pgoutput` só como CDC **dentro** do nó (opcional). |
| C9 | Ordem de implementação (fiscal_br **depois** de pos_retail/restaurant/service) | Conflita com o próprio briefing: `mooduo_pos_retail` depende de `mooduo_fiscal_br`, e o fluxo D1 exige NFC-e em contingência. | Ordem ajustada: o **núcleo fiscal** (motor tributário + NFC-e) vem antes do PDV; a NFS-e entra junto com `mooduo_service` (Seção F). |
| C10 | NFC-e "validada depois sem invalidar o documento" | Pelo Manual de Contingência NFC-e (MOC, Anexo IV), a nota `tpEmis=9` é válida a partir da emissão/impressão do DANFE, mas **deve** ser transmitida até o **fim do primeiro dia útil subsequente** (algumas UFs, como PE, fixam 24 h), mantendo a mesma chave de acesso. Se a SEFAZ rejeitar, é preciso corrigir e regularizar; não há "validade automática". | Fila fiscal com SLA e alarmes por prazo legal (Seção D/G). |

---

## 2. Visão geral da arquitetura

### 2.1 Topologia

```mermaid
flowchart LR
  subgraph LOJA["Nó local (por instalação) — LAN"]
    T1[PDV / Terminal Web-PWA] -->|HTTP LAN| S[Servidor Mooduo local]
    T2[KDS / Tablet garçom] --> S
    T3[Retaguarda local] --> S
    S --> PG[(PostgreSQL 15+ local<br/>schema completo, RLS)]
    S --> V[Cofre local<br/>certificados A1 / CSC]
    PG --> OB[[sync_outbox]]
    R[Relay de sincronização] --> OB
    S --> FQ[[Fila fiscal<br/>NFC-e/NF-e/NFS-e]]
  end

  subgraph CLOUD["Nuvem Mooduo (multi-tenant)"]
    GW[API Gateway mTLS<br/>autenticação por nó] --> ING[Ingestão de eventos<br/>idempotente]
    ING --> CPG[(PostgreSQL cloud<br/>por tenant/grupo)]
    CPG --> REP[Consolidação e relatórios<br/>multi-company]
    MDM[Cadastros mestres<br/>catálogo, preços, tabelas fiscais] --> DIST[Distribuição para nós<br/>filtrada por company_id]
    AG[Agendamento / Portal / Contador] --> CPG
    BK[(Backup off-site)]
  end

  R <-->|HTTPS + mTLS<br/>lotes de eventos| GW
  DIST -->|eventos inbound| R
  FQ -->|SEFAZ / Sefin Nacional<br/>quando online| GOV[(Fisco)]
```

### 2.2 O que é local × o que é nuvem

| Capacidade | Local (nó) | Nuvem | Observação |
|---|---|---|---|
| Venda varejo, NFC-e (normal e contingência) | **Sim (fonte de verdade)** | Recebe cópia + XML | Nunca depende da nuvem |
| Mesa/comanda/KDS/divisão de conta | **Sim** | Recebe consolidado | — |
| Delivery próprio e integrações com marketplaces | Pedido entra no nó | Recebe webhooks e repassa ao nó | O webhook do marketplace exige internet; sem ela o restaurante opera por telefone/balcão |
| Ordem de serviço (execução, apontamento, fechamento) | **Sim** | Agendamento, portal do cliente | OS criada na nuvem desce para o nó da empresa prestadora |
| NFS-e padrão nacional | Gera DPS e enfileira | — | A NFS-e é gerada pela Sefin Nacional, então exige conexão no momento da transmissão |
| Caixa (abertura, sangria, suprimento, fechamento) | **Sim** | Consolidação | — |
| Estoque (movimentos, inventário) | **Sim** | Visão consolidada multi-loja | — |
| Contas a pagar/receber | Sim (operacional) | Sim (gestão, conciliação bancária via API) | Conciliação bancária e boletos/PIX cobrança preferem a nuvem |
| Cadastro de produtos/preços | Edição permitida (com conflito) | **Mestre** | Nuvem vence |
| Relatórios multi-company | Relatórios do nó | **Sim** | — |
| Acesso do contador, SPED/obrigações | — | **Sim** | Gerados a partir dos eventos consolidados |
| Backup | `pg_dump` + WAL local | Cópia off-site | Retenções independentes |

### 2.3 Camadas internas (iguais no nó e na nuvem)

| Camada | Responsabilidade | Padrão Odoo 19 de referência |
|---|---|---|
| Registro de módulos | Descobrir manifestos, resolver grafo, instalar/atualizar/remover | `odoo/modules/module.py`, `module_graph.py`, `loading.py`, `migration.py` |
| ORM | Modelos declarativos, campos, computados, domínios tipados, criação em lote, regras de acesso | `odoo/orm/models.py`, `fields*.py`, `domains.py`, `decorators.py` |
| Segurança | ACL por modelo + *record rules* por empresa + RLS no banco | `ir.model.access`, `ir.rule` (`odoo/addons/base/models/ir_rule.py`) |
| Domínio (casos de uso) | Serviços puros e testáveis sem rede | — (decisão Mooduo) |
| Sincronização | Outbox/inbox, envelopes, conflitos | Inspirado no `uuid` + `sync_from_ui` do POS |
| UI | Views declarativas (lista, formulário, kanban, PDV) | `<list>`, `<form>`, arquitetura OWL do POS |

### 2.4 Stack sugerida (não obrigatória, exceto PostgreSQL)

| Componente | Sugestão | Motivo |
|---|---|---|
| Banco | PostgreSQL 15+ (local e nuvem) | Obrigatório pelo briefing |
| Servidor | Python 3.12+ (FastAPI/Starlette) **ou** TypeScript (Node 22) | ORM próprio fino sobre SQL; tipagem forte de domínios |
| Front PDV | PWA (TypeScript) servida pelo nó local; IndexedDB como *buffer* de terminal | Funciona sem o nó por curtos períodos (nível 2 de degradação) |
| Empacotamento do nó | Appliance (mini-PC) ou Docker Compose; atualização por imagens assinadas | Reduz manutenção (Risco G4) |
| Fila/relay | Worker no próprio servidor; `SELECT … FOR UPDATE SKIP LOCKED` | Sem broker extra no nó |
| Nuvem | PostgreSQL gerenciado + workers de ingestão + armazenamento de objetos (XML fiscal) | Custo controlado (Risco G5) |

---

## Seção A — Mapa de Engenharia Reversa: Odoo 19 → Mooduo

### A.1 Tabela-mestra

| # | Padrão Odoo 19 | Fonte (código/doc 19.0) | Decisão Mooduo | Justificativa |
|---|---|---|---|---|
| A1 | Manifesto de módulo (`__manifest__.py`) com `name`, `version`, `depends`, `data`, `demo`, `assets`, `auto_install`, `countries`, `external_dependencies`, `pre_init_hook`/`post_init_hook`/`uninstall_hook`, `license` | `odoo/modules/module.py` (`_DEFAULT_MANIFEST`, `MANIFEST_NAMES`) | `mooduo_module.yaml` declarativo e validado por JSON Schema, com campos equivalentes e mais `runtime` (local/cloud/both), `sync` (entidades e direção) e `multi_company` | Reaproveitar a modularidade; tornar explícito **onde** o módulo roda e **o que** sincroniza |
| A2 | Dependência implícita de `base`: se `depends` vier vazio, o loader força `['base']` | `module.py` (trecho "prevent the hack `'depends': []` except 'base' module") | Todo módulo depende implicitamente de `mooduo_core` | Núcleo único de ORM/segurança |
| A3 | `auto_install` como booleano **ou** subconjunto de dependências que, quando instaladas, disparam a instalação | `module.py` ("auto_install triggers must be dependencies") | `auto_install: [mooduo_pos_retail, mooduo_fiscal_br]` em módulos-ponte | Padrão dos módulos-ponte (`l10n_br_sales` usa `auto_install: True`; `pos_self_order` usa `auto_install: ['pos_restaurant']`) |
| A4 | Grafo de dependências com profundidade/fase e ordem de carga | `odoo/modules/module_graph.py` (`ModuleGraph`, `ModuleNode.depth/phase`) | Ordenação topológica determinística (desempate por nome) e detecção de ciclos na validação de CI | Instalação reprodutível em todos os nós |
| A5 | Estados de módulo `uninstalled → to install → installed → to upgrade → to remove` | `module_graph.py` (`STATES`) | Mesma máquina de estados, persistida em `mooduo_module_state` por nó | Upgrades auditáveis |
| A6 | Desinstalar propaga para dependentes (`button_uninstall` marca `self + downstream_dependencies()` como `to remove`) | `odoo/addons/base/models/ir_module.py` | Idem, com **bloqueio** se houver eventos de sync pendentes dos modelos do módulo | Não perder dados não sincronizados |
| A7 | Scripts de migração `pre-`/`post-`/`end-` por versão, pasta especial `0.0.0` | `odoo/modules/migration.py` | `migrations/<versão>/{pre,post,end}_*.sql|py` + **rollback obrigatório** (`down`) | Requisito de atualização com rollback (Seção E) |
| A8 | `@api.model_create_multi`: `create()` recebe lista de dicionários | `odoo/orm/decorators.py` (`model_create_multi`) | `Model.create_batch(rows: list[dict])` como API **primária**; `create(row)` é açúcar sintático | Performance em lote (importação de catálogo, ingestão de eventos) |
| A9 | `_compute_display_name()` (o `name_get()` foi descontinuado) + `_rec_names_search` | `odoo/orm/models.py` (`_compute_display_name`, `_rec_names_search`) | Campo computado `display_name` declarado no modelo + `search_fields` | Nome de exibição consistente e pesquisável offline |
| A10 | Domínios como estruturas: classe `Domain` com `AND/OR/NOT`, `optimize()` | `odoo/orm/domains.py` (`class Domain`, `DomainAnd`, `DomainOr`) | `Filter` tipado (AST) serializável em JSON; **proibido** domínio em string avaliada | Segurança (sem `eval`), regras de acesso compiláveis para SQL **e** para filtros de sincronização |
| A11 | `<list>` como view de lista | Views 18+/19 | `ListView` declarativa (YAML/TS) | Convenção de UI |
| A12 | `fields.Datetime.now()` / `context_timestamp()` | `odoo/orm/fields_temporal.py` | `Clock` injetável (`clock.now()` em UTC, `timestamptz`) + **HLC** para eventos | Testabilidade e ordenação causal entre nós |
| A13 | `company_id` + `_check_company_auto` + campos `check_company=True` validando coerência entre registros relacionados | `odoo/orm/models.py` (`_check_company_auto`, `_check_company`, `_check_company_domain`) | **FKs compostas** `(company_id, id)` no PostgreSQL + validação no ORM | Integridade garantida pelo banco, inclusive em ingestão de eventos |
| A14 | Registro compartilhado = `company_id` vazio; domínio padrão `('company_id', 'in', companies + [False])` | `_check_company_domain` em `models.py` | Cadastros com `company_id NULL` = compartilhado globalmente; `shared` é coluna gerada; compartilhamento **seletivo** por tabela de acesso | Atende o "compartilhamento seletivo" que o Odoo resolve por regra |
| A15 | Campos dependentes de empresa (`company_dependent=True`), guardados como **jsonb** indexado pelo id da empresa | `odoo/orm/fields.py` ("stored on the model table as jsonb dict with the company id as the key") | Tabelas explícitas `produto_empresa` e `lista_preco_item.company_id` | Sincronização por linha e RLS por empresa ficam triviais (jsonb misturaria empresas numa linha) |
| A16 | *Record rules* (`ir.rule`): globais combinadas com AND, de grupo combinadas com OR; contexto expõe `company_ids` (empresas ativas) | `odoo/addons/base/models/ir_rule.py` (`_compute_domain`, `_get_failing`, `company_ids`) | `RecordRule` em YAML com `Filter` tipado, mesma semântica AND/OR, compilada para SQL **e** espelhada em **políticas RLS** | Defesa em profundidade: um bug no ORM não vaza dados de outra empresa |
| A17 | Seletor de empresas: `allowed_company_ids` no contexto; `env.company` (ativa) × `env.companies` (permitidas) | `ir_rule.py` (`_compute_domain_keys` → `allowed_company_ids`) | Sessão com `active_company_id` + `allowed_company_ids`, propagados ao PostgreSQL via `SET LOCAL mooduo.allowed_company_ids` | Seletor na UI e isolamento no banco |
| A18 | Hierarquia de empresas (`parent_id`, `child_ids` "Branches", `_parent_store`) | `odoo/addons/base/models/res_company.py` | `company.parent_id` + `company_group`; matriz/filiais com CNPJ raiz comum | Modelo fiscal brasileiro (estabelecimento = CNPJ completo) |
| A19 | Inter-company: uma empresa compra/vende de outra na mesma base; documentos-espelho gerados | Doc 19.0 Multi-company → Inter-company transactions | `mooduo_intercompany`: evento `venda.confirmada` com cliente = outra empresa gera `compra` espelhada (e vice-versa) | Desacoplado por eventos; funciona entre nós diferentes |
| A20 | POS offline: pedidos no IndexedDB, filas `pendingOrder.{create,write,delete}`, sync com deduplicação por `uuid` (inclusive nas linhas) | `point_of_sale/static/src/app/services/{data_service,pos_store}.js`; `point_of_sale/models/pos_order.py` (`_process_order`) | Generalizado para **todos** os módulos operacionais: UUID gerado no cliente, *upsert* idempotente por UUID no nó e na nuvem | Mesma ideia, aplicada em dois níveis (terminal→nó e nó→nuvem) |
| A21 | Presets de PDV (salão/retirada/delivery) com lista de preços, posição fiscal, identificação exigida, horários | `point_of_sale/models/pos_preset.py` | `modalidade_atendimento` com `lista_preco_id`, `perfil_fiscal_id`, `exige_identificacao`, `agenda` | Comportamento por modalidade |
| A22 | Restaurante como módulo que estende o POS (`pos_restaurant` depende de `point_of_sale`); self-order/kiosk estende o restaurante | `pos_restaurant/__manifest__.py`, `pos_self_order/__manifest__.py` | `mooduo_pos_restaurant` estende um núcleo `mooduo_pos_base`; `mooduo_self_order` estende o restaurante | Reuso do núcleo do PDV |
| A23 | Localização em camadas: `l10n_br` (plano de contas, impostos, tipos de documento, CPF/CNPJ) → pontes (`l10n_br_sales`) → EDI (Enterprise) | `addons/l10n_br/__manifest__.py`, `addons/l10n_br_sales/__manifest__.py`, doc Brasil 19.0 | `mooduo_fiscal_br` (dados + motor) → pontes `auto_install` (`mooduo_fiscal_br_pos`, `mooduo_fiscal_br_service`) | Fiscal separado dos módulos de venda |
| A24 | Constraints e índices declarados como atributos do modelo (`models.Constraint`, `models.Index`, `UniqueIndex`) | `odoo/orm/table_objects.py` | `constraints:` e `indexes:` no schema do modelo, gerando DDL e migrações | Banco como guardião das invariantes |
| A25 | Offline do Odoo restrito ao terminal; retaguarda e fiscal BR dependem do servidor/Avalara | Ver C5 e C3 | Offline em **todos** os módulos operacionais do nó; fiscal com assinatura local | Requisito híbrido |

### A.2 Como o padrão de módulos é recriado

**Ciclo de vida (equivalente a `loading.py` + `migration.py`):**

```mermaid
stateDiagram-v2
  [*] --> uninstalled
  uninstalled --> to_install: instalar
  to_install --> installed: pre_init → DDL → dados → post_init
  installed --> to_upgrade: nova versão
  to_upgrade --> installed: pre-migração → DDL → post → end (com snapshot)
  to_upgrade --> installed: falha → rollback para snapshot
  installed --> to_remove: desinstalar (propaga para dependentes)
  to_remove --> uninstalled: guarda: outbox vazia para os modelos do módulo
```

Regras de carga:

1. Ler todos os `mooduo_module.yaml`, validar contra o JSON Schema e checar `runtime` contra o papel do processo (`node` ou `cloud`).
2. Montar o grafo; abortar se houver ciclo ou dependência ausente.
3. Ordenar topologicamente (profundidade e depois nome, como `ModuleNode.depth` + `order_name`).
4. Para cada módulo em `to_install`/`to_upgrade`: executar `pre`, aplicar DDL gerada pelo ORM, carregar `data`, executar `post`; depois que todos terminarem, executar `end`.
5. Registrar `schema_version` por módulo **e** `sync_contract_version` (o que vale no envelope de evento).
6. A nuvem só aceita eventos de um nó cujo `sync_contract_version` seja compatível (janela N-1..N).

### A.3 Exemplo de `mooduo_module.yaml`

```yaml
# mooduo_pos_restaurant/mooduo_module.yaml
name: mooduo_pos_restaurant
display_name: "PDV Restaurante"
version: "1.3.0"            # semver do módulo
mooduo_api: ">=1.0,<2.0"    # compatibilidade com o core
license: "Proprietary"
author: "Mooduo"
category: "Vendas/PDV"
summary: "Mesas, comandas, divisão de conta, KDS e modalidades salão/retirada/delivery"
application: true
countries: [br]

runtime: node_first          # node_only | cloud_only | node_first | both
essential_for: [restaurante]

depends:
  - mooduo_core
  - mooduo_pos_base
  - mooduo_fiscal_br
  - mooduo_financeiro
optional_depends:
  - mooduo_estoque           # baixa de insumos por ficha técnica
auto_install: false

external_dependencies:
  python: [escpos]
  system: []

models:
  - models/mesa.yaml
  - models/comanda.yaml
  - models/comanda_item.yaml
  - models/divisao_conta.yaml
views:
  - views/mesa_list.yaml     # ListView (equivalente a <list>)
  - views/planta_salao.yaml
security:
  acl: security/acl.yaml
  record_rules: security/record_rules.yaml
data:
  - data/modalidades_padrao.yaml
demo:
  - demo/salao_exemplo.yaml

multi_company:
  transactional_models: [rest.comanda, rest.comanda_item, rest.divisao_conta]
  shared_models_allowed: [rest.modificador]   # pode ter company_id NULL
  company_field: company_id

sync:
  contract_version: 2
  publish:                       # eventos que o nó emite
    - rest.comanda.aberta@v1
    - rest.comanda.item_lancado@v1
    - rest.comanda.fechada@v2
    - rest.comanda.cancelada@v1
  subscribe:                     # eventos que o nó consome da nuvem
    - cad.modificador.atualizado@v1
    - rest.planta_salao.publicada@v1
  conflict_policy:
    rest.comanda: local_wins
    rest.modificador: cloud_wins_audited

hooks:
  pre_init: hooks.pre_init
  post_init: hooks.post_init
  uninstall: hooks.uninstall     # recusa se houver outbox pendente

migrations: migrations/          # migrations/1.3.0/{pre,post,end,down}_*.py
```

**JSON Schema (resumo)** dos campos obrigatórios: `name`, `version`, `license`, `author`, `runtime`, `depends`, `sync.contract_version` (se o módulo declara modelos sincronizáveis), `multi_company.transactional_models` (pode ser vazio).

### A.4 Recriação conceitual do ORM

```python
# Exemplo ilustrativo do ORM Mooduo (Python) — não é código Odoo
class Comanda(Model):
    _name = "rest.comanda"
    _company_scoped = True             # company_id NOT NULL + record rule padrão
    _check_company_auto = True         # valida FKs relacionadas (e FK composta no banco)
    _sync = SyncSpec(policy="local_wins", publish=True)
    _search_fields = ["numero", "mesa_id.nome"]

    id          = fields.UUID(primary=True, default=uuid7)
    company_id  = fields.Many2one("core.company", required=True, index=True)
    mesa_id     = fields.Many2one("rest.mesa", check_company=True)
    numero      = fields.Char(required=True)
    estado      = fields.Selection(["aberta", "fechada", "cancelada"], default="aberta")
    aberta_em   = fields.Timestamp(default=lambda self: self.env.clock.now())

    constraints = [
        Constraint.unique("company_id", "numero", where=Filter.eq("estado", "aberta")),
    ]

    @computed(depends=["numero", "mesa_id.nome"])
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"Comanda {r.numero} — {r.mesa_id.nome or 'Balcão'}"

    @model_create_batch
    def create_batch(self, rows: list[dict]):
        for row in rows:
            row.setdefault("company_id", self.env.company.id)
        return super().create_batch(rows)

# Filtros tipados (equivalente à classe Domain):
abertas = env["rest.comanda"].search(
    Filter.and_(Filter.eq("estado", "aberta"),
                Filter.in_("company_id", env.allowed_company_ids))
)
```

---

## Seção B — Arquitetura de Módulos do Mooduo

### B.1 Grafo de dependências

```mermaid
flowchart BT
  core[mooduo_core]
  sync[mooduo_sync] --> core
  fiscal[mooduo_fiscal_br] --> core
  est[mooduo_estoque] --> core
  fin[mooduo_financeiro] --> core
  pay[mooduo_pagamentos] --> fin
  posb[mooduo_pos_base] --> fin
  posb --> fiscal
  hw[mooduo_hardware] --> core
  posr[mooduo_pos_retail] --> posb
  posr --> est
  rest[mooduo_pos_restaurant] --> posb
  kds[mooduo_kds] --> rest
  dlv[mooduo_delivery] --> rest
  self[mooduo_self_order] --> rest
  svc[mooduo_service] --> fin
  svc --> fiscal
  comp[mooduo_compras] --> est
  comp --> fin
  ic[mooduo_intercompany] --> fin
  rel[mooduo_relatorios] --> core
  cloud[mooduo_cloud_consolidacao] --> sync
  cont[mooduo_portal_contador] --> cloud
  ops[mooduo_ops_agent] --> core
  fbp[mooduo_fiscal_br_pos ‹ponte›] --> fiscal
  fbp --> posb
  fbs[mooduo_fiscal_br_service ‹ponte›] --> fiscal
  fbs --> svc
```

> Todo módulo depende implicitamente de `mooduo_core`. `mooduo_sync` é **instalado sempre** no nó e na nuvem (é `essential`), mas os módulos de negócio **não** dependem dele em código: publicam eventos pela API de outbox do core. Assim o domínio fica testável sem sincronização (Seção F).

### B.2 Matriz resumo

| Módulo | Runtime | Essencial | Depende de | Modelos transacionais (company_id NOT NULL) | Cadastros compartilháveis |
|---|---|---|---|---|---|
| mooduo_core | Local + Cloud | Sim | — | — | `core.parceiro`, `core.produto`, `core.uom` |
| mooduo_sync | Local + Cloud | Sim | core | `sync_outbox`, `sync_inbox` | — |
| mooduo_fiscal_br | Local + Cloud | Sim | core | `fis.documento`, `fis.evento` | tabelas NCM/CEST/CFOP/cClassTrib (globais) |
| mooduo_estoque | Local-first | Sim (varejo) | core | `est.movimento`, `est.inventario` | `est.local` (não) |
| mooduo_financeiro | Local + Cloud | Sim | core | `fin.movimento_caixa`, `fin.sessao_caixa`, `fin.titulo` | `fin.forma_pagamento` (sim) |
| mooduo_pagamentos | Local-first | Não | financeiro | `pag.transacao` | — |
| mooduo_pos_base | Local-first | Sim (PDV) | financeiro, fiscal_br | `pos.venda`, `pos.venda_item`, `pos.pagamento` | `pos.modalidade` |
| mooduo_pos_retail | Local-first | Sim (varejo) | pos_base, estoque | (estende `pos.venda`) | — |
| mooduo_pos_restaurant | Local-first | Sim (restaurante) | pos_base | `rest.comanda`, `rest.comanda_item`, `rest.divisao_conta` | `rest.modificador` |
| mooduo_kds | Local-only | Não | pos_restaurant | `kds.ticket` | — |
| mooduo_delivery | Híbrido | Não | pos_restaurant | `dlv.pedido_externo` | — |
| mooduo_self_order | Híbrido | Não | pos_restaurant | (usa `rest.comanda`) | — |
| mooduo_service | Híbrido | Sim (serviços) | financeiro, fiscal_br | `svc.ordem_servico`, `svc.apontamento`, `svc.agendamento` | `svc.servico_catalogo` |
| mooduo_compras | Local + Cloud | Não | estoque, financeiro | `cmp.pedido_compra`, `cmp.recebimento` | — |
| mooduo_intercompany | Local + Cloud | Não | financeiro | `ic.vinculo` | — |
| mooduo_hardware | Local-only | Não | core | — | — |
| mooduo_relatorios | Local + Cloud | Sim | core | — (materializações) | — |
| mooduo_cloud_consolidacao | Cloud-only | Sim (nuvem) | sync | `cld.no_registro`, `cld.snapshot` | — |
| mooduo_portal_contador | Cloud-only | Não | cloud_consolidacao | — | — |
| mooduo_ops_agent | Local-only | Sim (nó) | core | `ops.backup_log` | — |
| mooduo_fiscal_br_pos (ponte) | Local-first | auto | fiscal_br, pos_base | — | — |
| mooduo_fiscal_br_service (ponte) | Híbrido | auto | fiscal_br, service | — | — |

### B.3 Especificação por módulo

### mooduo_core (Local + Cloud)
- **Responsabilidade**: registro de módulos, ORM (modelos, campos, computados, `create_batch`, `Filter` tipado, `Clock`), segurança (usuários, grupos, ACL, *record rules*, RLS), modelo multi-company (`core.company`, `core.company_group`), cadastros fundamentais (parceiro = cliente/fornecedor, produto, unidade de medida), API de outbox (`env.outbox.emit(...)`), auditoria (`core.audit_log`).
- **Multi-company**: `company_id` obrigatório em entidades transacionais; compartilhamento de cadastros por `company_id NULL` (global) ou por `core.compartilhamento` (subconjunto de empresas); `shared` é coluna gerada (`company_id IS NULL`), mantida para compatibilidade com o briefing.
- **Local**: PostgreSQL local com schema completo dos módulos instalados; RLS ativa.
- **Cloud**: mesma base de código; API de consolidação; schema por tenant (grupo econômico).
- **Dependências**: nenhuma.
- **Essencial**: Sim.
- **Manifesto (campos-chave)**: `runtime: both`, `sync.publish: [cad.parceiro.*, cad.produto.*]`, `conflict_policy: cloud_wins_audited` para cadastros.

### mooduo_sync (Híbrido)
- **Responsabilidade**: relay da outbox, recepção de inbox, idempotência, ordenação HLC, resolução de conflitos, monitor de conectividade, *backpressure*, painel de saúde de sync por empresa, re-sincronização por *snapshot*.
- **Multi-company**: cada nó tem uma **assinatura de empresas** (`node_company`); a nuvem só entrega eventos dessas empresas (mais cadastros globais) e rejeita eventos de empresas fora dela.
- **Local**: relay (outbox → nuvem) e aplicador (inbox → tabelas).
- **Cloud**: ingestão idempotente, roteamento por empresa, distribuição de cadastros mestres.
- **Dependências**: mooduo_core.
- **Essencial**: Sim.

### mooduo_fiscal_br (Local + Cloud)
- **Responsabilidade**: dados fiscais (NCM, CEST, CFOP, CST/CSOSN, `cClassTrib`, regime tributário/CRT, IE/IM, município IBGE); **motor tributário local** (ICMS, ICMS-ST, FCP, PIS/COFINS, ISS, IPI quando aplicável, **IBS/CBS/IS** pela NT 2025.002-RTC); emissão **NF-e (55)** e **NFC-e (65)** com assinatura local, contingência NFC-e `tpEmis=9` e NF-e (SVC-AN/SVC-RS/EPEC conforme UF); **NFS-e padrão nacional** (DPS → Sefin Nacional via API); eventos (cancelamento, cancelamento por substituição de NFC-e, carta de correção, inutilização); armazenamento de XML.
- **Multi-company**: certificado A1, CSC (id/token), séries, IE/IM, regime e credenciamento **por empresa (estabelecimento)**; numeração fiscal com sequência por `(company_id, modelo, série)`.
- **Local**: motor, assinatura, fila fiscal, DANFE/DANFE NFC-e; tabelas fiscais versionadas recebidas da nuvem.
- **Cloud**: curadoria/versionamento das tabelas tributárias, distribuição; repositório de XML; obrigações acessórias (SPED etc.) no portal do contador.
- **Dependências**: mooduo_core.
- **Essencial**: Sim.
- **Notas de conformidade**:
  - NFC-e offline: `tpEmis=9`, `dhCont` + `xJust`, mesma chave de acesso na transmissão posterior, DANFE com "EMITIDA EM CONTINGÊNCIA", QR Code no modo **offline** (na versão 2: dia da emissão, valor total e `DigestValue` da assinatura em hexadecimal, além do hash com o CSC). O Manual DANFE NFC-e/QR Code 6.0 traz o leiaute da versão 3; o gerador deve suportar a versão exigida pela UF. Transmitir até o fim do primeiro dia útil subsequente (ou o prazo da UF).
  - NFS-e: desde 01/01/2026 todo município deve permitir a emissão no **padrão nacional** ou compartilhar suas notas com o ADN (LC 214/2025, art. 62). Optantes do Simples Nacional devem usar o Emissor Nacional (web/API) a partir da competência 11/2026, segundo a Resolução CGSN nº 191/2026 citada em fonte secundária (confirmar com o contador). Não há contingência offline equivalente à NFC-e: a DPS é montada e assinada localmente e transmitida quando houver rede; a consulta `GET/HEAD /dps/{id}` garante idempotência (descobrir se a DPS já virou NFS-e).
  - IBS/CBS: 2026 é ano-teste (CBS 0,9%, IBS UF 0,1%, IBS municipal 0%; LC 214/2025). Pelas fontes consultadas, o regime normal (CRT 3) já tem obrigação legal de preencher o grupo `IBSCBS`, mas a rejeição 1115 em produção está marcada como "implementação futura". O Simples Nacional entra a partir de 2027. **O motor deve sempre preencher o grupo para o CRT 3**, sem depender da rejeição.

### mooduo_estoque (Local-first)
- **Responsabilidade**: locais, movimentos (entrada, saída, transferência, ajuste), inventário, custo médio por empresa, lotes/validade (varejo alimentar), ficha técnica/baixa de insumos (restaurante).
- **Multi-company**: `est.local` pertence a uma empresa; movimento sempre com `company_id` do local; transferência entre empresas **não** é movimento interno, e sim operação inter-company com nota (via `mooduo_intercompany`).
- **Modo**: 100% local; saldo consolidado na nuvem por projeção de eventos.
- **Conflito**: movimentos são *append-only* (local vence); o saldo é derivado, nunca sincronizado como valor absoluto.
- **Dependências**: mooduo_core.
- **Essencial**: Sim (varejo); opcional (serviços/restaurante).

### mooduo_financeiro (Local + Cloud)
- **Responsabilidade**: sessões de caixa (abertura, suprimento, sangria, fechamento cego), movimentos de caixa, formas de pagamento, títulos a receber/pagar, plano de contas gerencial, conciliação.
- **Multi-company**: caixa e títulos por empresa; formas de pagamento podem ser compartilhadas (cadastro), mas a conta de destino é por empresa.
- **Local**: caixa e baixa de títulos no PDV/OS.
- **Cloud**: conciliação bancária (extratos/Open Finance), cobrança (boleto/PIX cobrança), DRE consolidada.
- **Dependências**: mooduo_core.
- **Essencial**: Sim.

### mooduo_pagamentos (Local-first)
- **Responsabilidade**: TEF/POS integrado, PIX dinâmico (QR) e estático, *voucher*; adaptadores de adquirentes.
- **Multi-company**: credenciais de adquirente e chave PIX por empresa.
- **Modo**: TEF funciona na LAN com o PIN pad; PIX dinâmico exige internet. **Offline**: PIX estático com conferência posterior, cartão em modo de contingência do adquirente (se houver) ou dinheiro.
- **Dependências**: mooduo_financeiro.
- **Essencial**: Não.

### mooduo_pos_base (Local-first)
- **Responsabilidade**: núcleo de PDV comum (carrinho, preços, descontos, modalidades, pagamentos, sessão), PWA com *buffer* IndexedDB no terminal.
- **Multi-company**: cada terminal (`pos.terminal`) pertence a uma empresa; a venda herda `company_id` do terminal e não pode ser alterada.
- **Modo**: 100% local.
- **Dependências**: mooduo_financeiro, mooduo_fiscal_br.
- **Essencial**: Sim (para varejo/restaurante).

### mooduo_pos_retail (Local-first)
- **Responsabilidade**: PDV para varejo (leitura de código de barras, balança, trocas/devoluções, vale-troca, identificação de consumidor CPF/CNPJ na nota).
- **Multi-company**: vendas segregadas por `company_id`; catálogo pode ser compartilhado entre empresas da mesma rede; preços por empresa.
- **Modo**: 100% local; sincronização assíncrona.
- **Dependências**: mooduo_pos_base (→ mooduo_core, mooduo_fiscal_br, mooduo_financeiro), mooduo_estoque.
- **Essencial**: Sim (varejo).

### mooduo_pos_restaurant (Local-first)
- **Responsabilidade**: planta do salão, mesas, comandas, transferência/junção de mesas, divisão de conta (por item, igualitária, por valor), taxa de serviço, cursos/tempos, modalidades salão/retirada/delivery.
- **Multi-company**: mesas e comandas vinculadas à empresa do estabelecimento; planta do salão por empresa.
- **Modo**: 100% local.
- **Dependências**: mooduo_pos_base (→ core, fiscal_br, financeiro); opcional mooduo_estoque.
- **Essencial**: Sim (restaurantes).

### mooduo_kds (Local-only)
- **Responsabilidade**: telas de produção por praça, roteamento por categoria, impressão de produção.
- **Multi-company**: por empresa (cozinha compartilhada entre empresas = configuração explícita de roteamento).
- **Dependências**: mooduo_pos_restaurant. **Essencial**: Não.

### mooduo_delivery (Híbrido)
- **Responsabilidade**: pedidos de delivery próprio (telefone/balcão) e de marketplaces via adaptadores; entregadores; taxa por bairro/raio.
- **Multi-company**: loja do marketplace mapeada para uma empresa; o pedido entra com `company_id` dessa empresa.
- **Modo**: webhook recebido na nuvem e entregue ao nó pela inbox; delivery próprio funciona offline.
- **Dependências**: mooduo_pos_restaurant. **Essencial**: Não.

### mooduo_self_order (Híbrido)
- **Responsabilidade**: totem (na LAN, funciona offline) e cardápio por QR no celular do cliente (exige internet do cliente até a nuvem/nó publicado).
- **Multi-company**: QR/totem carrega `company_id` assinado.
- **Dependências**: mooduo_pos_restaurant. **Essencial**: Não.

### mooduo_service (Híbrido)
- **Responsabilidade**: ordens de serviço, checklists, apontamento de horas/timesheet, peças, agendamento, portal do cliente, faturamento (NFS-e e, quando houver peças, NF-e/NFC-e).
- **Multi-company**: OS vinculada à empresa prestadora; agendamento pode consolidar várias empresas na nuvem; inter-company quando o tomador é outra empresa da instância.
- **Modo**: execução local; agendamento e portal na nuvem.
- **Dependências**: mooduo_core, mooduo_financeiro, mooduo_fiscal_br (a NFS-e entra pela ponte `mooduo_fiscal_br_service`).
- **Essencial**: Sim (serviços).

### mooduo_compras (Local + Cloud)
- **Responsabilidade**: pedido de compra, recebimento com conferência, importação de XML de NF-e de entrada (manifestação do destinatário na nuvem), sugestão de compra.
- **Multi-company**: pedido e recebimento por empresa; compra centralizada na nuvem pode gerar pedidos por empresa.
- **Dependências**: mooduo_estoque, mooduo_financeiro. **Essencial**: Não.

### mooduo_intercompany (Local + Cloud)
- **Responsabilidade**: espelhar documentos entre empresas da mesma instância (venda↔compra, OS↔despesa de serviço), com vínculo `ic.vinculo` e regras por par de empresas.
- **Multi-company**: requer que as duas empresas estejam no mesmo tenant; o espelho é criado **no nó da empresa destino** (ou na nuvem, se ela não tiver nó).
- **Dependências**: mooduo_financeiro (opcional: compras, service). **Essencial**: Não.

### mooduo_hardware (Local-only)
- **Responsabilidade**: impressoras ESC/POS, gaveta, balança, leitor, PIN pad (driver), impressão de DANFE NFC-e e de produção.
- **Dependências**: mooduo_core. **Essencial**: Não.

### mooduo_relatorios (Local + Cloud)
- **Responsabilidade**: relatórios operacionais do nó (fechamento de caixa, vendas do dia, X/Z gerencial) e analíticos na nuvem (multi-company, por grupo).
- **Multi-company**: relatório respeita `allowed_company_ids`; consolidação por `company_group` só para perfis autorizados.
- **Dependências**: mooduo_core. **Essencial**: Sim.

### mooduo_cloud_consolidacao (Cloud-only)
- **Responsabilidade**: registro de nós, chaves mTLS, assinatura de empresas por nó, projeções consolidadas, snapshots para *bootstrap* de nó novo, painel de saúde.
- **Dependências**: mooduo_sync. **Essencial**: Sim (na nuvem).

### mooduo_portal_contador (Cloud-only)
- **Responsabilidade**: acesso do contador por empresa, download de XML, livros, exportações SPED/EFD, conferência de IBS/CBS.
- **Multi-company**: o contador recebe grants por empresa (não por grupo).
- **Dependências**: mooduo_cloud_consolidacao. **Essencial**: Não.

### mooduo_ops_agent (Local-only)
- **Responsabilidade**: backup (`pg_dump` + arquivamento de WAL), atualização blue-green, telemetria, verificação de disco/relógio (NTP), rotação de certificados mTLS.
- **Dependências**: mooduo_core. **Essencial**: Sim (no nó).

### Pontes fiscais (auto_install)
- `mooduo_fiscal_br_pos`: `depends: [mooduo_fiscal_br, mooduo_pos_base]`, `auto_install: [mooduo_fiscal_br, mooduo_pos_base]` — liga a venda à NFC-e/NF-e.
- `mooduo_fiscal_br_service`: `depends: [mooduo_fiscal_br, mooduo_service]`, `auto_install: true` — liga a OS à DPS/NFS-e.
- Mesmo padrão do `l10n_br_sales` (ponte `auto_install` entre `l10n_br` e `sale`).

---

## Seção C — Modelo de Dados com Multi-Company e Sincronização

### C.1 Convenções comuns a todas as entidades sincronizáveis

| Campo | Tipo | Regra |
|---|---|---|
| `id` | `uuid` (UUIDv7, gerado no nó/terminal) | Imutável; chave primária global. Nunca é reatribuído pela nuvem |
| `company_id` | `uuid` FK → `core_company` | `NOT NULL` em transacionais; nullable em cadastros (NULL = global) |
| `shared` | `boolean GENERATED ALWAYS AS (company_id IS NULL) STORED` | Só em cadastros; compartilhamento seletivo via `core_compartilhamento` |
| `origin_node_id` | `uuid` | Nó que criou o registro |
| `version` | `bigint` | Incrementado a cada alteração local (controle otimista) |
| `hlc` | `text` (`<ms_epoch>-<contador>-<node>`) | *Hybrid Logical Clock* da última alteração; ordena eventos entre nós |
| `sync_status` | `enum(pending, synced, conflict, rejected)` | Estado em relação à nuvem |
| `local_created_at` / `local_updated_at` | `timestamptz` | Relógio do nó (informativo) |
| `cloud_synced_at` | `timestamptz NULL` | Momento do ACK da nuvem |
| `cloud_version` | `bigint NULL` | Última versão aceita pela nuvem (cadastros) |
| `deleted_at` | `timestamptz NULL` | *Soft delete* (tombstone) em cadastros; transacionais nunca são apagados |

**Regras de conflito por classe de entidade:**

| Classe | Exemplos | Política | Mecânica |
|---|---|---|---|
| Transação operacional | Venda, Comanda, OS, MovimentoCaixa, Movimento de estoque | **Local vence** | Só o nó "dono" (`origin_node_id`) escreve. A nuvem aceita a versão mais alta (`version`) e nunca edita. Depois de `fechada/autorizada`, o registro é imutável; correções só por documento compensatório (estorno, devolução, cancelamento fiscal) |
| Cadastro mestre | Produto, Cliente, Lista de preços, Serviço | **Nuvem vence (auditado)** | Edição local gera evento `*.alterado_local`; se a nuvem tiver `cloud_version` maior e campos divergentes, a versão da nuvem prevalece e a local vai para `sync_conflict` com diff completo e notificação |
| Cadastro com autoria local permitida | Cliente criado no PDV | **Merge por campo** (nuvem vence em conflito real) | Campos vazios na nuvem são preenchidos pelo nó; campo alterado nos dois lados → nuvem vence + auditoria |
| Configuração de empresa | Certificado, CSC, séries | **Nuvem é dona** (exceto contadores de numeração) | Numeração fiscal é **sempre local** (sequência por nó/série) |
| Saldos derivados | Estoque, saldo de caixa | **Não sincroniza valor**, sincroniza movimentos | Projeção recalculada nos dois lados |

### C.2 Company e hierarquia

```markdown
### Company (mooduo_core) — `core_company`
- `id`: UUID
- `parent_id`: FK → Company (matriz) nullable
- `group_id`: FK → CompanyGroup (grupo econômico / tenant)
- `cnpj`: char(14) único — estabelecimento (CNPJ completo)
- `cnpj_raiz`: char(8) gerado
- `razao_social`, `nome_fantasia`
- `ie`, `im`, `uf`, `municipio_ibge`
- `crt`: enum(1 SN, 2 SN excesso, 3 normal, 4 MEI)
- `ativo`: bool
- `shared`: n/a (a própria empresa)
- `sync`: cloud é dona; desce para os nós assinantes
- **Conflito**: nuvem vence
```

| Tabela de apoio | Finalidade |
|---|---|
| `core_company_group` | Tenant/grupo econômico; isolamento físico na nuvem (schema ou banco por grupo) |
| `core_user_company` | Empresas permitidas por usuário (`allowed_company_ids`) + empresa padrão |
| `sync_node` / `sync_node_company` | Nós registrados e empresas que cada nó opera (assinatura) |
| `core_compartilhamento` | `(model, record_id, company_id)` — compartilhamento seletivo de cadastro com subconjunto de empresas |

### C.3 Entidades críticas

```markdown
### Venda (mooduo_pos_base, estendida por pos_retail / pos_restaurant) — `pos_venda`
- `id`: UUID
- `company_id`: FK → Company (obrigatório, herdado do terminal, imutável)
- `terminal_id`: FK → (company_id, id) Terminal  — FK composta
- `sessao_caixa_id`: FK → (company_id, id) SessaoCaixa
- `cliente_id`: FK → Parceiro (global ou compartilhado com a empresa)
- `modalidade`: enum(balcao, salao, retirada, delivery)
- `estado`: enum(rascunho, paga, faturada, cancelada, devolvida)
- `total_bruto`, `desconto`, `total_liquido`: numeric(14,2)
- `documento_fiscal_id`: FK → (company_id, id) DocumentoFiscal nullable
- `shared`: false
- `sync_status`: enum(pending, synced, conflict, rejected)
- `local_created_at`: timestamptz
- `cloud_synced_at`: timestamptz nullable
- `origin_node_id`, `version`, `hlc`
- **Eventos**: `pos.venda.paga@v1`, `pos.venda.cancelada@v1`, `pos.venda.devolvida@v1`
- **Conflito**: local vence (transação operacional); imutável após `paga`
```

```markdown
### Comanda (mooduo_pos_restaurant) — `rest_comanda`
- `id`: UUID
- `company_id`: FK → Company (obrigatório = empresa do salão/mesa)
- `mesa_id`: FK → (company_id, id) Mesa nullable (balcão/delivery)
- `numero`: texto (único por empresa entre comandas abertas)
- `modalidade`: enum(salao, retirada, delivery)
- `estado`: enum(aberta, em_fechamento, fechada, cancelada)
- `garcom_id`, `pessoas`, `taxa_servico_pct`
- Itens: `rest_comanda_item` (`id` UUID, `company_id`, `comanda_id` FK composta, `produto_id`, `qtd`, `preco`, `modificadores` jsonb, `enviado_cozinha_em`, `cancelado_motivo`)
- Divisões: `rest_divisao_conta` (`id`, `company_id`, `comanda_id`, `tipo` enum(item, igual, valor), `venda_id` gerada por parte)
- `shared`: false
- `sync_status`, `local_created_at`, `cloud_synced_at`, `origin_node_id`, `version`, `hlc`
- **Eventos**: `rest.comanda.aberta@v1`, `rest.comanda.item_lancado@v1`, `rest.comanda.fechada@v2` (inclui as vendas geradas por divisão)
- **Conflito**: local vence; a comanda só existe em um nó (o do salão)
```

```markdown
### OrdemServico (mooduo_service) — `svc_ordem_servico`
- `id`: UUID (pode nascer na nuvem pelo agendamento ou no nó)
- `company_id`: FK → Company prestadora (obrigatório)
- `tomador_id`: FK → Parceiro
- `tomador_company_id`: FK → Company nullable (preenchido quando o tomador é empresa da mesma instância → inter-company)
- `owner_node_id`: nó dono da execução (definido no despacho)
- `estado`: enum(agendada, despachada, em_execucao, concluida, faturada, cancelada)
- `agendada_para`: tstzrange
- Apontamentos: `svc_apontamento` (`id`, `company_id`, `os_id`, `tecnico_id`, `inicio`, `fim`, `horas`)
- Itens: serviços (código LC 116 / NBS) e peças
- `dps_id` / `documento_fiscal_id`: FK composta nullable
- `shared`: false
- `sync_status`, `local_created_at`, `cloud_synced_at`, `version`, `hlc`
- **Conflito**: **transferência de posse** — enquanto `agendada`, a nuvem é dona (pode reagendar); no `despachada`, a posse passa ao `owner_node_id` e vale "local vence". Reagendamento na nuvem depois do despacho vira *solicitação* que o nó aceita ou recusa
```

```markdown
### MovimentoCaixa (mooduo_financeiro) — `fin_movimento_caixa`
- `id`: UUID
- `company_id`: FK → Company (obrigatório)
- `sessao_caixa_id`: FK → (company_id, id) SessaoCaixa
- `tipo`: enum(abertura, venda, suprimento, sangria, estorno, fechamento)
- `forma_pagamento_id`: FK → FormaPagamento (cadastro compartilhável)
- `valor`: numeric(14,2) (sinal pelo tipo)
- `origem_model`, `origem_id`: documento de origem (venda, OS, título)
- `shared`: false
- `sync_status`, `local_created_at`, `cloud_synced_at`, `version`, `hlc`
- **Conflito**: local vence; **append-only** (estorno = novo movimento)
```

```markdown
### Produto (mooduo_core) — `core_produto` + `core_produto_empresa`
- `id`: UUID
- `company_id`: FK → Company **nullable** (NULL = catálogo global do grupo)
- `shared`: gerado (`company_id IS NULL`); compartilhamento seletivo via `core_compartilhamento`
- `sku`, `gtin`, `nome`, `uom_id`, `ncm`, `cest`, `origem_mercadoria`, `cclasstrib_padrao`
- Por empresa (`core_produto_empresa`, PK `(produto_id, company_id)`): `ativo`, `custo_medio`, `perfil_fiscal_id`, `estoque_minimo`
- `sync_status`, `local_updated_at`, `cloud_synced_at`, `cloud_version`, `deleted_at`
- **Conflito**: nuvem vence com auditoria (dados mestres); `core_produto_empresa.custo_medio` é derivado no nó (não sincroniza de volta como verdade)
```

```markdown
### ListaPreco / ItemPreco (mooduo_core) — `core_lista_preco`, `core_lista_preco_item`
- `core_lista_preco.company_id`: nullable (lista global) — `shared` gerado
- `core_lista_preco_item.company_id`: **NOT NULL** (preço sempre de uma empresa)
- `produto_id`, `preco`, `vigencia` tstzrange, `modalidade` nullable
- Unicidade: `(company_id, lista_id, produto_id, modalidade, vigencia)` sem sobreposição (`EXCLUDE USING gist`)
- **Conflito**: nuvem vence; edição local de preço só por perfil "gerente de loja" e vira solicitação auditada
```

```markdown
### Cliente / Parceiro (mooduo_core) — `core_parceiro`
- `id`: UUID
- `company_id`: nullable (padrão: NULL → compartilhado no grupo)
- `shared`: gerado
- `cpf_cnpj` (único por grupo quando preenchido), `nome`, `email`, `telefone`, endereço com `municipio_ibge`
- `consentimento_lgpd` (jsonb com base legal e data)
- `sync_status`, `cloud_version`, `local_updated_at`, `cloud_synced_at`, `deleted_at`
- **Conflito**: merge por campo; em conflito real a nuvem vence + auditoria. Duplicidade por CPF/CNPJ criada offline em dois nós → a nuvem funde (`merge_into`) e emite `cad.parceiro.fundido@v1`, e os nós remapeiam as referências
```

### C.4 DDL de referência (PostgreSQL 15+)

```sql
-- =========================================================
-- 0. Extensões e tipos
-- =========================================================
CREATE EXTENSION IF NOT EXISTS pgcrypto;      -- digest(), gen_random_uuid() (fallback)
CREATE EXTENSION IF NOT EXISTS btree_gist;    -- EXCLUDE em vigências de preço

CREATE TYPE sync_status AS ENUM ('pending','synced','conflict','rejected');

-- UUIDv7 é gerado na aplicação (PG 15 não tem uuidv7() nativo; o PG 18 tem).

-- =========================================================
-- 1. Empresas, nós e contexto de sessão
-- =========================================================
CREATE TABLE core_company_group (
  id            uuid PRIMARY KEY,
  nome          text NOT NULL
);

CREATE TABLE core_company (
  id            uuid PRIMARY KEY,
  group_id      uuid NOT NULL REFERENCES core_company_group(id),
  parent_id     uuid REFERENCES core_company(id),
  cnpj          char(14) NOT NULL UNIQUE,
  cnpj_raiz     char(8) GENERATED ALWAYS AS (substr(cnpj,1,8)) STORED,
  razao_social  text NOT NULL,
  uf            char(2) NOT NULL,
  municipio_ibge char(7) NOT NULL,
  crt           smallint NOT NULL CHECK (crt IN (1,2,3,4)),
  ativo         boolean NOT NULL DEFAULT true
);

CREATE TABLE sync_node (
  id            uuid PRIMARY KEY,
  group_id      uuid NOT NULL REFERENCES core_company_group(id),
  nome          text NOT NULL,
  cert_fingerprint text NOT NULL,             -- mTLS
  contract_version int NOT NULL
);

CREATE TABLE sync_node_company (
  node_id       uuid REFERENCES sync_node(id),
  company_id    uuid REFERENCES core_company(id),
  PRIMARY KEY (node_id, company_id)
);

-- Helper: empresas permitidas na transação corrente (definidas pelo ORM via SET LOCAL)
CREATE OR REPLACE FUNCTION mooduo_allowed_companies() RETURNS uuid[]
LANGUAGE sql STABLE AS $$
  SELECT coalesce(nullif(current_setting('mooduo.allowed_company_ids', true), ''), '{}')::uuid[]
$$;

-- =========================================================
-- 2. Exemplo de transacional com FK composta (equivalente ao check_company)
-- =========================================================
CREATE TABLE fin_sessao_caixa (
  id            uuid NOT NULL,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  terminal_id   uuid NOT NULL,
  aberta_em     timestamptz NOT NULL,
  fechada_em    timestamptz,
  PRIMARY KEY (id),
  UNIQUE (company_id, id)                    -- alvo das FKs compostas
);

CREATE TABLE pos_venda (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  sessao_caixa_id    uuid NOT NULL,
  cliente_id         uuid,
  modalidade         text NOT NULL CHECK (modalidade IN ('balcao','salao','retirada','delivery')),
  estado             text NOT NULL,
  total_liquido      numeric(14,2) NOT NULL,
  origin_node_id     uuid NOT NULL,
  version            bigint NOT NULL DEFAULT 1,
  hlc                text NOT NULL,
  sync_status        sync_status NOT NULL DEFAULT 'pending',
  local_created_at   timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at    timestamptz,
  UNIQUE (company_id, id),
  -- impossível apontar para sessão de outra empresa:
  FOREIGN KEY (company_id, sessao_caixa_id) REFERENCES fin_sessao_caixa(company_id, id)
);
CREATE INDEX ON pos_venda (company_id, local_created_at);
CREATE INDEX ON pos_venda (sync_status) WHERE sync_status <> 'synced';

-- Imutabilidade após pagamento (local vence, mas nem o local edita documento fechado)
CREATE OR REPLACE FUNCTION pos_venda_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.estado IN ('paga','faturada','cancelada','devolvida')
     AND (NEW.total_liquido, NEW.company_id) IS DISTINCT FROM (OLD.total_liquido, OLD.company_id) THEN
    RAISE EXCEPTION 'Venda % está fechada; use documento compensatório', OLD.id;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_pos_venda_imutavel BEFORE UPDATE ON pos_venda
  FOR EACH ROW EXECUTE FUNCTION pos_venda_imutavel();

-- =========================================================
-- 3. Cadastro compartilhável
-- =========================================================
CREATE TABLE core_produto (
  id            uuid PRIMARY KEY,
  company_id    uuid REFERENCES core_company(id),          -- NULL = global no grupo
  shared        boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  sku           text NOT NULL,
  nome          text NOT NULL,
  ncm           char(8),
  cloud_version bigint,
  version       bigint NOT NULL DEFAULT 1,
  hlc           text NOT NULL,
  sync_status   sync_status NOT NULL DEFAULT 'synced',
  deleted_at    timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, sku)              -- PG 15+
);

CREATE TABLE core_compartilhamento (
  model         text NOT NULL,
  record_id     uuid NOT NULL,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  PRIMARY KEY (model, record_id, company_id)
);

CREATE TABLE core_lista_preco_item (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  lista_id      uuid NOT NULL,
  produto_id    uuid NOT NULL REFERENCES core_produto(id),
  modalidade    text,
  preco         numeric(14,4) NOT NULL,
  vigencia      tstzrange NOT NULL,
  EXCLUDE USING gist (company_id WITH =, lista_id WITH =, produto_id WITH =,
                      (coalesce(modalidade,'*')) WITH =, vigencia WITH &&)
);

-- =========================================================
-- 4. Row-Level Security por empresa (segunda barreira)
-- =========================================================
ALTER TABLE pos_venda ENABLE ROW LEVEL SECURITY;
ALTER TABLE pos_venda FORCE ROW LEVEL SECURITY;           -- vale também para o dono da tabela
CREATE POLICY pos_venda_company ON pos_venda
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

ALTER TABLE core_produto ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_produto FORCE ROW LEVEL SECURITY;
CREATE POLICY core_produto_visibilidade ON core_produto
  USING (
    company_id IS NULL                                        -- global
    OR company_id = ANY (mooduo_allowed_companies())
    OR EXISTS (SELECT 1 FROM core_compartilhamento c
               WHERE c.model = 'core.produto' AND c.record_id = core_produto.id
                 AND c.company_id = ANY (mooduo_allowed_companies()))
  );

-- O aplicador da inbox e o relay usam um papel dedicado (sem BYPASSRLS),
-- e fazem SET LOCAL mooduo.allowed_company_ids = <empresas assinadas pelo nó>.
-- Só o papel de migração tem BYPASSRLS.

-- =========================================================
-- 5. Outbox (nó) — gravada na MESMA transação do documento
-- =========================================================
CREATE TABLE sync_outbox (
  seq             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, -- ordem local
  event_id        uuid NOT NULL UNIQUE,                            -- UUIDv7
  idempotency_key text NOT NULL UNIQUE,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  event_type      text NOT NULL,             -- ex.: 'pos.venda.paga'
  schema_version  int  NOT NULL,
  aggregate_type  text NOT NULL,             -- ex.: 'pos.venda'
  aggregate_id    uuid NOT NULL,
  aggregate_version bigint NOT NULL,
  hlc             text NOT NULL,
  payload         jsonb NOT NULL,
  payload_sha256  bytea NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  status          text NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','sending','acked','rejected','dead')),
  attempts        int NOT NULL DEFAULT 0,
  next_attempt_at timestamptz NOT NULL DEFAULT now(),
  last_error      text,
  acked_at        timestamptz
);
CREATE INDEX sync_outbox_pending ON sync_outbox (next_attempt_at, seq) WHERE status = 'pending';
CREATE INDEX sync_outbox_company ON sync_outbox (company_id, seq);

-- Relay: pega um lote sem bloquear o PDV
-- SELECT * FROM sync_outbox
--  WHERE status='pending' AND next_attempt_at <= now()
--  ORDER BY seq LIMIT 500 FOR UPDATE SKIP LOCKED;

-- Ordem por agregado: o relay não envia a versão N+1 de um agregado
-- antes de receber ACK da versão N (garantido por aggregate_version).

-- =========================================================
-- 6. Inbox (nó e nuvem) — deduplicação na entrada
-- =========================================================
CREATE TABLE sync_inbox (
  event_id        uuid PRIMARY KEY,
  idempotency_key text NOT NULL UNIQUE,
  source_node_id  uuid,                      -- NULL = nuvem
  company_id      uuid,                      -- NULL só para cadastro global
  event_type      text NOT NULL,
  schema_version  int NOT NULL,
  aggregate_id    uuid NOT NULL,
  aggregate_version bigint NOT NULL,
  hlc             text NOT NULL,
  payload         jsonb NOT NULL,
  received_at     timestamptz NOT NULL DEFAULT now(),
  applied_at      timestamptz,
  status          text NOT NULL DEFAULT 'received'
                  CHECK (status IN ('received','applied','skipped_stale','conflict','error')),
  error           text
);

-- Recebimento idempotente (reenvio do mesmo evento não duplica):
-- INSERT INTO sync_inbox (...) VALUES (...)
--   ON CONFLICT (event_id) DO NOTHING
--   RETURNING event_id;   -- sem linha retornada = duplicata → responder ACK de novo

-- =========================================================
-- 7. Idempotência de efeitos e posição por agregado (nuvem)
-- =========================================================
CREATE TABLE sync_aggregate_state (
  company_id      uuid NOT NULL,
  aggregate_type  text NOT NULL,
  aggregate_id    uuid NOT NULL,
  last_version    bigint NOT NULL,
  last_event_id   uuid NOT NULL,
  owner_node_id   uuid,
  PRIMARY KEY (aggregate_type, aggregate_id)
);

CREATE TABLE sync_side_effect (               -- efeitos externos (e-mail, webhook, SEFAZ)
  idempotency_key text PRIMARY KEY,           -- ex.: 'nfce:'||chave_acesso||':autorizar'
  company_id      uuid NOT NULL,
  status          text NOT NULL,
  result          jsonb,
  created_at      timestamptz NOT NULL DEFAULT now()
);

-- Aplicação de evento transacional na nuvem ("local vence", versão monotônica):
-- MERGE INTO pos_venda v
-- USING (SELECT ... FROM jsonb_populate_record(NULL::pos_venda, $payload)) e
--    ON v.id = e.id
-- WHEN MATCHED AND e.version > v.version AND v.company_id = e.company_id THEN UPDATE SET ...
-- WHEN NOT MATCHED THEN INSERT ...;
-- (company_id divergente para o mesmo id ⇒ evento rejeitado e alarme de segurança)

-- =========================================================
-- 8. Conflitos e auditoria
-- =========================================================
CREATE TABLE sync_conflict (
  id              uuid PRIMARY KEY,
  company_id      uuid,
  model           text NOT NULL,
  record_id       uuid NOT NULL,
  local_version   bigint,
  cloud_version   bigint,
  local_payload   jsonb NOT NULL,
  cloud_payload   jsonb NOT NULL,
  diff            jsonb NOT NULL,
  policy_applied  text NOT NULL,             -- 'cloud_wins_audited' | 'field_merge'
  resolved_at     timestamptz,
  resolved_by     uuid
);

-- Cursor de download (nó ← nuvem), por fluxo
CREATE TABLE sync_cursor (
  stream          text PRIMARY KEY,          -- ex.: 'cadastros', 'company:<uuid>'
  last_cloud_seq  bigint NOT NULL DEFAULT 0,
  updated_at      timestamptz NOT NULL DEFAULT now()
);
```

**Por que isso garante idempotência:**

| Camada | Mecanismo |
|---|---|
| Terminal → nó | O terminal gera o UUID da venda/comanda; o nó faz *upsert* por `id` (padrão `uuid` do POS Odoo) |
| Nó (gravação) | Documento + linha na outbox na mesma transação ⇒ não existe documento sem evento nem evento sem documento |
| Nó → nuvem | `event_id` único na inbox da nuvem (`ON CONFLICT DO NOTHING`); ACK repetido para duplicatas |
| Aplicação | `aggregate_version` monotônica: versão ≤ última ⇒ `skipped_stale` |
| Efeitos externos | `sync_side_effect.idempotency_key` (ex.: autorizar NFC-e com a mesma chave; consultar antes de reenviar) |
| Nuvem → nó | `cloud_seq` monotônico por fluxo + `event_id` na inbox local |

### C.5 Envelope de evento (contrato versionado)

```json
{
  "$schema": "https://schemas.mooduo.com.br/sync/envelope/v1.json",
  "envelope_version": 1,
  "event_id": "01936b2e-7c4a-7d10-9a3e-5f2c1e0b9a11",
  "idempotency_key": "pos.venda:0193...a1:v3",
  "event_type": "pos.venda.paga",
  "schema_version": 1,
  "company_id": "0192f0aa-1111-7c00-8000-00000000000a",
  "group_id": "0192f0aa-0000-7c00-8000-000000000001",
  "source": { "node_id": "0192f0ab-2222-7c00-8000-0000000000n1", "terminal_id": "…", "user_id": "…" },
  "aggregate": { "type": "pos.venda", "id": "0193...a1", "version": 3 },
  "hlc": "1763385840123-0004-n1",
  "occurred_at": "2026-11-17T13:24:00.123Z",
  "causation_id": null,
  "correlation_id": "0193...a1",
  "payload_sha256": "9f2c…",
  "payload": {
    "id": "0193...a1",
    "company_id": "0192f0aa-1111-7c00-8000-00000000000a",
    "modalidade": "balcao",
    "total_liquido": "59.90",
    "itens": [ { "id": "…", "produto_id": "…", "qtd": "1", "preco": "59.90" } ],
    "documento_fiscal": { "modelo": 65, "serie": 101, "numero": 1532, "chave": "13261100…", "tp_emis": 9, "status": "contingencia_pendente" }
  },
  "signature": { "alg": "Ed25519", "key_id": "node-n1-2026", "value": "base64…" }
}
```

| Regra do envelope | Obrigatória? |
|---|---|
| `company_id` no envelope **e** no payload, e devem ser iguais | Sim (rejeição `422 company_mismatch`) |
| `company_id` ∈ empresas assinadas pelo nó (`sync_node_company`) | Sim (rejeição `403` + alerta de segurança) |
| `idempotency_key` = `<aggregate_type>:<aggregate_id>:v<version>` para estado; `<efeito>:<chave natural>` para efeitos | Sim |
| `schema_version` registrada no registro de schemas; a nuvem aceita N e N-1 | Sim |
| Assinatura Ed25519 do nó sobre `payload_sha256` + cabeçalhos | Sim |
| Tamanho máximo do evento 256 KB; XML fiscal vai como referência a objeto enviado separadamente (upload idempotente por SHA-256) | Sim |

**Protocolo de transporte (resumo):** `POST /sync/v1/events:batch` (até 500 eventos, gzip) → resposta por evento `{event_id, status: acked|duplicate|rejected, reason}`. `GET /sync/v1/streams/{stream}?after=<cloud_seq>` para descer eventos. Toda chamada usa mTLS com o certificado do nó.

### C.6 Como o multi-company funciona (local e nuvem)

| Aspecto | No nó local | Na nuvem |
|---|---|---|
| Quais empresas existem | Só as empresas assinadas pelo nó (`sync_node_company`), recebidas da nuvem | Todas as empresas do grupo (tenant) |
| Isolamento entre grupos | Um nó pertence a um único grupo | Banco ou schema por grupo + RLS |
| Isolamento entre empresas do grupo | ORM (`RecordRule` padrão `company_id IN allowed_company_ids`) + RLS + FKs compostas | Idem |
| Seletor de empresa | UI com `active_company_id` (a que cria documentos) e `allowed_company_ids` (o que se vê) — mesmo padrão `env.company`/`env.companies` do Odoo | Idem, mais visão consolidada para perfis de grupo |
| Cadastro compartilhado | Recebido com `company_id NULL` ou com grant em `core_compartilhamento` | Mestre |
| Terminal/PDV | Vinculado a **uma** empresa; operador escolhe a empresa no login do caixa se o nó tiver várias | — |
| Numeração fiscal | Sequência local por `(company_id, modelo, série)`; séries **reservadas por nó** na nuvem para nunca colidir | Controle de faixas por nó e inutilização de saltos |
| Eventos | `company_id` obrigatório; relay separa lotes por empresa | Ingestão valida `company_id` × assinatura do nó |

**Regras de acesso padrão (YAML → SQL + RLS):**

```yaml
# mooduo_core/security/record_rules.yaml
- id: rule_company_transacional
  models: "*transactional*"            # todos os modelos com _company_scoped = true
  global: true                          # AND com as demais globais (semântica ir.rule)
  filter: { in: [company_id, { ctx: allowed_company_ids }] }

- id: rule_company_cadastro
  models: [core.produto, core.parceiro, core.lista_preco]
  global: true
  filter:
    or:
      - { is_null: company_id }
      - { in: [company_id, { ctx: allowed_company_ids }] }
      - { shared_with: { ctx: allowed_company_ids } }   # core_compartilhamento

- id: rule_gerente_grupo_consolidado
  models: "*transactional*"
  groups: [mooduo.grupo_gerente_grupo]  # regra de grupo: OR entre regras de grupo
  modes: [read]
  filter: { in: [company_id, { ctx: group_company_ids }] }
```

---

## Seção D — Fluxos Críticos com Operação Offline e Multi-Company

### D.0 Níveis de degradação

| Nível | Situação | O que funciona |
|---|---|---|
| N0 | Internet OK, nó OK | Tudo; NFC-e autorizada em tempo real; sync contínua (latência alvo < 60 s) |
| **N1** | **Sem internet**, nó OK (caso principal) | Toda a operação: venda, mesa, OS, caixa, estoque, NFC-e em `tpEmis=9`, NF-e em contingência conforme regra da UF, DPS enfileirada. Outbox acumula |
| N2 | Terminal sem comunicação com o nó (LAN/servidor fora) | PWA do PDV opera com o *buffer* IndexedDB: vende com o catálogo/preços em cache, usa **série NFC-e exclusiva do terminal** (reservada para esse nível) e assina com o certificado entregue ao terminal sob política (opcional por empresa). Ao voltar, envia ao nó por *upsert* de UUID |
| N3 | Nó perdido (hardware) | Restauração de backup local ou *bootstrap* a partir de snapshot da nuvem + reenvio dos terminais (N2) |

### D.1 Venda no varejo (Empresa A) com NFC-e offline

```mermaid
sequenceDiagram
  autonumber
  participant OP as Operador (Empresa A)
  participant PDV as PDV (terminal da Empresa A)
  participant NO as Nó local (PG)
  participant FQ as Fila fiscal
  participant NV as Nuvem
  participant SZ as SEFAZ (UF da Empresa A)
  OP->>PDV: registra itens, pagamento
  PDV->>NO: POST venda {id: UUIDv7, company_id: A (do terminal)}
  NO->>NO: TX: pos_venda + itens + fin_movimento_caixa + est_movimento + fis_documento(65, série A/101, nº seq) + sync_outbox
  NO->>FQ: tentar autorização (timeout curto, ex. 3–5 s)
  FQ--xSZ: sem conexão
  FQ->>NO: tpEmis=9, dhCont, xJust, assina com A1 da Empresa A, QR offline
  NO-->>PDV: DANFE NFC-e "EMITIDA EM CONTINGÊNCIA" (+ via do estabelecimento ou guarda do XML)
  Note over NO: venda concluída em < 500 ms após a decisão de contingência
  NO-->>NV: (quando a internet voltar) relay envia pos.venda.paga + fis.documento.emitido_contingencia
  FQ->>SZ: transmite XML com a MESMA chave
  SZ-->>FQ: autorizado (cStat 100) ou rejeição
  FQ->>NO: atualiza fis_documento + outbox fis.documento.autorizado
  NO-->>NV: relay; XML autorizado vai para o repositório da Empresa A
```

| Etapa | Comportamento |
|---|---|
| **Offline** | Venda gravada no PG local em uma única transação (venda, itens, pagamentos, caixa, estoque, documento fiscal, outbox). O motor tributário local calcula ICMS/PIS/COFINS e o grupo IBS/CBS a partir das tabelas versionadas em cache (a versão usada fica gravada no documento). A NFC-e sai em `tpEmis=9`, assinada localmente; impressão com a mensagem de contingência. O caixa e o estoque são atualizados localmente. O painel mostra "N notas em contingência; prazo até <data/hora>" |
| **Sincronização** | (1) A fila fiscal transmite primeiro, por ordem de emissão, cada NFC-e pendente, com a mesma chave de acesso; consulta pela chave antes de reenviar (idempotência de efeito). (2) Rejeição → `fis_documento.estado = rejeitada_contingencia`, alerta ao gerente e ao contador, correção guiada; se o mesmo número já tiver sido autorizado em emissão normal (raro), usa-se o evento de **cancelamento por substituição** (NFC-e). (3) O relay envia os eventos `pos.venda.paga@v1`, `fis.documento.emitido@v1`, `fis.documento.autorizado@v1`; o XML vai como objeto (upload por SHA-256). (4) A nuvem responde ACK; `sync_status = synced` |
| **Preservação do `company_id`** | O `company_id` vem do **terminal** (não do operador) e é imutável na venda. Ele determina o certificado, o CSC, a série, a UF e a sequência. O evento carrega `company_id = A` no envelope e no payload; a nuvem confere com a assinatura do nó e grava em `company_id = A`; o XML é armazenado no prefixo `group/<g>/company/<A>/nfce/…`. Um operador com acesso a A e B não consegue emitir pela A num terminal da B (FK composta terminal↔sessão↔venda) |

### D.2 Fechamento de mesa no restaurante (Empresa B)

```mermaid
sequenceDiagram
  autonumber
  participant G as Garçom (tablet)
  participant NO as Nó local (Empresa B)
  participant K as KDS/Impressora
  participant CX as Caixa (terminal da Empresa B)
  participant NV as Nuvem
  G->>NO: abrir mesa 12 → rest_comanda {id, company_id: B (da mesa)}
  G->>NO: lançar itens (UUID por item)
  NO->>K: ticket de produção (LAN)
  CX->>NO: dividir conta: 3 partes por item
  NO->>NO: TX: 3 pos_venda (company B) + 3 NFC-e (normal ou tpEmis=9) + caixa + baixa de insumos + comanda fechada + outbox
  NO-->>NV: rest.comanda.fechada@v2 {vendas:[…]} + 3× pos.venda.paga + fis.* (quando online)
```

| Etapa | Comportamento |
|---|---|
| **Offline** | Abertura, lançamento, envio à cozinha (LAN), transferência/junção de mesas, divisão de conta e fechamento acontecem no nó. Cada parte da divisão gera uma `pos_venda` e uma NFC-e (CPF opcional por parte). Taxa de serviço e gorjeta registradas como movimento próprio. Se o tablet perder a conexão com o nó (N2), o lançamento fica no IndexedDB do tablet e é reenviado por *upsert* de UUID do item, sem duplicar (mesmo padrão do `uuid` de linha no POS Odoo) |
| **Sincronização** | Ordem: eventos de comanda (aberta → itens → fechada) com `aggregate_version` crescente; a nuvem aplica em ordem e descarta versões antigas. O evento `rest.comanda.fechada@v2` referencia os ids das vendas; a nuvem só marca a comanda como "consolidada" quando todas as vendas referenciadas chegaram (verificação de completude) |
| **Preservação do `company_id`** | A mesa pertence à planta do salão da Empresa B; a comanda herda `company_id = B` da mesa (FK composta `(company_id, mesa_id)`); itens e divisões herdam da comanda; as vendas geradas herdam da comanda e do terminal do caixa, que também precisa ser da B (CHECK). Uma praça de cozinha compartilhada entre B e outra empresa recebe o ticket, mas o ticket não muda a posse do documento |

**Critério de aceitação (do briefing):** *uma mesa da Empresa A pode ser aberta, itens lançados, conta fechada com a rede desconectada, e a comanda aparece na nuvem associada à Empresa A após a reconexão.*

### D.3 Ordem de serviço inter-company (Empresa C presta para Empresa D)

```mermaid
sequenceDiagram
  autonumber
  participant AG as Agenda (nuvem)
  participant NC as Nó da Empresa C
  participant NV as Nuvem (ingestão)
  participant ND as Nó da Empresa D (ou nuvem, se D não tiver nó)
  participant SF as Sefin Nacional (NFS-e)
  AG->>NV: cria OS {id, company_id: C, tomador_company_id: D, estado: agendada}
  NV-->>NC: svc.os.despachada@v1 (posse → nó C)
  Note over NC: técnico executa offline: checklist, apontamentos, peças
  NC->>NC: concluir OS → título a receber (C) + DPS assinada (C) na fila + outbox
  NC-->>NV: svc.os.concluida@v1, fin.titulo.criado@v1, fis.dps.gerada@v1
  NC->>SF: POST /nfse (DPS) quando online — GET/HEAD /dps/{id} antes de reenviar
  SF-->>NC: NFS-e (chave de acesso)
  NV->>ND: ic.documento_espelho@v1 → despesa/título a pagar em D, vinculado à NFS-e de C
```

| Etapa | Comportamento |
|---|---|
| **Offline** | A OS já despachada está no nó C com todos os dados para execução. O técnico apontou horas, consumiu peças (movimento de estoque da C) e concluiu. O faturamento local gera o título a receber e a **DPS** assinada com o certificado da C. Como a NFS-e padrão nacional é gerada pela Sefin, ela fica **pendente** até haver rede; o cliente recebe um recibo provisório (documento não fiscal) e a NFS-e depois, por e-mail. Peças vendidas com mercadoria → NF-e/NFC-e pela ponte fiscal de produtos |
| **Sincronização** | (1) Os eventos da OS chegam à nuvem e encerram o agendamento. (2) A fila fiscal transmite a DPS; idempotência pela identificação da DPS (município + inscrição + série + número): `HEAD /dps/{id}` antes de qualquer reenvio. (3) Ao receber `fis.nfse.autorizada`, o `mooduo_intercompany` cria em D (no nó D ou na nuvem) o documento espelho (despesa/título a pagar, entrada de serviço tomado), com `ic.vinculo(origem=C:OS, destino=D:despesa)`. (4) Retenções (ISS retido, IR/CSRF, IBS/CBS conforme regra) são calculadas pelo motor com o perfil de D como tomadora |
| **Preservação do `company_id`** | A OS nasce com `company_id = C` (prestadora) e nunca muda; `tomador_company_id = D` é **atributo**, não posse. O espelho é um **novo** documento com `company_id = D` e `id` próprio, gerado com `idempotency_key = ic:<os_id>:<nfse_chave>`, então reprocessar não duplica. O nó C só recebe dados de D que façam parte do contrato inter-company (nome/CNPJ como parceiro), nunca documentos de D |

### D.4 Atualização de catálogo compartilhado

```mermaid
sequenceDiagram
  autonumber
  participant MDM as Cadastro mestre (nuvem)
  participant NV as Distribuição
  participant N1 as Nó loja 1 (Empresas A, E)
  participant N2 as Nó restaurante (Empresa B)
  MDM->>MDM: produto P (company_id NULL ⇒ shared=true), cloud_version 8
  MDM->>MDM: preço P: item(company A)=10,00; item(company B)=12,00; item(company E)=9,50
  NV-->>N1: cad.produto.atualizado@v1 (P) + cad.preco.atualizado@v1 (A, E)
  NV-->>N2: cad.produto.atualizado@v1 (P) + cad.preco.atualizado@v1 (B)
  Note over N1: em paralelo, gerente da loja editou o nome de P offline (versão local 9)
  N1->>N1: aplica inbox: cloud vence → sync_conflict(diff) + audit_log
  N1-->>NV: cad.produto.conflito_registrado@v1 (para o painel do grupo)
```

| Etapa | Comportamento |
|---|---|
| **Offline** | O nó continua vendendo com o catálogo e as tabelas de preço em cache. Edições locais de cadastro (quando permitidas pelo perfil) ficam `pending` e geram `cad.produto.alterado_local@v1`. Mudanças de preço com vigência futura já recebidas entram em vigor no horário certo mesmo sem rede (vigência `tstzrange`) |
| **Sincronização** | Ao reconectar, o nó baixa o fluxo `cadastros` a partir do `sync_cursor` e o fluxo de cada empresa assinada (`company:<id>`). Para cada registro: se `cloud_version` recebida > `cloud_version` local e houver alteração local pendente com diff → **nuvem vence**, a versão local vai para `sync_conflict` e o gerente é notificado; sem conflito → aplica. Em seguida o nó envia suas alterações locais pendentes; a nuvem as aceita só se forem baseadas na `cloud_version` atual (*compare-and-set*), senão as trata como proposta a revisar |
| **Preservação do `company_id`** | Produto global (`company_id NULL`) vai para **todos** os nós do grupo; produto de empresa vai só para os nós que assinam a empresa; compartilhamento seletivo vai para os nós das empresas com grant. **Preço é sempre por empresa** (`core_lista_preco_item.company_id NOT NULL`): o N2 nunca recebe os preços de A/E, e o N1 recebe os de A e E separados. O filtro de distribuição usa o mesmo `Filter` tipado das *record rules*, compilado para SQL na nuvem: a regra que esconde dados na UI é a mesma que decide o que desce para cada nó |

### D.5 Outros fluxos offline cobertos

| Segmento | Fluxo | Offline? | Observação |
|---|---|---|---|
| Varejo | Troca/devolução | Sim | NFC-e: cancelamento dentro do prazo da UF; depois dele, NF-e de entrada (devolução) referenciando a NFC-e, conforme regra da UF (transmitida quando houver rede); crédito/vale-troca local |
| Varejo | Inventário rotativo | Sim | Movimentos de ajuste *append-only* |
| Varejo | Recebimento de mercadoria | Sim (conferência) | Manifestação do destinatário e download do XML ficam na nuvem |
| Restaurante | Delivery próprio | Sim | Pedido por telefone/balcão; entregador; pagamento na entrega |
| Restaurante | Marketplace | Não (entrada) | O pedido depende do webhook na nuvem; depois de entrar no nó, segue offline |
| Restaurante | Totem (kiosk) | Sim (LAN) | — |
| Serviços | Agendamento novo | Parcial | Criado localmente no nó da empresa e reconciliado com a agenda da nuvem (conflito de horário → nuvem decide e notifica) |
| Todos | Abertura/fechamento de caixa | Sim | Fechamento cego; relatório Z gerencial local |
| Todos | Login de usuário | Sim | Autenticação offline com hash Argon2id + PIN do operador; revogações aplicadas na próxima sync (TTL máximo configurável de credencial offline) |

---

## Seção E — Requisitos Não-Funcionais (PostgreSQL + Multi-Company + Híbrido)

| Categoria | Requisito | Como verificar |
|---|---|---|
| Banco local | PostgreSQL **15+** (decisão Mooduo; o baseline do Odoo 19 é 13). Outbox **em tabela** transacional; replicação lógica/`pgoutput` opcional apenas como CDC interno do nó | Teste de instalação com PG 15, 16 e 17 |
| Banco nuvem | PostgreSQL 15+ gerenciado; isolamento por grupo (schema/banco) + RLS | Teste de penetração entre tenants |
| Multi-company | `company_id NOT NULL` em transacionais; FKs compostas `(company_id, id)`; *record rules* no ORM + RLS `FORCE`; seletor de empresa na UI | Suíte de isolamento obrigatória (Seção F) |
| Latência local | Operações de PDV **p95 < 500 ms** (registrar item < 100 ms; finalizar venda com NFC-e em contingência < 500 ms após a decisão de contingência); a tentativa online tem *timeout* configurável (padrão 5 s) antes de entrar em contingência | Teste de carga no hardware mínimo |
| Hardware mínimo do nó | 4 núcleos, 8 GB RAM, SSD 256 GB, *nobreak* | Benchmark de referência |
| Retenção local | ≥ **30 dias** de transações sem sincronizar sem degradação (outbox particionada por mês); alerta a partir de 24 h sem ACK e alarme fiscal pelo prazo de contingência | Teste com 30 dias simulados de backlog (ex.: 3.000 vendas/dia) |
| Throughput de sync | Esvaziar 30 dias de backlog de uma loja típica em < 2 h com 10 Mbps | Teste de reconexão |
| Resolução de conflitos | Cadastros: nuvem vence (com auditoria e diff); transações: local vence, imutáveis após fechamento | Testes de propriedade (Seção F) |
| Idempotência | Reenvio de qualquer lote N vezes produz o mesmo estado (inbox `event_id` único, `aggregate_version` monotônica, efeitos com `idempotency_key`) | Teste de caos: duplicar, reordenar, truncar lotes |
| Ordenação | HLC por nó; ordem causal por agregado garantida; entre agregados, consistência eventual | Teste com relógio do nó adiantado/atrasado ±2 h |
| Relógio | NTP obrigatório; o nó recusa emitir NF-e/NFC-e com desvio > 5 min em relação ao último horário confiável conhecido (horário da SEFAZ/nuvem) | Teste de *clock skew* |
| Segurança local | Disco criptografado (LUKS/BitLocker) + TDE lógica para colunas sensíveis (pgcrypto/cofre); certificado A1 e CSC no cofre local com chave selada (TPM quando houver); autenticação offline; mTLS nó↔nuvem; eventos assinados (Ed25519) | Auditoria de segurança |
| LGPD | Minimização no nó (só clientes das empresas assinadas); expurgo por política; registro de consentimento | Revisão de privacidade |
| Fiscal | Transmissão de NFC-e em contingência antes do fim do 1º dia útil subsequente (ou do prazo da UF); XML guardado ≥ 5 anos (nuvem) + cópia local enquanto houver espaço | Relatório de SLA fiscal |
| Atualização de módulos | Blue-green local (duas versões do servidor; troca atômica) + migração com `down`/snapshot (`pg_dump` pré-upgrade ou *snapshot* de volume) e rollback automático se o *smoke test* falhar | Ensaio de upgrade/rollback por release |
| Compatibilidade de contrato | Nuvem aceita `sync_contract_version` N e N-1; o nó pode ficar até 1 release atrás | Teste de matriz de versões |
| Backup local | `pg_dump` diário + arquivamento contínuo de WAL (PITR) em disco separado/USB; retenção local de 14 dias **independente** da nuvem; cópia off-site criptografada na nuvem com retenção de 90 dias | Restauração mensal testada |
| Observabilidade | Painel por empresa/nó: tamanho da outbox, idade do evento mais antigo, notas em contingência, conflitos abertos, versão de módulos | Alertas configurados |
| Disponibilidade nuvem | 99,5% (a nuvem não é caminho crítico da operação) | SLO |
| Custo | Nó roda em mini-PC de baixo custo ou no próprio PC do caixa (modo "nó leve" para MEI/1 caixa); nuvem com armazenamento frio para XML | Ver Risco G5 |

---

## Seção F — Diretrizes para a IA de Implementação

### F.1 Ordem de implementação (ajustada — ver correção C9)

| Fase | Entregas | Por que nessa ordem |
|---|---|---|
| F1 | `mooduo_core` (registro de módulos, ORM, `Filter`, `Clock`/HLC, multi-company, record rules + RLS, auditoria, API de outbox) | Tudo depende disso |
| F2 | `mooduo_sync` + `mooduo_cloud_consolidacao` mínimos (registro de nó, mTLS, outbox/inbox, cadastros descendo, transações subindo) | Validar o híbrido cedo, com entidades simples |
| F3 | `mooduo_fiscal_br` **núcleo**: tabelas fiscais, motor tributário (ICMS/PIS/COFINS/IBS/CBS), NFC-e normal + contingência `tpEmis=9`, cofre de certificados | Pré-requisito do PDV (o briefing põe o fiscal depois, o que conflita com as dependências) |
| F4 | `mooduo_financeiro` (sessão/movimento de caixa) + `mooduo_estoque` (movimentos) | Dependências do PDV |
| F5 | `mooduo_pos_base` + `mooduo_pos_retail` (+ ponte `mooduo_fiscal_br_pos`, `mooduo_hardware`, `mooduo_pagamentos`) | Primeiro segmento |
| F6 | `mooduo_pos_restaurant` (+ `mooduo_kds`) | Reusa o `pos_base` |
| F7 | `mooduo_service` + NFS-e padrão nacional (ponte `mooduo_fiscal_br_service`) + `mooduo_intercompany` | Segundo domínio fiscal |
| F8 | Retaguarda: `mooduo_compras`, NF-e 55 completa, `mooduo_relatorios`, `mooduo_portal_contador`, `mooduo_delivery`, `mooduo_self_order`, `mooduo_ops_agent` completo | Valor de gestão |

### F.2 Padrões de código obrigatórios

| Padrão | Regra |
|---|---|
| Domínio testável sem nuvem | Casos de uso recebem `env` (ORM, `clock`, `outbox`) por injeção; **nenhum** caso de uso faz chamada de rede. Integrações (SEFAZ, Sefin, adquirentes, nuvem) ficam atrás de *ports* com *fakes* em teste |
| ORM em lote | `create_batch(list[dict])` é a API primária; proibido `create` em laço com mais de 50 itens (lint) |
| Nome de exibição | `display_name` computado + `search_fields` (nada de equivalente a `name_get`) |
| Views | `ListView`/`FormView` declarativas, tipadas por schema; sem HTML/JS ad hoc para listas |
| Domínios | `Filter` (AST) com construtores tipados; **proibido** `eval` de string; o mesmo `Filter` compila para SQL, para RLS (quando aplicável) e para filtros de distribuição de sync |
| Tempo | `env.clock.now()` (UTC, `timestamptz`); `datetime.now()`/`Date.now()` proibidos no domínio (lint); fuso da UF da empresa apenas na apresentação e em `dhEmi` |
| Dinheiro | `Decimal`/`numeric(14,2)` (preço unitário até 4–10 casas conforme leiaute); arredondamento por item conforme regra fiscal |
| IDs | UUIDv7 gerado no cliente/nó; nunca usar `serial` como identidade de negócio sincronizável |
| Outbox | Só por `env.outbox.emit(event_type, aggregate, payload)` dentro da transação do caso de uso |
| Eventos | Schemas em `schemas/<event_type>/v<N>.json`; mudança incompatível = nova versão; *upcasters* na nuvem |
| Migrações | Toda migração tem `down` ou declara snapshot obrigatório; testada em cópia de banco real anonimizado |

### F.3 Contratos de sincronização

1. Schemas versionados por evento (`event_type@vN`) no repositório `mooduo-contracts`, publicados como pacote para nó e nuvem.
2. UUID como chave de todo agregado; `idempotency_key` determinística.
3. `company_id` em **todo** evento (envelope e payload), exceto cadastros globais, em que o envelope traz `company_id: null` e `scope: "group"`.
4. Teste de contrato (*consumer-driven*) entre nó e nuvem no CI; a nuvem roda a suíte com as versões N e N-1 do nó.

### F.4 Testes obrigatórios de multi-company

| Teste | Descrição |
|---|---|
| T-MC-01 | Usuário com `allowed_company_ids = [A]` não lê, não escreve e não referencia registros de B por ORM, SQL direto (RLS) nem API |
| T-MC-02 | Inserir venda da A apontando para sessão de caixa da B falha no banco (FK composta) |
| T-MC-03 | O relay de um nó que assina [A] não consegue publicar evento com `company_id = B` (rejeição 403 na nuvem e alerta) |
| T-MC-04 | O fluxo de distribuição para o nó [B] nunca contém preços, clientes exclusivos ou documentos de A (verificação por amostragem e por propriedade) |
| T-MC-05 | Produto global aparece em todos os nós; produto compartilhado seletivamente só nos nós das empresas com grant |
| T-MC-06 | Mudar a empresa ativa no seletor muda a empresa dos novos documentos, mas nunca a de documentos existentes |
| T-MC-07 | Teste de propriedade: sequência aleatória de operações em 2 nós × 3 empresas com quedas de rede → após convergir, a projeção por empresa na nuvem é igual à soma dos nós, sem vazamento |

### F.5 Critérios de aceitação por módulo

| Módulo | Está completo quando… |
|---|---|
| mooduo_core | Instala/atualiza/desinstala módulos respeitando o grafo (desinstalação propaga para dependentes e é bloqueada com outbox pendente); `create_batch` de 10.000 produtos < 10 s; T-MC-01, 02 e 06 passam; RLS ativa e `FORCE` em 100% das tabelas transacionais (verificado por *check* automático no catálogo `pg_class.relrowsecurity/relforcerowsecurity`) |
| mooduo_sync | Com a rede cortada por 72 h e 5.000 eventos acumulados, a reconexão esvazia a outbox sem duplicar (contagem nuvem = nó), mesmo com lotes reenviados 3 vezes e reordenados; T-MC-03/04/07 passam; o painel mostra a idade do evento mais antigo por empresa |
| mooduo_fiscal_br | NFC-e autorizada em homologação nos modos normal e `tpEmis=9` (QR offline válido; transmissão posterior com a mesma chave); grupo IBSCBS preenchido para CRT 3; certificados e CSC isolados por empresa (emitir pela A com o certificado da B é impossível); alarme de prazo de contingência funcionando; DPS aceita pela Sefin Nacional em homologação, sem duplicar quando reenviada |
| mooduo_estoque | Saldo por local/empresa igual no nó e na nuvem depois de 30 dias offline simulados; transferência entre empresas exige operação inter-company |
| mooduo_financeiro | Abrir, suprir, sangrar e fechar caixa offline; o fechamento bate com as vendas; movimentos *append-only*; consolidação na nuvem por empresa |
| mooduo_pos_retail | Venda da Empresa A com a internet desligada: NFC-e em contingência impressa em < 500 ms (p95) após a decisão; ao reconectar, a venda e o XML autorizado aparecem na nuvem **só** na Empresa A; troca/devolução funcionam |
| mooduo_pos_restaurant | **Uma mesa da Empresa A pode ser aberta, itens lançados, conta fechada (inclusive dividida) com a rede desconectada, e a comanda aparece na nuvem associada à Empresa A após a reconexão**; tablet sem acesso ao nó por 10 min não perde lançamentos |
| mooduo_service | OS agendada na nuvem para a C é executada e faturada offline no nó C; a NFS-e é emitida após a reconexão sem duplicar; com tomador D da mesma instância, o espelho em D é criado uma única vez |
| mooduo_intercompany | Venda/OS de C para D gera exatamente um documento espelho em D (idempotente), com vínculo navegável nos dois sentidos e regras fiscais aplicadas |
| mooduo_compras | Pedido e recebimento offline; importação de XML de NF-e de entrada; custo médio por empresa atualizado |
| mooduo_relatorios | Relatório consolidado por grupo só para perfis autorizados; relatório do nó funciona offline |
| mooduo_cloud_consolidacao | *Bootstrap* de nó novo a partir de snapshot em < 30 min para catálogo de 50 mil SKUs; revogação de nó bloqueia sync em < 1 min |
| mooduo_ops_agent | Backup diário + PITR testado por restauração automática semanal em ambiente isolado; upgrade blue-green com rollback automático demonstrado |

---

## Seção G — Riscos Específicos e Mitigações

| # | Risco | Impacto | Probabilidade | Mitigações |
|---|---|---|---|---|
| G1 | **Vazamento entre `company_id` num nó multi-empresa** (ex.: rede com 3 CNPJs no mesmo servidor) | Alto (fiscal, LGPD, concorrência entre sócios) | Média | Três barreiras independentes: *record rules* do ORM, **RLS `FORCE`** no PostgreSQL com papel sem `BYPASSRLS`, **FKs compostas**; `company_id` vindo do terminal/mesa e não do usuário; assinatura de empresas por nó validada na nuvem; testes T-MC obrigatórios no CI; auditoria de acessos cruzados |
| G2 | **Conflito em cadastro compartilhado** (produto editado na nuvem e offline ao mesmo tempo) | Médio | Alta | Política "nuvem vence" determinística com `cloud_version` e *compare-and-set*; diff guardado em `sync_conflict` e notificação; perfis locais com edição restrita (preço local vira solicitação); campos operacionais por empresa (custo, ativo) separados em `core_produto_empresa`, reduzindo a superfície de conflito |
| G3 | **Conformidade fiscal offline** (NFC-e em contingência rejeitada ou fora do prazo; NFS-e não emitida) | Alto | Média | Fila fiscal prioritária com SLA e alarme escalonado (gerente → contador) antes do prazo legal; validação local completa de schema e regras (motor + XSD) **antes** de emitir em contingência para reduzir rejeições; consulta por chave antes de reenviar; fluxo guiado de regularização e cancelamento por substituição; atualização remota das tabelas fiscais e dos schemas; para NFS-e, recibo provisório + emissão automática após reconexão e alerta se a competência estiver para fechar |
| G4 | **Complexidade operacional** (cada nó é um PostgreSQL + servidor a manter) | Médio | Alta | Appliance/imagem imutável; `mooduo_ops_agent` com atualização blue-green, backup/PITR, NTP, monitoramento e auto-recuperação; telemetria central; rollback automático; *bootstrap* de nó a partir da nuvem em minutos |
| G5 | **Custo de infraestrutura** para pequenos negócios | Médio | Média | "Nó leve" (PostgreSQL embarcado no PC do caixa, sem servidor dedicado) para 1–2 caixas; nuvem multi-tenant com armazenamento frio para XML; sync em lotes comprimidos (pouca banda); módulos opcionais desligados por padrão |
| G6 | **Relógio do nó incorreto** (ordenação e `dhEmi` errados) | Médio | Média | HLC para ordenação; NTP obrigatório; bloqueio de emissão fiscal com desvio > 5 min; registro do desvio no evento |
| G7 | **Mudança regulatória** (IBS/CBS em transição 2026–2033, novas NTs) | Alto | Alta | Motor tributário dirigido por dados (tabelas versionadas com vigência); `schema_version` de leiaute por documento; atualização das tabelas pela nuvem sem release de código; testes de regressão fiscal por UF/CRT |
| G8 | **Perda do nó / ransomware** | Alto | Baixa | Backup local + off-site imutável; eventos já sincronizados permitem reconstruir; terminais com *buffer* (N2); disco criptografado |
| G9 | **Divergência de versões nó × nuvem** | Médio | Média | Janela de compatibilidade N/N-1; *upcasters*; a nuvem recusa contrato antigo demais com mensagem clara e o agente força a atualização |
| G10 | **Duplicidade de clientes criados offline em vários nós** | Baixo | Alta | Chave natural (CPF/CNPJ) por grupo; fusão na nuvem com evento `cad.parceiro.fundido` e remapeamento nos nós |

---

## Checklist final: "híbrido de verdade com multi-company"

O Mooduo só é considerado **híbrido de verdade com multi-company** quando **todos** os itens abaixo forem demonstrados em ambiente de homologação, com a internet fisicamente desconectada nos testes offline:

**Operação offline**
- [ ] Venda de varejo com NFC-e em contingência `tpEmis=9` emitida e impressa sem internet, com p95 < 500 ms.
- [ ] Mesa aberta, itens lançados, conta dividida e fechada sem internet; comanda aparece na nuvem na empresa correta após a reconexão.
- [ ] OS despachada executada, concluída e faturada (DPS gerada) sem internet; NFS-e emitida automaticamente após a reconexão.
- [ ] Caixa aberto, movimentado e fechado sem internet.
- [ ] Movimentos de estoque, recebimento de mercadoria e inventário funcionando sem internet.
- [ ] Login de operadores sem internet, com revogação aplicada na sincronização seguinte.
- [ ] 30 dias de operação sem sincronizar sem degradação de latência.

**Sincronização e idempotência**
- [ ] Toda gravação de documento gera o evento na outbox **na mesma transação** (teste de falha no meio da transação: nenhum dos dois persiste).
- [ ] Reenvio de lotes (duplicados, fora de ordem, truncados) converge para o mesmo estado, sem duplicatas.
- [ ] Efeitos externos (SEFAZ, Sefin, e-mail, webhooks) são idempotentes (consulta antes de reenviar; `idempotency_key`).
- [ ] Conflito de cadastro resolvido com "nuvem vence" **e** registro auditável do valor local perdido.
- [ ] Transações fechadas são imutáveis no nó e na nuvem; correção só por documento compensatório.
- [ ] Nó novo inicializado a partir de snapshot da nuvem e já operando offline em < 30 min.

**Multi-company**
- [ ] `company_id NOT NULL` em 100% das tabelas transacionais (verificação automática no catálogo).
- [ ] RLS `FORCE` ativa em 100% das tabelas transacionais; nenhum papel de aplicação com `BYPASSRLS`.
- [ ] FKs compostas impedem referência cruzada entre empresas (teste T-MC-02).
- [ ] Nó com 3 empresas: usuário de A não vê dados de B (ORM, SQL e API).
- [ ] A nuvem rejeita evento de empresa não assinada pelo nó.
- [ ] A distribuição para cada nó contém apenas dados das empresas assinadas + cadastros globais/compartilhados.
- [ ] Certificado digital, CSC, séries e numeração isolados por empresa.
- [ ] Preço por empresa sobre catálogo compartilhado funcionando, inclusive offline e com vigência futura.
- [ ] Transação inter-company (C → D) gera um único espelho em D, mesmo com reprocessamento.

**Operação e conformidade**
- [ ] Alarme de prazo de contingência NFC-e testado (gerente e contador notificados antes do vencimento).
- [ ] Grupo IBSCBS preenchido para CRT 3 e validado em homologação.
- [ ] Upgrade blue-green com rollback automático demonstrado.
- [ ] Restauração de backup local (PITR) e off-site demonstradas.
- [ ] Painel de saúde por empresa/nó: outbox, idade do evento mais antigo, contingências, conflitos.

---

## Glossário

| Termo | Significado |
|---|---|
| Nó | Instalação local do Mooduo (servidor + PostgreSQL) numa loja, restaurante ou base de serviços |
| Empresa (`company`) | Estabelecimento fiscal (CNPJ de 14 dígitos, IE/IM próprias) |
| Grupo | Conjunto de empresas de um mesmo cliente Mooduo (tenant) |
| Outbox / Inbox | Tabelas de eventos a enviar / recebidos, com deduplicação |
| HLC | *Hybrid Logical Clock*: relógio que combina tempo físico e contador lógico para ordenar eventos entre nós |
| `tpEmis=9` | Tipo de emissão "contingência off-line" da NFC-e (modelo 65) |
| CSC | Código de Segurança do Contribuinte, usado no hash do QR Code da NFC-e |
| DPS | Declaração de Prestação de Serviço, enviada à Sefin Nacional para gerar a NFS-e de padrão nacional |
| ADN | Ambiente de Dados Nacional da NFS-e |
| IBS/CBS/IS | Tributos da reforma do consumo (LC 214/2025): Imposto sobre Bens e Serviços, Contribuição sobre Bens e Serviços, Imposto Seletivo |
| `cClassTrib` | Código de Classificação Tributária do IBS/CBS (por item) |
| Record rule | Regra de acesso por linha avaliada pelo ORM (padrão `ir.rule` do Odoo) |
| RLS | *Row-Level Security* do PostgreSQL |

---

## Fontes

**Código-fonte Odoo 19 (branch `19.0`), consultado em 17/11/2026**
- Manifesto e defaults: https://github.com/odoo/odoo/blob/19.0/odoo/modules/module.py
- Grafo de módulos e estados: https://github.com/odoo/odoo/blob/19.0/odoo/modules/module_graph.py
- Carga de módulos: https://github.com/odoo/odoo/blob/19.0/odoo/modules/loading.py
- Migrações `pre`/`post`/`end`: https://github.com/odoo/odoo/blob/19.0/odoo/modules/migration.py
- Desinstalação e dependências (`button_uninstall`, `downstream_dependencies`): https://github.com/odoo/odoo/blob/19.0/odoo/addons/base/models/ir_module.py
- ORM — modelos, `_check_company_auto`, `_check_company`, `_check_company_domain`, `_compute_display_name`: https://github.com/odoo/odoo/blob/19.0/odoo/orm/models.py
- ORM — `company_dependent` em jsonb: https://github.com/odoo/odoo/blob/19.0/odoo/orm/fields.py
- ORM — classe `Domain`: https://github.com/odoo/odoo/blob/19.0/odoo/orm/domains.py
- ORM — `model_create_multi`: https://github.com/odoo/odoo/blob/19.0/odoo/orm/decorators.py
- ORM — `Constraint`/`Index`: https://github.com/odoo/odoo/blob/19.0/odoo/orm/table_objects.py
- ORM — `Datetime.now`: https://github.com/odoo/odoo/blob/19.0/odoo/orm/fields_temporal.py
- Record rules: https://github.com/odoo/odoo/blob/19.0/odoo/addons/base/models/ir_rule.py
- Empresas e filiais: https://github.com/odoo/odoo/blob/19.0/odoo/addons/base/models/res_company.py
- Versão mínima do PostgreSQL (`MIN_PG_VERSION = 13`): https://github.com/odoo/odoo/blob/19.0/odoo/release.py
- POS offline (IndexedDB, conectividade): https://github.com/odoo/odoo/blob/19.0/addons/point_of_sale/static/src/app/services/data_service.js
- POS pedidos pendentes: https://github.com/odoo/odoo/blob/19.0/addons/point_of_sale/static/src/app/services/pos_store.js
- POS deduplicação por `uuid`: https://github.com/odoo/odoo/blob/19.0/addons/point_of_sale/models/pos_order.py
- Presets: https://github.com/odoo/odoo/blob/19.0/addons/point_of_sale/models/pos_preset.py
- Restaurante / self-order: https://github.com/odoo/odoo/blob/19.0/addons/pos_restaurant/__manifest__.py · https://github.com/odoo/odoo/blob/19.0/addons/pos_self_order/__manifest__.py
- Localização Brasil (Community): https://github.com/odoo/odoo/blob/19.0/addons/l10n_br/__manifest__.py · https://github.com/odoo/odoo/blob/19.0/addons/l10n_br_sales/__manifest__.py

**Documentação Odoo 19.0**
- Localização Brasil (NF-e, NFS-e, NFC-e, AvaTax/IAP): https://www.odoo.com/documentation/19.0/applications/finance/fiscal_localizations/brazil.html
- Multi-company e inter-company: https://www.odoo.com/documentation/19.0/applications/general/companies/multi_company.html
- Restaurante (planta, divisão de conta, presets): https://www.odoo.com/documentation/19.0/applications/sales/point_of_sale/restaurant.html
- Instalação a partir do código (PostgreSQL ≥ 13 no 19): https://www.odoo.com/documentation/19.0/administration/on_premise/source.html
- Manifesto de módulo: https://www.odoo.com/documentation/19.0/developer/reference/backend/module.html
- Changelog do ORM (`Domain` 18.1, `name_get` descontinuado etc.): https://www.odoo.com/documentation/19.0/developer/reference/backend/orm/changelog.html

**Fiscal Brasil**
- Manual de Contingência NFC-e (MOC, Anexo IV): https://www.confaz.fazenda.gov.br/legislacao/arquivo-manuais/moc7-anexo-iv-manual-contingencia-nfc-e.pdf
- SEFAZ-PE — contingência NFC-e (prazo de 24 h na UF): https://www.sefaz.pe.gov.br/Servicos/Nota-Fiscal-de-Consumidor-Eletronica/Paginas/contingencia.aspx
- SEF-MG — NFC-e: https://portalsped.fazenda.mg.gov.br/spedmg/nfce/page/
- NT 2025.002-RTC (IBS/CBS/IS na NF-e/NFC-e): https://www.cgibs.gov.br/upload/arquivos/202606/17141803-nt-2025-002-v1-40-rtc-nf-e-ibs-cbs-is-final.pdf
- NFS-e Nacional — guia das APIs do Emissor Público Nacional: https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/manual-contribuintes-emissor-publico-api-sistema-nacional-nfs-e-v1-2-out2025.pdf
- NFS-e Nacional — guia do painel municipal (LC 214/2025, art. 62): https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/guia-do-painel-administrativo-municipal-nfs-e-v1-2-out2025.pdf
- Receita Federal — NFS-e nacional obrigatória para municípios a partir de 01/2026: https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2025/julho/modernizacao-tributaria-nfs-e-nacional-trara-mais-simplicidade-e-eficiencia-aos-municipios
- Fontes secundárias usadas para o status de 2026 (confirmar com o contador): https://pegaxml.com.br/nf-e/ibs-e-cbs-no-xml-da-nf-e · https://faznota.com.br/blog/nfe-rejeitada-sem-ibs-cbs-rejeicao-1115.php · https://www.contabeis.com.br/noticias/80823/nfs-e-adesao-municipal-e-preenchimento-de-ibs-e-cbs/

> **Aviso:** datas e regras fiscais (prazos de contingência por UF, cronograma IBS/CBS, obrigatoriedade do Emissor Nacional para o Simples) mudam por notas técnicas e atos conjuntos. O motor fiscal do Mooduo é dirigido por dados justamente por isso; valide os parâmetros vigentes com o contador e com a SEFAZ da UF antes de entrar em produção.
