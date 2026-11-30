# Mooduo — Estudo Técnico de Integrações Bancárias

> **Versão:** 1.0 · **Data:** 22/11/2026 · **Público:** liderança técnica e de produto
> **Escopo:** Sicoob, Banco do Brasil, Caixa, Credis, Cresol, Sicredi, Itaú, Bradesco, Santander e Inter; PIX, TED, extrato, DDA, boletos e conciliação.

> ⚠️ **Aviso de confiabilidade.** Este estudo foi elaborado a partir de conhecimento técnico consolidado dos portais de desenvolvedores e dos padrões do Bacen/Febraban, **sem acesso a ambientes de homologação**. URLs, escopos, nomes de campos e limites de cada banco mudam com frequência. Tudo que está marcado com 🔎 **deve ser validado no portal oficial do banco antes de entrar no escopo de uma sprint**. Valores de custo e esforço são **estimativas de ordem de grandeza**, não cotações.

---

## 0. Resumo executivo (respostas às 5 perguntas)

| # | Pergunta | Resposta curta |
|---|---|---|
| 1 | **Melhor arquitetura para N bancos sem reescrever código?** | **Camada de abstração por capacidades** (Ports & Adapters): um *Gateway Bancário* com contratos estáveis (`Cobranca`, `Pix`, `Extrato`, `Pagamento`, `DDA`), um *adapter* por banco/protocolo, **modelo canônico interno** e um **registro de capacidades** por conexão. Fila + outbox + idempotência por trás. Banco novo = 1 adapter + 1 arquivo de mapeamento + testes de contrato, sem tocar no domínio. |
| 2 | **Direta ou agregador?** | **Híbrida.** API direta para os 2–3 bancos de maior volume da base (Sicoob, BB, Inter/Sicredi), onde há boa API e o custo por transação importa. **Agregador atrás do mesmo contrato** para a cauda longa (Caixa, Credis, Cresol, DDA e bancos sem API pública utilizável). O agregador é *mais um adapter*, não uma arquitetura diferente. |
| 3 | **Ordem de implementação?** | **Inter → Sicoob → BB → Sicredi → Itaú → Santander → Bradesco → (Caixa, Cresol, Credis via agregador/CNAB)**. Critério: qualidade da API e sandbox primeiro (aprender o padrão com atrito baixo), depois penetração de mercado do cliente-alvo, depois bancos com onboarding burocrático. Detalhe na §8. |
| 4 | **Riscos críticos?** | **Regulatório:** ser enquadrado como instituição de pagamento / iniciador de pagamento se *tocar em dinheiro* ou *iniciar pagamento via Open Finance* sem autorização; LGPD sobre dados financeiros; custódia de certificados e credenciais de terceiros. **Técnico:** vazamento de certificado A1/chaves de clientes, pagamento duplicado (idempotência), DDA sem API pública, mudanças de contrato unilaterais dos bancos, cooperativas com documentação rarefeita. |
| 5 | **Esforço?** | **MVP (PIX + boleto + extrato em 2 bancos): ~6 sprints de 2 semanas (≈12 semanas), ~13 homem-mês.** **Cobertura completa** (10 bancos, pagamentos/TED, DDA, conciliação automática, Open Finance): **~26–30 sprints (≈12–14 meses), ~60–70 homem-mês**, reduzível em ~25–30 % com agregador na cauda longa. |

---

## 1. Premissas declaradas

O estudo foi calibrado com o que o repositório já mostra do Mooduo (`docs/Mooduo_Arquitetura_Hibrida.md`, `requirements.txt`, `mooduo/addons/*`):

| Tema | Premissa |
|---|---|
| **Stack** | Python 3 + FastAPI/Uvicorn, PostgreSQL 16 (`psycopg`), `httpx`, `cryptography`, `lxml`. ORM próprio (`mooduo/orm`). Módulos em `mooduo/addons/` (já existem `mooduo_financeiro`, `mooduo_fatura`, `mooduo_fiscal_br`). |
| **Topologia** | **Híbrido local-first + nuvem** (`mooduo_sync`). **Decisão: integrações bancárias rodam apenas na nuvem** (nunca no nó local do cliente): IP fixo para *whitelist*, certificados em cofre central, webhooks precisam de endpoint público. O nó local consome o resultado via sincronização. |
| **Multi-tenancy** | Multi-empresa (matriz/filiais, CNPJs distintos) já é nativo. Cada **empresa (CNPJ)** possui suas próprias conexões bancárias. Um *tenant* (cliente Mooduo) tem N empresas; uma empresa tem N contas em N bancos. |
| **Volume** | Fase inicial: 50–200 tenants, ~500 contas bancárias, ~100 mil boletos/mês, ~300 mil PIX recebidos/mês, ~1 milhão de lançamentos de extrato/mês. Pico: 10× na virada de mês (vencimentos dias 5/10/15/30). Dimensionamento para crescer 10× sem rearquitetar. |
| **Papel regulatório** | O Mooduo é **software (SaaS) que opera a conta do cliente por procuração/credencial do próprio cliente**; **não custodia recursos, não é instituição de pagamento**. Isso é uma decisão de produto que **precisa ser mantida** (ver §6). |
| **Equipe-base** | 3 devs backend plenos/sêniores, 0,5 QA, 0,5 PM/analista bancário, 0,25 DevOps/SecOps (≈4,25 FTE). |
| **Sprint** | 2 semanas. 1 homem-mês (HM) ≈ 1 pessoa × 1 mês. |
| **Infra** | Docker/Kubernetes (ou Compose gerenciado), RabbitMQ (recomendado sobre Kafka nesta escala — §4), Redis, S3-compatível, cofre de segredos (Vault/AWS-GCP Secrets Manager/KMS). |

---

## 2. Análise por banco

### 2.1 Visão geral comparativa

Legenda de maturidade: ★★★ API moderna e completa · ★★ API parcial / exige burocracia · ★ pouca API pública, depender de CNAB ou agregador.

| Banco | Cód. | Portal / API | Maturidade | Autenticação típica | Boleto | PIX | Extrato | Pagamentos/TED | DDA | CNAB |
|---|---|---|---|---|---|---|---|---|---|---|
| **Inter** | 077 | developers.inter.co (API Banking PJ) | ★★★ | OAuth2 *client_credentials* + **mTLS** (cert gerado no internet banking) | ✅ Cobrança v3 (boleto+Pix híbrido) | ✅ API Pix BCB-like | ✅ | ✅ pagamento boleto/Pix/TED | ❌ público | ❌ |
| **Sicoob** | 756 | developers.sicoob.com.br | ★★★ | OAuth2 + **mTLS** (cert ICP-Brasil A1 do cooperado) | ✅ Cobrança Bancária v3 | ✅ API Pix | ✅ Conta Corrente | ✅ (Pagamentos) 🔎 | ⚠️ 🔎 | ✅ 240/400 |
| **Banco do Brasil** | 001 | developers.bb.com.br | ★★★ | OAuth2 (Basic + `gw-dev-app-key`) + **mTLS** no Pix | ✅ Cobrança v2 (registro/baixa/alteração) | ✅ API Pix v2 | ✅ Extratos | ✅ Pagamentos (lote) | ⚠️ 🔎 | ✅ 240/400 |
| **Sicredi** | 748 | developer.sicredi.com.br | ★★ | OAuth2 + **mTLS** no Pix; Cobrança com `x-api-key` + credenciais da cooperativa | ✅ Cobrança | ✅ | ⚠️ limitado 🔎 | ⚠️ 🔎 | ❌ | ✅ 240/400 |
| **Itaú** | 341 | devportal.itau.com.br | ★★★ | OAuth2 + **mTLS** (STS Itaú) + `x-itau-apikey` | ✅ | ✅ | ✅ | ✅ (Cash Management) | ⚠️ 🔎 | ✅ 240/400 |
| **Santander** | 033 | developer.santander.com.br | ★★ | OAuth2 *client_credentials* + **mTLS** + *workspace* | ✅ Collection Bill | ✅ | ✅ (Open Banking/Extrato) 🔎 | ✅ 🔎 | ❌ público | ✅ 240 |
| **Bradesco** | 237 | developers.bradesco.com.br | ★★ | **JWT assertion (RS256)** assinado com certificado + mTLS no Pix | ✅ | ✅ | ⚠️ 🔎 | ⚠️ 🔎 | ⚠️ 🔎 | ✅ 240/400 |
| **Caixa** | 104 | api.caixa.gov.br (programas fechados) | ★ | Credenciamento + mTLS; fluxos por convênio | ⚠️ SIGCB/Cobrança 🔎 | ✅ (Pix via convênio) 🔎 | ❌ amplamente via arquivo | ⚠️ | ❌ | ✅ **240 (SIGCB)** |
| **Cresol** | 133 | Portal limitado; maior parte por CNAB/Internet Banking | ★ | Certificado / arquivo | ✅ via CNAB | ⚠️ 🔎 | ⚠️ OFX/CNAB | ⚠️ | ❌ | ✅ 240/400 |
| **Credis** | — | Pouca documentação pública 🔎 | ★ | A confirmar | ⚠️ | ⚠️ | ⚠️ OFX/CNAB | ⚠️ | ❌ | ✅ |

> 🔎 **Regra de ouro:** onde a tabela mostra "⚠️/🔎", considerar **CNAB/OFX como contingência** e **agregador como alternativa**; não assumir API.

### 2.2 Detalhe por banco

> Os endpoints abaixo representam os **padrões dos portais** e servem como orientação de desenho; confirmar URL de sandbox/produção e escopos exatos (🔎).

#### Inter (077) — *recomendado como 1º banco*
- **Auth:** `POST https://cdpj.partners.bancointer.com.br/oauth/v2/token` com `client_id`, `client_secret`, `grant_type=client_credentials`, `scope=…` + **certificado cliente mTLS** (par `.crt`/`.key` gerado pelo cliente no portal). Token ~1 h. Escopos por produto (ex.: `boleto-cobranca.read/write`, `extrato.read`, `pagamento-boleto.write`, `cob.read/write`, `pix.read/write`, `webhook.read/write`) 🔎.
- **Cobrança:** `/cobranca/v3/cobrancas` (emitir boleto com Pix embutido — "boleto híbrido"), `GET …/{codigoSolicitacao}`, `POST …/{codigoSolicitacao}/cancelar`, PDF em `…/pdf`, webhook de cobrança em `/cobranca/v3/cobrancas/webhook`.
- **Pix:** API Pix padrão BCB (`/pix/v2/cob`, `/cobv`, `/pix`, `/webhook/{chave}`).
- **Extrato:** `/banking/v2/extrato` (período, paginação), saldo, extrato PDF.
- **Pagamentos:** pagamento de boleto/DARF, Pix (chave/manual), TED, com consulta e agendamento 🔎.
- **Webhooks:** nativos para cobrança e Pix (mTLS no callback 🔎).
- **Homologação:** conta PJ real é necessária; há ambiente de teste limitado 🔎. Fricção baixa.
- **Limites:** rate limit por aplicação; janelas de extrato (máx. ~90 dias por chamada) 🔎.

#### Sicoob (756) — *cooperativa, 2º banco*
- **Particularidade cooperativa:** o cliente é **cooperado** de uma **cooperativa singular** (ex.: 3xxx) ligada ao **Bancoob/Sicoob**; a API usa `numeroContrato`/`numeroCliente` e `cooperativa`. O onboarding do cliente exige que a cooperativa habilite o **contrato de cobrança** e as APIs do cooperado — **etapa operacional por cliente** (não apenas técnica).
- **Auth:** OAuth2 *client_credentials* contra o Keycloak do Sicoob (`https://auth.sicoob.com.br/auth/realms/cooperado/protocol/openid-connect/token`) com `client_id` do app criado no portal **+ certificado digital ICP-Brasil (e-CNPJ A1) via mTLS** 🔎. APIs em `https://api.sicoob.com.br/…` com header `client_id`.
- **Cobrança Bancária v3:** `POST /cobranca-bancaria/v3/boletos` (inclusão em lote), `GET …/boletos` (consulta), `PATCH …/boletos/{nossoNumero}/baixa|prorrogacao`, `…/boletos/segunda-via` (PDF), `…/boletos/faixas-nosso-numero`, `…/movimentacoes` (liquidações/baixas — base para conciliação).
- **Pix:** API Pix BCB (`/pix/api/v2/cob|cobv|pix|webhook`) 🔎.
- **Conta corrente:** extrato e saldo (`/conta-corrente/v4/extrato/{mes}/{ano}`) 🔎.
- **Pagamentos:** API de pagamentos (boleto/Pix/tributos) 🔎.
- **CNAB:** 240 (padrão 756) e 400 — fallback sólido, retorno por SFTP/portal.
- **Limitações:** exige certificado por cooperado; mudanças de versão (v2→v3) forçaram migrações; limite de lote.

#### Banco do Brasil (001)
- **Auth:** `POST https://oauth.bb.com.br/oauth/token` (`grant_type=client_credentials`, `Authorization: Basic base64(client_id:client_secret)`, `scope`). Chamadas exigem `gw-dev-app-key` (query) além do Bearer. Pix: **mTLS** obrigatório 🔎.
- **Cobrança v2:** `POST /cobrancas/v2/boletos` (registro), `GET …/{id}`, `POST …/{id}/baixar`, `PATCH …/{id}` (alterar vencimento/desconto), `GET …/boletos?…` (listar) 🔎. Requer **convênio de cobrança** ativo (`numeroConvenio`, `numeroCarteira`, `numeroVariacaoCarteira`).
- **Pix:** `/pix/v2/cob`, `/cobv`, `/pix`, `/webhook`.
- **Extratos:** `/extratos/v1/conta-corrente/agencia/{ag}/conta/{cc}` (paginação por `numeroPaginaSolicitacao`) 🔎.
- **Pagamentos:** API de Pagamentos em lote (boleto, transferência, guias) — modelo remessa/processamento assíncrono 🔎.
- **Homologação:** *sandbox* público com dados fictícios; produção exige habilitação da aplicação pelo gerente.
- **CNAB:** 240/400 ainda muito usado e estável.

#### Sicredi (748) — *cooperativa*
- **Particularidade:** hierarquia **cooperativa → posto → beneficiário**; cobrança usa `codigoBeneficiario`, `cooperativa`, `posto`. Credenciais da API de cobrança são geradas **no Internet Banking pelo cooperado** (chave de acesso), não só no portal do desenvolvedor 🔎.
- **Auth Cobrança:** `POST /auth/openapi/token` (grant `password` com `username=beneficiario+cooperativa`, `password=código de acesso`) + header `x-api-key` e `context: COBRANCA` 🔎. **Pix:** OAuth2 *client_credentials* + mTLS.
- **Cobrança:** `/cobranca/boleto/v1/boletos` (emitir, consultar, baixar, alterar vencimento), liquidados do dia `/boletos/liquidados/dia` 🔎.
- **Extrato:** cobertura via API é mais restrita → **OFX/CNAB ou Open Finance** como caminho 🔎.
- **Limitações:** rate limit baixo; diferenças entre cooperativas (centrais) podem existir.

#### Itaú (341)
- **Auth:** `POST https://sts.itau.com.br/api/oauth/token` com **mTLS** (certificado emitido via portal) + `client_id/secret`, header `x-itau-apikey` e `x-itau-correlationID` nas chamadas 🔎.
- **Cobrança/Boleto:** `/cash_management/v2/boletos` (inclusão, consulta, baixa, alteração); **Boleto com Pix**.
- **Pix:** API Pix BCB (`/pix_recebimentos/v2/…`) 🔎.
- **Extrato/Saldo:** `/conta_corrente/…` (Cash Management) 🔎.
- **Pagamentos:** `/pagamentos/…` (boleto, tributos, TED, Pix) 🔎.
- **Particularidades:** forte segregação sandbox/produção; onboarding via gerente de contas; documentação por produto.

#### Bradesco (237)
- **Auth:** **JWT Bearer assertion**: o cliente assina um JWT (RS256) com sua chave privada e troca em `POST …/auth/server/v1.1/token` (`grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer`) 🔎. Pix com mTLS.
- **Cobrança:** `/boleto/cobranca-registro/v1/cobranca` (registro), baixa/alteração por endpoints separados 🔎.
- **Pix:** API Pix BCB.
- **Extrato:** disponibilidade restrita/por contrato → muitas empresas ainda usam **CNAB/OFX** 🔎.
- **Particularidade:** cadastro de **chave pública no portal** e vínculo com o "Net Empresa".

#### Santander (033)
- **Auth:** `POST https://trust-open.api.santander.com.br/auth/oauth/v2/token` (client_credentials + **mTLS**) 🔎. Conceito de **Workspace** (`/collection_bill_management/v2/workspaces/{id}/bank_slips`).
- **Cobrança:** *Collection Bill Management* (boleto, Pix, bank_slips, consulta, protesto, baixa) 🔎.
- **Pix:** API Pix BCB.
- **Extrato/pagamentos:** parcialmente cobertos, em alguns casos via Open Banking 🔎.
- **Particularidade:** registro de workspace e *callbacks* configurados por workspace.

#### Caixa (104)
- **Realidade:** API pública menos aberta; muitos fluxos por **convênio** e **credenciamento**. O padrão histórico e estável é **CNAB 240 do SIGCB** (cobrança registrada) e remessas por canal (Conectividade Social, SFTP).
- **Recomendação:** tratar como **CNAB-first**, com Pix/API apenas se o cliente tiver convênio liberado 🔎. Bom candidato a **agregador**.

#### Cresol (133 — Confederação) e Credis — *cooperativas de menor porte*
- **Particularidades:** Estrutura central/singular; **documentação de API pública limitada**; o caminho mais confiável é **CNAB 240/400 (cobrança), OFX/arquivo de extrato** e, para Pix/pagamentos, **agregador ou Open Finance** 🔎. Cada cooperativa singular pode ter *layout* e prazos próprios.
- **Recomendação:** não prometer funcionalidades ao cliente antes de **POC com credenciais reais** da cooperativa. Entrar na fase 3, atrás do contrato Mooduo, via agregador/CNAB.

### 2.3 Formatos e protocolos

| Mecanismo | Quando usar | Observações |
|---|---|---|
| **REST/JSON + OAuth2** | Padrão para Inter, Sicoob, BB, Itaú, Santander | Tokens curtos, *rate limit*, paginação variável |
| **mTLS (cert. cliente)** | Quase todos para Pix e produção | Certificado por **CNPJ**; renovação anual; testar cadeia ICP-Brasil |
| **JWT assertion** | Bradesco | Rotação de par de chaves |
| **CNAB 240/400** | Cobrança/pagamento onde não há API; retorno de liquidação | Layouts da Febraban com **variações por banco** (campos 'convênio', carteira, espécie) |
| **OFX** | Extrato legado | Sem identificador único confiável → hash determinístico (§5) |
| **SOAP** | Raro (legados específicos, DDA em alguns canais) | Isolar no adapter |
| **Open Finance (FAPI)** | Dados (contas/extrato/saldo) e iniciação de pagamento | Exige papel regulado (ITP/TPP) ou parceiro — §6 |

---

## 3. Catálogo de funcionalidades — fluxos técnicos

### 3.1 PIX

#### Recebimento / cobrança (cob e cobv) — padrão API Pix do BCB
1. `PUT /cob/{txid}` (imediata) ou `PUT /cobv/{txid}` (com vencimento, multa/juros/desconto) → retorna `pixCopiaECola`/`location`.
2. Mooduo gera **QR Code** (BR Code EMV) — o repositório já tem `qrcode`.
3. Cliente paga → banco chama **webhook** `POST /pix` (registrado por `PUT /webhook/{chave}`) com `endToEndId`, `txid`, `valor`, `horario`.
4. Mooduo valida origem (mTLS/IP/assinatura), **deduplica por `endToEndId`**, cria `Transaction` e dispara conciliação.
5. **Fallback de polling:** `GET /pix?inicio=&fim=` e `GET /cob/{txid}` periodicamente (webhooks são *at-least-once* e podem falhar).
6. **Devolução:** `PUT /pix/{e2eid}/devolucao/{id}`.
7. **Pix Automático** (recorrência, regulamentado pelo BCB, em operação desde 2025): `rec`/`cobr` — fase de expansão 🔎.

```mermaid
sequenceDiagram
    autonumber
    participant ERP as Mooduo (Fatura/Financeiro)
    participant GW as Gateway Bancário
    participant AD as Adapter (Banco)
    participant BK as Banco/PSP (API Pix)
    participant PAG as Pagador
    ERP->>GW: criarCobrancaPix(valor, devedor, venc, idemKey)
    GW->>GW: valida + grava PaymentOrder(PENDING) + outbox
    GW->>AD: criar cobrança (txid)
    AD->>BK: PUT /cobv/{txid} (mTLS + Bearer)
    BK-->>AD: 201 {location, pixCopiaECola}
    AD-->>GW: CobrancaCriada
    GW-->>ERP: QR / copia-e-cola
    PAG->>BK: paga via app do banco
    BK-->>GW: Webhook POST /pix {endToEndId, txid, valor}
    GW->>GW: valida origem, dedup(endToEndId), grava Transaction
    GW-->>ERP: evento pix.recebido
    ERP->>ERP: baixa título + conciliação
    Note over GW,BK: Polling GET /pix cobre webhook perdido
```

#### Pagamento Pix (saída)
- Via API do banco (Inter, BB, Itaú, Santander…): *pagamento por chave* → `POST …/pix/pagamentos` (consulta DICT → confirma → executa) 🔎. **Dois passos**: pré-validação (nome/CNPJ do favorecido) + execução com `idempotencyKey`.
- **Aprovação:** muitos bancos exigem **alçada/dupla aprovação** no portal; o Mooduo precisa modelar o estado `AWAITING_BANK_APPROVAL` 🔎.
- Resultado: assíncrono (webhook ou polling de status): `PROCESSING → CONFIRMED/FAILED/REJECTED`.

### 3.2 Boleto (emissão, registro, baixa)

| Etapa | Descrição | Pontos de atenção |
|---|---|---|
| **Geração do nosso número** | Faixa por convênio/carteira; unicidade por banco+conta | Gerar no Mooduo *ou* receber do banco (variável por banco) |
| **Registro** | API de cobrança (ou CNAB remessa 01) | **Boleto registrado obrigatório (NPC/CIP)**; falha de registro ≠ boleto válido |
| **Linha digitável / código de barras** | 47/44 dígitos; fator de vencimento | **Rollover do fator de vencimento em 22/02/2025** — reiniciou em 1000; calcular pelo método vigente (Febraban) |
| **Boleto híbrido (Pix)** | Boleto com QR Pix embutido | Inter, Itaú, Santander, Sicoob 🔎 — preferir sempre que disponível |
| **Alteração** | Prorrogação, abatimento, desconto | Muitos bancos exigem endpoints distintos |
| **Baixa** | Cancelamento antes do pagamento | **Idempotente**; baixa ≠ estorno |
| **Liquidação** | Webhook/`movimentacoes`/CNAB retorno 02/06/09/10 | Fonte de verdade para conciliação |
| **Segunda via / PDF** | Gerado pelo banco ou pelo Mooduo (WeasyPrint) | Preferir PDF do banco (conformidade visual) |

```mermaid
flowchart LR
    A[Fatura aprovada<br/>mooduo_fatura] --> B[BoletoRequest canônico]
    B --> C{Capacidade do<br/>adapter?}
    C -- API REST --> D[Registrar via API]
    C -- Só CNAB --> E[Remessa CNAB 240/400<br/>SFTP/Portal]
    D --> F[Boleto REGISTERED]
    E --> F
    F --> G{Liquidação}
    G -- Webhook --> H[Evento boleto.pago]
    G -- Polling movimentações --> H
    G -- Retorno CNAB --> H
    H --> I[Transaction + Conciliação]
    F --> J[Baixa/Cancelamento]
```

### 3.3 Extrato

- **API:** pull por período/paginação (Inter, BB, Itaú, Sicoob). **Janela deslizante** com *overlap* de 2–3 dias para capturar lançamentos tardios.
- **Open Finance:** `GET /accounts/{id}/transactions` — exige consentimento do titular.
- **OFX/CNAB 240 (extrato):** parser isolado, normalização para modelo canônico.
- **Chave de idempotência do lançamento:** `hash(bankAccountId, data, valor, tipo, descrição normalizada, saldoApós, nºdocumento, sequência)` quando o banco não fornece ID estável; usar ID do banco quando houver.
- **Saldo:** conferir `saldo_final = saldo_inicial + Σ lançamentos` por dia (verificação de integridade).

### 3.4 DDA (Débito Direto Autorizado)

- **Natureza:** o DDA consulta, na **CIP**, os boletos emitidos **contra o CNPJ do cliente** (contas a pagar). Não é uma API universal: **disponibilidade por banco**, geralmente **por contrato/canal** e muitas vezes só no Internet Banking ou **via CNAB (arquivo DDA)** 🔎.
- **Estratégia em camadas:**
  1. API do banco, se existir (Itaú/Bradesco/Sicoob/BB — validar) 🔎.
  2. **Arquivo/retorno DDA** (CNAB) via SFTP/portal.
  3. **Agregador** especializado (Tecnospeed, Celcoin…) 🔎.
- **Fluxo:** sincronizar `DDA_Title` → classificar (fornecedor por CNPJ do beneficiário) → sugerir criação de **conta a pagar** em `mooduo_financeiro` → aprovação → pagamento (§3.5).
- **Risco:** é a funcionalidade **de maior incerteza**; entrar só depois do MVP.

### 3.5 Pagamentos (TED / Pix / boleto / tributos)

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> PENDING_APPROVAL: submeter
    PENDING_APPROVAL --> APPROVED: alçada Mooduo OK
    PENDING_APPROVAL --> REJECTED: reprovado
    APPROVED --> SENT_TO_BANK: adapter.enviar(idemKey)
    SENT_TO_BANK --> AWAITING_BANK_APPROVAL: banco exige token/aprovação
    AWAITING_BANK_APPROVAL --> PROCESSING
    SENT_TO_BANK --> PROCESSING
    PROCESSING --> CONFIRMED: webhook/polling OK
    PROCESSING --> FAILED: erro definitivo
    PROCESSING --> UNKNOWN: timeout (não reenviar!)
    UNKNOWN --> CONFIRMED: reconciliação por consulta
    UNKNOWN --> FAILED: confirmado inexistente
    CONFIRMED --> [*]
    FAILED --> [*]
    REJECTED --> [*]
```

> **Regra crítica:** estado `UNKNOWN` (timeout após envio) **nunca** dispara reenvio automático. Resolve-se por **consulta de status** com a mesma `idempotencyKey`/`endToEndId`. Duplicidade de pagamento é o pior defeito possível desse sistema.

- **TED:** envio por API de pagamentos ou **CNAB 240 de pagamentos (remessa de fornecedores)**; retorno assíncrono. Respeitar **janela e cut-off** do SPB.
- **Segregação de funções:** quem cria ≠ quem aprova (preparar o terreno com o controle de acesso por grupos já existente no Mooduo — `docs/CONTROLE_DE_ACESSO.md`).

### 3.6 Recebimentos
Boleto (liquidação), Pix (webhook), TED/DOC recebidos (extrato). Todos viram `Transaction` de crédito com **referência cruzada** ao título (via `nossoNumero`, `txid`, `endToEndId`, CNPJ pagador, valor).

### 3.7 Conciliação bancária

```mermaid
flowchart TD
    A[Transactions do extrato<br/>status: UNMATCHED] --> B[Regra 1: ID forte<br/>txid / nossoNumero / endToEndId]
    B -- match --> Z[ConciliationRecord<br/>AUTO · confiança 1.0]
    B -- sem match --> C[Regra 2: valor + data ±N dias<br/>+ CNPJ/CPF pagador]
    C -- 1 candidato --> Z2[AUTO · confiança 0.9]
    C -- N candidatos --> D[Regra 3: pontuação<br/>nome similar, fatura, parcela]
    D -- score ≥ limiar --> Z3[SUGGESTED]
    D -- score baixo --> E[Fila de revisão manual]
    E --> F[Usuário confirma / divide / agrupa]
    Z --> G[Baixa do título + lançamento contábil]
    Z2 --> G
    Z3 --> F
    F --> G
    G --> H[Aprende regra<br/>sugestão futura]
```

- **Cenários:** 1:1, 1:N (um crédito paga várias faturas), N:1, **tarifas** bancárias, **juros/multa/desconto** (diferença de valor), estorno/devolução, transferência entre contas próprias.
- **Princípio:** conciliação **nunca altera** a `Transaction` bancária (imutável); cria `ConciliationRecord` ligando-a a títulos. Desconciliar = marcar o record como revogado (trilha de auditoria).
- **Integração com o existente:** `mooduo_financeiro` (plano de contas padrão) e `mooduo_fatura` (títulos). Os lançamentos contábeis nascem na conciliação confirmada.

---

## 4. Arquitetura proposta

### 4.1 Visão geral

```mermaid
flowchart TB
    subgraph Mooduo["Mooduo (nuvem)"]
        UI[Web / API<br/>FastAPI] --> DOM[Domínio: Fatura · Financeiro · Contas a pagar/receber]
        DOM --> APP[Bank Application Service<br/>comandos e consultas]
        APP --> GW[**Bank Gateway**<br/>contrato canônico + registro de capacidades]
        GW --> OUT[(Outbox · PostgreSQL)]
        OUT --> MQ[[RabbitMQ<br/>filas por banco + DLQ]]
        MQ --> W[Workers<br/>por banco/conexão]
        W --> STR[Strategy:<br/>Retry · RateLimit · CircuitBreaker]
        STR --> AD1[Adapter Inter]
        STR --> AD2[Adapter Sicoob]
        STR --> AD3[Adapter BB]
        STR --> ADN[Adapter CNAB / OFX]
        STR --> ADA[Adapter Agregador]
        WH[Webhook Receiver<br/>endpoint público + mTLS/WAF] --> INB[(Inbox · dedup)]
        INB --> MQ
        SCH[Scheduler polling<br/>extrato, status, boletos] --> MQ
        W --> DB[(PostgreSQL<br/>modelo canônico)]
        VAULT[(Secrets Manager / KMS / HSM)]
        W -. credenciais .-> VAULT
        OBS[Observabilidade<br/>OTel · Prometheus · Loki]
    end
    AD1 & AD2 & AD3 --> BANCOS[(APIs dos bancos)]
    ADN --> SFTP[(SFTP/portais CNAB)]
    ADA --> AGG[(Tecnospeed · Celcoin · Pluggy)]
    BANCOS --> WH
    DOM -. sincroniza .-> SYNC[mooduo_sync → nó local]
```

### 4.2 Padrão Adapter + Strategy + registro de capacidades (resposta à pergunta 1)

**Princípio:** o domínio fala com **portas** (interfaces) por *capacidade*, nunca com banco.

```python
# mooduo/addons/mooduo_banco/portas.py  (proposta)
class CobrancaPort(Protocol):
    def registrar_boleto(self, conn, req: BoletoRequest, *, idem: str) -> BoletoRegistrado: ...
    def baixar_boleto(self, conn, ref: BoletoRef, *, idem: str) -> None: ...
    def consultar_boleto(self, conn, ref: BoletoRef) -> BoletoStatus: ...

class PixPort(Protocol):
    def criar_cobranca(self, conn, req: PixCobRequest, *, idem: str) -> PixCobranca: ...
    def listar_recebidos(self, conn, desde: datetime, ate: datetime) -> Iterable[PixRecebido]: ...
    def pagar(self, conn, req: PixPagamento, *, idem: str) -> PagamentoStatus: ...
    def registrar_webhook(self, conn, chave: str, url: str) -> None: ...

class ExtratoPort(Protocol):
    def obter(self, conn, conta, ini: date, fim: date) -> Iterable[LancamentoBancario]: ...
    def saldo(self, conn, conta) -> Saldo: ...

class PagamentoPort(Protocol):   # TED / boleto / tributo
    def enviar(self, conn, ordem: PaymentOrderDTO, *, idem: str) -> PagamentoStatus: ...
    def consultar(self, conn, ref) -> PagamentoStatus: ...

class DDAPort(Protocol):
    def sincronizar(self, conn, desde: datetime) -> Iterable[TituloDDA]: ...
```

- **Adapter por banco** implementa **apenas as portas que o banco suporta** e declara em um **manifesto de capacidades** (YAML, padrão já usado no repositório — ver `mooduo_fiscal_br/emissor/config/autorizadores.yaml`):

```yaml
# adapters/sicoob/capabilities.yaml
banco: "756"
protocolos: [rest, cnab240]
capacidades:
  cobranca: {registrar: api, baixar: api, consultar: api, fallback: cnab240}
  pix:      {cobranca: api, recebidos: api+webhook, pagar: api}
  extrato:  {modo: api, janela_max_dias: 90}
  pagamento: {ted: api, boleto: api}
  dda:      {modo: indisponivel}
auth: {tipo: oauth2_mtls, token_ttl_s: 300}
rate_limit: {rps: 5, burst: 10}
```

- **Strategy** é usada em três pontos: (a) *autenticação* (`OAuth2MTLS`, `JWTAssertion`, `BasicKey`), (b) *transporte* (`REST`, `CNAB-SFTP`, `OFX-Upload`), (c) *política de resiliência* (retry/backoff, rate limit, breaker) — todos **injetáveis por conexão**.
- **Modelo canônico** (DTOs próprios) + **mappers** isolados por banco. Erros dos bancos são mapeados para uma **taxonomia única** (`TRANSIENT`, `RATE_LIMITED`, `AUTH`, `VALIDATION`, `BUSINESS_REJECTED`, `UNKNOWN_OUTCOME`).
- **Testes de contrato:** uma suíte única parametrizada roda contra **cada adapter** (com *VCR/fixtures* gravadas do sandbox) garantindo conformidade com as portas. **Adicionar banco = passar na suíte.**
- **Degradação graciosa:** se a API cair, o gateway pode rotear para o `fallback` (ex.: boleto por CNAB) conforme o manifesto.
- **Feature flags** por tenant/banco/capacidade para liberação gradual.

### 4.3 Multi-tenancy

| Camada | Estratégia |
|---|---|
| **Dados** | Schema único com `tenant_id` + `company_id` em **toda** tabela, **Row-Level Security (RLS) do PostgreSQL** como cinto de segurança além do filtro na aplicação (o ORM do Mooduo já é multi-empresa). Índices começando por `tenant_id`. |
| **Credenciais** | Por `BankConnection`: segredos no cofre sob caminho `tenant/{t}/company/{c}/conn/{id}`; **envelope encryption** (DEK por conexão, KEK no KMS). Nunca no banco em claro. |
| **Isolamento de falha** | Filas e *rate limiters* **por conexão** (um cliente com certificado vencido não trava os demais; evita *noisy neighbor* sobre o limite de API compartilhado do mesmo *app* do banco). |
| **Cota de API** | Dois modelos: **(A) app do cliente** (cada cliente cria seu app no portal do banco — limite isolado, mais atrito) ou **(B) app único do Mooduo** quando o banco permite parceria/multi-cliente (menos atrito, limite compartilhado). **Recomendação:** A para bancos que exigem certificado do cooperado (Sicoob, Inter); B quando houver programa de parceiros. 🔎 |
| **IP fixo** | Saída por NAT com IP estático para *whitelist* nos bancos que exigem. |
| **Offboarding** | Revogação em cascata: tokens, webhooks, segredos, retenção legal dos dados (§6). |

### 4.4 Filas: RabbitMQ vs Kafka

| Critério | RabbitMQ | Kafka |
|---|---|---|
| Volume previsto (≤ ~10 msg/s sustentado, pico ~100/s) | ✅ sobra | Superdimensionado |
| Roteamento por banco/conexão, prioridade, TTL, DLQ | ✅ nativo | Exige desenho adicional |
| Reprocessamento histórico (*replay*) | ⚠️ limitado | ✅ forte |
| Complexidade operacional | Baixa | Alta |
| **Recomendação** | **✅ Fase 1–2** | Reavaliar na Fase 3 só se houver necessidade de *event sourcing*/analytics em larga escala |

**Padrões obrigatórios:** **Transactional Outbox** (grava o comando e o evento na mesma transação do banco; um *relay* publica no broker) e **Inbox** (dedup de mensagens/webhooks recebidos). Evita perder/duplicar eventos entre Postgres e fila. Sem RabbitMQ no MVP é aceitável usar **fila em Postgres** (`SELECT … FOR UPDATE SKIP LOCKED`) para reduzir peças móveis — migração futura trivial por trás da mesma interface.

### 4.5 Webhooks vs polling

| Aspecto | Webhook | Polling |
|---|---|---|
| Latência | Segundos | Minutos (configurável) |
| Confiabilidade | *At-least-once*, pode falhar/atrasar | Determinístico |
| Custo/limite de API | Baixo | Consome rate limit |
| Disponibilidade | Pix e cobrança em vários bancos | Universal |

**Decisão: híbrido obrigatório.** Webhook como caminho rápido; **polling de reconciliação** (varredura por janela) como rede de segurança — nunca confiar só em webhook para dinheiro. O receptor de webhook:
1. Responde `2xx` **rápido** após gravar no *inbox* (processamento assíncrono).
2. Valida origem (mTLS do banco, allowlist de IPs, segredo/HMAC quando existir) e **rejeita** o resto.
3. Deduplica por chave natural (`endToEndId`, `codigoSolicitacao`…).
4. URL por conexão com token opaco (`/hooks/{connection_id}/{secret}`) para roteamento multi-tenant.

### 4.6 Idempotência, retry e circuit breaker

- **Idempotência em 3 níveis:**
  1. **Comando interno:** `Idempotency-Key` do cliente → tabela `idempotency_key (tenant, key, request_hash, response)` com TTL ≥ 24–72 h.
  2. **Chamada ao banco:** usar o identificador de negócio do banco como chave (`txid`, `endToEndId`, `nossoNumero`, `seuNumero`, `codigoSolicitacao`) — **gerado e persistido antes** de chamar a API, para permitir consulta posterior.
  3. **Eventos recebidos:** dedup por chave natural no inbox.
- **Retry:** backoff exponencial com *jitter* (ex.: 1s, 2s, 4s… até ~5 tentativas) **apenas para erros `TRANSIENT/RATE_LIMITED` e operações idempotentes**. **Escritas financeiras não-idempotentes: sem retry cego** — vão para `UNKNOWN_OUTCOME` e reconciliação por consulta.
- **Circuit breaker por (banco × conexão):** estados *closed → open → half-open*; abre por taxa de erro/timeout; enquanto aberto, comandos ficam na fila (não perdem), consultas devolvem estado em cache com aviso.
- **Rate limit client-side:** *token bucket* por conexão conforme o manifesto; respeitar `Retry-After`.
- **Timeouts** explícitos por operação (connect/read) e **bulkheads** (pool de workers por banco).
- **DLQ** com ferramenta de reprocessamento e alerta.

### 4.7 Gestão de segredos e certificados

- **Cofre:** HashiCorp Vault / AWS Secrets Manager / GCP Secret Manager; chaves-mestras em **KMS/HSM**.
- **Certificado A1** (arquivo .pfx/.p12 + senha): armazenado **cifrado**; carregado em memória do worker só no momento do uso; **nunca logado**; *zeroization* após uso quando possível.
- **Certificado A3** (token/smartcard): **não é utilizável em servidor** de forma prática — exigir **A1** (ou certificado mTLS emitido pelo portal do banco, como no Inter). Para cliente só com A3: orientar emissão de A1 ou usar agregador/HSM em nuvem com assinatura remota 🔎.
- **Rotação e monitoramento de vencimento:** alertas em D-60/30/15/7; telas de renovação; *health check* de conexão diário.
- **Princípio do menor privilégio:** cada worker só acessa os segredos das conexões que processa; auditoria de todo acesso ao cofre.
- **Já existente no projeto:** `cryptography` e o fluxo de certificado do módulo fiscal (`mooduo_fiscal_br`) — **reaproveitar o mesmo padrão de custódia** do certificado fiscal, estendendo-o para certificados bancários, evitando dois mecanismos de custódia.

### 4.8 Observabilidade

| Pilar | Implementação |
|---|---|
| **Logs** estruturados (JSON) | `tenant_id`, `connection_id`, `bank`, `operation`, `correlation_id`, `idempotency_key`, status HTTP, latência. **Mascarar** CPF/CNPJ/conta/tokens (redaction na origem). Reaproveitar o módulo de logs existente (`mooduo/web/logs_web.py`). |
| **Métricas** (Prometheus) | taxa de sucesso/erro por banco/operação, latência p50/p95/p99, profundidade de fila, idade da mensagem mais antiga, estado do breaker, tokens renovados, **dias para vencimento do certificado**. |
| **Traces** (OpenTelemetry) | trace ponta a ponta: UI → comando → fila → adapter → banco → webhook. |
| **Negócio** | tempo de liquidação→baixa, % conciliado automaticamente, pagamentos em `UNKNOWN`, boletos registrados sem retorno. |
| **Alertas** | SLO por banco, DLQ > 0, breaker aberto > 5 min, certificado a vencer, divergência de saldo, queda abrupta de webhooks (polling detecta). |
| **Auditoria** | trilha imutável (quem/quando/o quê) para toda ordem de pagamento e mudança de conexão. |
| **Painel de saúde por conexão** | tela "Conexões bancárias" com status, último sync, erros, pendências (alinhado ao padrão Odoo adotado no Mooduo). |

---

## 5. Modelo de dados

### 5.1 Diagrama ER

```mermaid
erDiagram
    TENANT ||--o{ COMPANY : possui
    COMPANY ||--o{ BANK_CONNECTION : "tem"
    BANK_CONNECTION ||--o{ BANK_ACCOUNT : expoe
    BANK_ACCOUNT ||--o{ TRANSACTION : registra
    BANK_ACCOUNT ||--o{ PAYMENT_ORDER : origina
    BANK_ACCOUNT ||--o{ BOLETO : emite
    BANK_CONNECTION ||--o{ DDA_TITLE : sincroniza
    TRANSACTION ||--o{ CONCILIATION_RECORD : "conciliada em"
    BOLETO ||--o{ CONCILIATION_RECORD : liquidado
    PAYMENT_ORDER ||--o{ CONCILIATION_RECORD : confirmado
    DDA_TITLE ||--o| PAYMENT_ORDER : "gera pagamento"
    BANK_CONNECTION ||--o{ WEBHOOK_EVENT : recebe
    BANK_CONNECTION ||--o{ SYNC_CURSOR : controla

    BANK_CONNECTION {
        uuid id PK
        uuid tenant_id
        uuid company_id
        string banco_codigo
        string adapter
        string ambiente "sandbox|producao"
        string status "ACTIVE|AUTH_ERROR|CERT_EXPIRING|SUSPENDED"
        string secret_ref "caminho no cofre"
        json capacidades_habilitadas
        timestamp cert_valid_until
        timestamp last_success_at
    }
    BANK_ACCOUNT {
        uuid id PK
        uuid connection_id FK
        string agencia
        string conta
        string conta_dv
        string tipo
        string moeda
        string chave_pix_principal
        string convenio_cobranca
        string carteira
        decimal saldo_atual
        timestamp saldo_em
    }
    TRANSACTION {
        uuid id PK
        uuid account_id FK
        string external_id "id do banco ou hash"
        string end_to_end_id
        date data_lancamento
        timestamp data_efetiva
        decimal valor
        string natureza "CREDITO|DEBITO"
        string tipo "PIX|TED|BOLETO|TARIFA|OUTRO"
        string descricao
        string contraparte_doc
        string contraparte_nome
        decimal saldo_apos
        string origem "API|OPENFINANCE|OFX|CNAB"
        string status_conciliacao "UNMATCHED|MATCHED|IGNORED"
    }
    PAYMENT_ORDER {
        uuid id PK
        uuid account_id FK
        string tipo "PIX|TED|BOLETO|TRIBUTO"
        decimal valor
        json favorecido
        string idempotency_key UK
        string end_to_end_id
        string status
        uuid criado_por
        uuid aprovado_por
        date data_agendada
        string erro_codigo
    }
    BOLETO {
        uuid id PK
        uuid account_id FK
        uuid titulo_id "fatura/parcela"
        string nosso_numero
        string linha_digitavel
        string codigo_barras
        string txid_pix
        decimal valor
        date vencimento
        string status "DRAFT|REGISTERED|PAID|WRITTEN_OFF|EXPIRED|REJECTED"
        decimal valor_pago
        date data_pagamento
        string pdf_ref
    }
    DDA_TITLE {
        uuid id PK
        uuid connection_id FK
        string beneficiario_doc
        string beneficiario_nome
        string linha_digitavel
        decimal valor
        date vencimento
        string status "NEW|MATCHED|SCHEDULED|PAID|DISMISSED"
        uuid payment_order_id
    }
    CONCILIATION_RECORD {
        uuid id PK
        uuid transaction_id FK
        string alvo_tipo "BOLETO|FATURA|PAYMENT_ORDER|LANCAMENTO"
        uuid alvo_id
        decimal valor_aplicado
        string metodo "AUTO_ID|AUTO_REGRA|SUGERIDO|MANUAL"
        decimal confianca
        string status "ACTIVE|REVOKED"
        uuid usuario_id
        timestamp created_at
    }
```

### 5.2 Entidades de apoio

| Entidade | Função |
|---|---|
| `WEBHOOK_EVENT` (inbox) | payload bruto, headers, `dedup_key`, status de processamento |
| `SYNC_CURSOR` | último ponto sincronizado por conta/recurso (evita reprocessar e permite *overlap*) |
| `OUTBOX_MESSAGE` | comandos/eventos pendentes de publicação |
| `IDEMPOTENCY_KEY` | chave + hash do request + resposta |
| `BANK_AUDIT_LOG` | trilha imutável (append-only) |
| `CNAB_FILE` | arquivo remessa/retorno (hash, layout, linhas, status) |

### 5.3 Regras de integridade

- `TRANSACTION` **imutável** (correções por lançamento de ajuste); unicidade `(account_id, external_id)`.
- `PAYMENT_ORDER.idempotency_key` **UNIQUE** por tenant.
- Valores em `NUMERIC(18,2)` (nunca float); datas em UTC com `data_lancamento` (contábil) separada de `data_efetiva`.
- RLS por `tenant_id`; campos sensíveis (documento da contraparte, conta) criptografados em nível de coluna quando justificável (LGPD).
- Integração com o ORM/sync do Mooduo: tabelas bancárias **só existem na nuvem**; o nó local recebe projeções (`status do título`, `conciliado`) via `mooduo_sync`.

---

## 6. Segurança e conformidade

### 6.1 Quadro regulatório

| Tema | Norma / referência | Implicação para o Mooduo |
|---|---|---|
| **Pix** | Resolução BCB nº 1/2020 e Manual de Padrões/Segurança do Pix; API Pix (BCB) | Seguir padrões de API, segurança de webhooks, devolução (MED) e prazos. O Mooduo é **cliente da API** do PSP do usuário. |
| **Open Finance** | Resolução Conjunta nº 1/2020 (e normas subsequentes), padrão **FAPI** | **Coletar dados** (contas, extratos) exige ser **TPP/ITD regulado** ou usar **parceiro regulado** (Pluggy, Belvo etc.). **Iniciar pagamento** exige **ITP autorizado pelo BCB** ou parceiro — **não fazer por conta própria sem autorização**. |
| **Instituição de pagamento** | Lei 12.865/2013 e Res. BCB 80/2021 | **Não** manter saldo de terceiros, **não** liquidar/guardar recursos, **não** ser a conta de passagem. Se produto evoluir para isso (ex.: conta digital, split de pagamento), é **outro projeto regulatório**. |
| **PLD/FT** | Lei 9.613/1998; Circ. BCB 3.978 | Aplica-se a instituições reguladas; o Mooduo deve ainda **apoiar o cliente** (logs, relatórios). Se atuar como IP/agregador, passa a ser obrigado. |
| **Segurança cibernética** | Res. CMN 4.893 / Res. BCB 85 (para os bancos) | Bancos exigem de fornecedores/terceiros evidências (questionários, pentest, due diligence). Preparar **dossiê de segurança** para homologações. |
| **LGPD** | Lei 13.709/2018 | Ver §6.2. |
| **Boleto** | Febraban/CIP (NPC), Circular BCB 3.598 etc. | Registro obrigatório, regras de fator de vencimento, DDA, protesto. |
| **Fiscal/Contábil** | Retenção de documentos (5–10 anos) | Retenção dos extratos/ordens conforme obrigação contábil; conflito com direito ao esquecimento → base legal de **obrigação legal**. |

> 🔎 **Validar com jurídico especializado em direito financeiro** o enquadramento do produto **antes de lançar pagamentos** (Fase 2) e **antes de Open Finance** (Fase 3). Não substitui parecer legal.

### 6.2 LGPD

- **Papéis:** o cliente é **controlador**; o Mooduo é **operador** (DPA/cláusulas contratuais). Dados de terceiros (pagadores/favorecidos) estão dentro do tratamento do controlador.
- **Base legal:** execução de contrato / obrigação legal / legítimo interesse (contraparte). **Open Finance**: **consentimento** do titular da conta, com finalidade, prazo (máx. 12 meses, renovável) e revogação.
- **Minimização:** guardar só o necessário; **retenção configurável** por tenant; anonimização em *logs* e ambientes não produtivos.
- **Direitos do titular:** exportar/excluir/anonimizar (respeitando retenção legal).
- **Segurança:** criptografia em trânsito (TLS 1.2+/mTLS) e em repouso; RBAC com segregação de função; trilha de auditoria; **notificação de incidente** (ANPD — 3 dias úteis como referência regulatória vigente 🔎).
- **Operadores/subprocessadores:** agregadores e provedores de nuvem entram na lista de subprocessadores informada ao cliente.

### 6.3 Certificados digitais

| Tipo | Uso | Recomendação |
|---|---|---|
| **A1 (arquivo, 1 ano)** | mTLS/assinatura em servidor | **Padrão.** Cifrar, rotacionar, alertar vencimento. |
| **A3 (token/cartão)** | Assinatura presencial | **Inviável em servidor**; pedir A1 ou usar HSM/assinatura remota/agregador. |
| **Certificado do portal do banco** (ex.: Inter) | mTLS da aplicação | Gerado pelo cliente; tratar como segredo de mesmo nível. |
| **Cadeia ICP-Brasil** | Validação | Manter *trust store* atualizado (ACs raiz) — falha silenciosa comum em renovação. |

**Custódia de certificado de terceiros é o maior vetor de risco de segurança do projeto**: um vazamento permite operar a conta bancária do cliente. Exigir: cofre + KMS, acesso auditado, sem export, *break-glass* controlado, **pentest** antes do GA e **seguro cyber** avaliado.

### 6.4 Segregação de ambientes

- **Ambientes:** `dev` → `sandbox/homolog` → `produção`, com **contas, segredos, filas e bancos separados**; **nenhum dado real fora de produção**; *seed* sintético.
- **Conexão tem `ambiente`** explícito; um adapter **recusa** operar em produção se a conexão estiver marcada como sandbox (e vice-versa).
- **Rede:** workers bancários em *subnet* privada, egress via NAT com IP fixo; webhook receiver isolado atrás de WAF/API gateway.
- **CI/CD:** testes de contrato com *fixtures* gravadas; **nunca** chaves de produção em CI; *deploy* de adapters com *canary* por tenant.
- **Acesso humano:** produção só por *bastion*/just-in-time, MFA, sessão gravada.

---

## 7. Comparativo: API direta vs. agregadores

> Valores são **ordens de grandeza para planejamento** (assunção declarada), a **confirmar com propostas comerciais**.

### 7.1 Aggregadores avaliados

| Fornecedor | Foco | Pontos fortes | Pontos de atenção |
|---|---|---|---|
| **Tecnospeed** (PlugBoleto, PlugPix, PlugPagamentos…) 🔎 | Cobrança/CNAB/Pix/pagamentos multibanco | Forte em **boleto multibanco**, **CNAB**, cooperativas e bancos "difíceis"; produto nacional maduro | Modelo comercial por convênio/volume; menor foco em Open Finance |
| **Celcoin** 🔎 | BaaS/infra de pagamentos, boletos, Pix, DDA, contas | Cobre **DDA**, pagamentos e emissão; pode atuar como **instituição regulada** | Pode exigir o cliente **abrir conta/ser parceiro Celcoin**; dependência de custódia |
| **Pluggy** 🔎 | **Open Finance** (dados e iniciação) | Extrato/saldo unificado, conectores, sandbox bom, regulado | Foco em dados/iniciação; **não** substitui cobrança registrada |
| **Belvo** 🔎 | Open Finance (LatAm) | API de dados e pagamentos recorrentes | Validar **cobertura Brasil atual** e continuidade de produto |

### 7.2 Matriz de decisão

| Critério | **API direta** | **Agregador** | Veredito |
|---|---|---|---|
| **Custo por transação** | Mais baixo (só tarifas do banco) | Mais alto (fee por boleto/consulta/conexão + mensalidade) | Direta vence em volume |
| **Custo inicial / fixo** | Alto (engenharia + homologação por banco) | Baixo | Agregador vence no início |
| **Cobertura (10 bancos)** | Depende de cada banco; cooperativas fracas | **Ampla**, inclusive cooperativas e CNAB | Agregador vence na cauda |
| **Time-to-market (1º banco)** | 6–10 semanas | 2–4 semanas | Agregador |
| **Time-to-market (10 bancos)** | 12–14 meses | 4–6 meses | Agregador |
| **Manutenção / mudanças de API** | Nossa (cada banco muda sem aviso) | Do fornecedor (diluída) | Agregador |
| **Controle, latência, features avançadas** | Total (webhooks, boleto híbrido, Pix Automático no dia 1) | Limitado ao roadmap do fornecedor | Direta |
| **Risco de dependência / *lock-in*** | Baixo | **Alto** (preço, SLA, descontinuação) | Direta |
| **Risco regulatório** | Do Mooduo (custódia de credencial) | **Parcialmente transferido** (fornecedor regulado) | Agregador (com *due diligence*) |
| **Dados/Privacidade (LGPD)** | Controle total | Novo subprocessador + transferência | Direta |
| **Segurança de certificados** | Mooduo guarda certificado | Fornecedor guarda/assina | Depende de maturidade do fornecedor |

### 7.3 Recomendação (resposta à pergunta 2): **estratégia híbrida por capacidade**

```mermaid
flowchart LR
    G[Bank Gateway<br/>contrato único] --> D{Estratégia<br/>por banco × capacidade}
    D -->|Alto volume + boa API| A1[Adapter DIRETO<br/>Inter · Sicoob · BB · Sicredi · Itaú]
    D -->|Sem API / DDA / cooperativa fraca| A2[Adapter AGREGADOR<br/>Tecnospeed / Celcoin]
    D -->|Dados / extrato de qualquer banco| A3[Adapter OPEN FINANCE<br/>Pluggy via parceiro regulado]
    D -->|Contingência| A4[Adapter CNAB / OFX]
```

- **Direto onde compensa:** bancos que concentram volume da base e têm API boa (custo/transação, controle, webhooks).
- **Agregador onde dói:** Caixa, Cresol, Credis, DDA, e **contingência** de qualquer banco.
- **Mitigação de *lock-in*:** o agregador é só mais um adapter; a decisão é **reversível por conexão** sem mudar o domínio. **Nunca** expor modelos do agregador ao domínio.
- **Decisão de negócio pendente:** repasse de custos do agregador ao cliente (pacote/por transação).

---

## 8. Roadmap em fases

### 8.1 Ordem de implementação dos bancos e justificativa (pergunta 3)

| Ordem | Banco | Por quê |
|---|---|---|
| **1º** | **Inter** | Melhor DX (docs, sandbox, webhooks, boleto híbrido, certificado autoatendido). **Reduz atrito para aprender e validar o padrão canônico.** |
| **2º** | **Sicoob** | Alta penetração em **PMEs e agro/interior** (perfil de varejo/serviços do Mooduo); exercita o **caso cooperativa** (contrato, cooperado, certificado A1) — risco de arquitetura retirado cedo. |
| **3º** | **Banco do Brasil** | Maior base de clientes PJ; API robusta; exige convênio (processo burocrático — começar o credenciamento **na Fase 1**, em paralelo). |
| **4º** | **Sicredi** | Segunda grande cooperativa; reaproveita aprendizado Sicoob, mas com credenciais por cooperado. |
| **5º** | **Itaú** | Grande base e API sólida, porém onboarding formal/comercial. |
| **6º** | **Santander** | API moderna, workspace; menor prioridade pela base-alvo. |
| **7º** | **Bradesco** | Auth JWT própria e cobertura de extrato mais restrita; deixar para quando o motor estiver maduro. |
| **8º+** | **Caixa, Cresol, Credis** | Documentação/API limitada → **agregador/CNAB**; validar demanda real por cliente. |

> **Critério de reordenação:** inverter para quem os **primeiros clientes** realmente usam. **Pesquisar a distribuição de bancos da carteira antes de congelar a ordem** é a decisão de maior ROI do planejamento.

### 8.2 Fases, escopo e esforço

| Fase | Duração | Escopo | Saída verificável |
|---|---|---|---|
| **Fase 0 — Fundação** | 2 sprints | Módulo `mooduo_banco`: portas, modelo canônico, `BankConnection`, cofre de segredos/certificados, outbox/inbox, idempotência, observabilidade base, suíte de contrato, telas de conexão | Conexão sandbox criada, token obtido, testes de contrato rodando |
| **Fase 1 — MVP** | 4 sprints | **Inter + Sicoob**: boleto (registrar/baixar/consultar), **Pix cobrança + recebimento (webhook+polling)**, **extrato diário**, conciliação **por ID forte** (txid/nossoNumero), tela de conciliação manual, alertas básicos | Cliente-piloto recebendo e conciliando boleto/Pix em produção com 2 bancos |
| **Fase 2 — Expansão** | 10 sprints | **BB, Sicredi, Itaú** (diretos); **Pagamentos** (Pix saída, TED, boleto) com alçada/aprovação; **CNAB 240/400** (remessa/retorno) como adapter; **agregador** para Caixa/Cresol/Credis; **DDA** (via agregador/CNAB); baixa/alteração de boletos; circuit breaker e painéis maduros | 5 bancos diretos + cauda via agregador; contas a pagar integradas |
| **Fase 3 — Inteligência** | 8 sprints | **Santander, Bradesco**; **conciliação automática** por regras + pontuação + aprendizado, 1:N/N:1, tarifas; **Open Finance** (dados via parceiro regulado); **Pix Automático**; relatórios de fluxo de caixa; hardening/pentest/certificações | ≥ 80 % de conciliação automática; Open Finance em produção |
| **Contínuo** | — | Evolução de APIs, suporte, novos bancos | — |

### 8.3 Esforço consolidado (pergunta 5)

Equipe-base ≈ 4,25 FTE; sprint = 2 semanas ≈ 0,46 mês corrido.

| Fase | Sprints | Semanas | Homem-mês (≈) |
|---|---|---|---|
| Fase 0 — Fundação | 2 | 4 | 3,5 |
| Fase 1 — MVP (Inter + Sicoob) | 4 | 8 | 7,5 |
| **Subtotal MVP (Fase 0+1)** | **6** | **12** | **≈ 13** |
| Fase 2 — Expansão | 10 | 20 | 17 |
| Fase 3 — Inteligência / Open Finance | 8 | 16 | 14 |
| Hardening, segurança, pentest, jurídico, documentação | 4 | 8 | 7 |
| Buffer de risco (~15 %) | — | — | 8–10 |
| **Total cobertura completa (10 bancos)** | **≈ 28–30** | **≈ 56–60** | **≈ 60–70** |

- **Com agregador cobrindo a cauda e DDA:** reduzir ~25–30 % na Fase 2/3 → **≈ 45–52 HM** (≈ 22–24 sprints), trocando esforço por custo recorrente.
- **MVP em 1 banco apenas (Inter):** ≈ 5 sprints / ≈ 10 HM.
- **Custo marginal de um banco novo** após a Fase 1 (API REST decente): **≈ 2,5–4 sprints** (1 dev sênior + QA parcial), dominado por **homologação/burocracia**, não por código. **CNAB novo:** ≈ 1–2 sprints. **Cooperativa singular nova:** ≈ 0,5–1 sprint de *onboarding* operacional.
- **Itens não-técnicos no caminho crítico:** credenciamento/convênio de cada banco (semanas a meses), parecer jurídico, DPA/contratos, due diligence de segurança exigida pelos bancos.

```mermaid
gantt
    title Roadmap Mooduo — Integrações Bancárias (sprints de 2 semanas)
    dateFormat  YYYY-MM-DD
    axisFormat  %b/%y
    section Fase 0
    Fundação (portas, cofre, outbox, observ.)   :f0, 2027-01-11, 4w
    section Fase 1 (MVP)
    Inter: boleto + Pix + extrato                :f1a, after f0, 4w
    Sicoob: boleto + Pix + extrato               :f1b, after f1a, 4w
    Conciliação por ID forte + piloto            :f1c, after f1a, 4w
    section Paralelo (não-técnico)
    Credenciamento BB / Itaú / Sicredi           :p1, 2027-01-11, 16w
    Parecer jurídico (pagamentos / Open Finance) :p2, 2027-02-08, 8w
    section Fase 2
    BB + Sicredi + Itaú                          :f2a, after f1b, 12w
    Pagamentos (Pix/TED/boleto) + alçadas        :f2b, after f1b, 10w
    CNAB + agregador (Caixa/Cresol/Credis/DDA)   :f2c, after f2a, 8w
    section Fase 3
    Santander + Bradesco                         :f3a, after f2c, 8w
    Conciliação automática + aprendizado         :f3b, after f2c, 10w
    Open Finance + Pix Automático                :f3c, after f3b, 8w
    section Hardening
    Pentest, segurança, GA                       :h1, after f3b, 6w
```

---

## 9. Riscos e mitigações (pergunta 4)

| # | Risco | Prob. | Impacto | Mitigação |
|---|---|---|---|---|
| R1 | **Vazamento de certificado/credencial de cliente** → acesso à conta bancária | Média | **Crítico** | Cofre+KMS, envelope encryption, acesso auditado, RBAC mínimo, pentest, alerta de uso anômalo, *kill switch* por conexão, seguro cyber |
| R2 | **Enquadramento regulatório** (IP/ITP) ao tocar em fundos ou iniciar pagamento Open Finance | Média | **Crítico** | Manter modelo "software que opera a conta do cliente"; parecer jurídico antes da Fase 2/3; Open Finance só via parceiro regulado |
| R3 | **Pagamento duplicado ou perdido** (timeout, retry, webhook duplicado) | Média | **Crítico** | Idempotência em 3 níveis, estado `UNKNOWN`, consulta antes de reenviar, dupla aprovação, limites/alçadas, conciliação diária |
| R4 | **Mudança unilateral de API** / descontinuação de versão | Alta | Alto | Testes de contrato contínuos contra sandbox, monitor de changelog, versionamento por adapter, *feature flag*, fallback CNAB |
| R5 | **DDA sem API pública** | Alta | Médio | Entregar via agregador/CNAB; não prometer DDA universal; Fase 2 |
| R6 | **Cooperativas (Cresol/Credis) sem documentação** | Alta | Médio | POC com credencial real antes de prometer; CNAB/agregador; escopo por cooperativa |
| R7 | **Atraso de homologação/credenciamento** | Alta | Alto (cronograma) | Iniciar processos de BB/Itaú/Sicredi na Fase 0/1 em paralelo; PMO dedicado; buffer de 15 % |
| R8 | **Webhook perdido/atrasado** → baixa não ocorre | Média | Alto | Polling de reconciliação, alerta de queda de volume, reconciliação diária por extrato |
| R9 | **Extrato sem ID estável** → duplicidade/perda de lançamentos | Média | Alto | Hash determinístico, janela com *overlap*, checagem de saldo, `SYNC_CURSOR` |
| R10 | **Certificado vencido** → conexões caem em massa | Alta | Médio | Alertas D-60/30/15/7, painel, renovação guiada, health check diário |
| R11 | **Limite de API compartilhado** (*noisy neighbor*) | Média | Médio | Rate limit/filas por conexão, app por cliente quando possível, backoff |
| R12 | **Vazamento/uso indevido de dados (LGPD)** | Baixa | Alto | Minimização, criptografia, redaction em logs, DPA, retenção, resposta a incidente |
| R13 | **Dependência de agregador** (preço, SLA, descontinuação) | Média | Médio | Adapter substituível, contrato com SLA e saída, dois fornecedores qualificados para a cauda |
| R14 | **Complexidade de conciliação** (1:N, tarifas, juros) → baixa taxa automática | Alta | Médio | Entregar por camadas (ID forte → regras → pontuação), medir % automático, UX de revisão rápida |
| R15 | **Fator de vencimento / regras CIP** (boleto rejeitado) | Baixa | Médio | Biblioteca testada com casos pós-22/02/2025, validação pré-registro |
| R16 | **Time subdimensionado / conhecimento concentrado** | Média | Alto | Documentação dos adapters, *pairing*, runbooks, ao menos 2 devs por banco |
| R17 | **Fraude** (conta comprometida do cliente enviando pagamentos) | Média | Alto | MFA, alçadas, limites diários, lista de favorecidos aprovados, detecção de anomalia, notificação |

---

## 10. Integração com o código existente do Mooduo

| Ponto | Proposta |
|---|---|
| **Novo addon** | `mooduo/addons/mooduo_banco/` (manifesto, `models.py`, `portas.py`, `adapters/<banco>/`, `gateway.py`, `conciliacao.py`, `views/`). Segue o padrão dos addons atuais. |
| **Configuração** | Capacidades por banco em YAML (padrão `autorizadores.yaml`); parâmetros em `mooduo_settings`. |
| **Títulos** | `mooduo_fatura` emite o evento `titulo.pronto_para_cobranca`; o addon bancário devolve `boleto.registrado`, `pix.recebido`, `boleto.pago`. |
| **Financeiro** | Conciliação confirmada gera lançamento em `mooduo_financeiro` (plano de contas padrão). |
| **Acesso** | Grupos próprios (`Banco/Usuário`, `Banco/Aprovador`, `Banco/Administrador`) no modelo de grupos recém-implantado. |
| **Certificados** | Reaproveitar a custódia do certificado do `mooduo_fiscal_br`; unificar em um serviço único de segredos. |
| **UI** | Telas no padrão Odoo adotado: **Conexões bancárias** (status/saúde), **Extrato**, **Conciliação** (lista + painel de sugestões), **Ordens de pagamento**, **DDA**. |
| **Sync** | Tabelas bancárias só na nuvem; `mooduo_sync` envia ao nó local apenas projeções (situação de títulos, saldo agregado). |
| **Testes** | Pasta `tests/` com suíte de contrato por adapter + fixtures gravadas (padrão atual do repositório). |

---

## 11. Recomendações finais e próximos passos

### Recomendações
1. **Adotar o Bank Gateway com portas por capacidade + manifesto de capacidades por adapter** como decisão arquitetural fundadora (ADR-001). É o que responde "N bancos sem reescrever".
2. **Estratégia híbrida:** direto para Inter/Sicoob/BB/Sicredi/Itaú; agregador para Caixa/Cresol/Credis/DDA e contingência; Open Finance via parceiro regulado.
3. **MVP enxuto e medido:** Inter + Sicoob, PIX + boleto + extrato, conciliação por ID forte. **Não** incluir pagamentos no MVP.
4. **Segurança antes de escala:** cofre/KMS, auditoria e pentest são **pré-requisito de GA**, não item de backlog.
5. **Manter o enquadramento regulatório** (software, sem custódia) e **validar com jurídico** antes de pagamentos e Open Finance.
6. **Idempotência e `UNKNOWN_OUTCOME` como invariantes** testados desde a Fase 0.
7. **Webhook + polling sempre juntos**; conciliação diária por extrato como rede de segurança.

### Próximos passos (30 dias)
| # | Ação | Responsável sugerido |
|---|---|---|
| 1 | **Levantar distribuição de bancos da carteira** (e dos 10 primeiros clientes-alvo) para confirmar a ordem da §8.1 | Produto |
| 2 | Abrir contas/credenciais **sandbox** (Inter, Sicoob, BB) e iniciar **credenciamento de produção** de BB/Itaú/Sicredi em paralelo | Produto + Ops |
| 3 | **ADR-001** (Gateway/portas), **ADR-002** (custódia de segredos), **ADR-003** (filas: Postgres → RabbitMQ) | Arquitetura |
| 4 | **POC de 1 semana:** token mTLS + `GET extrato` + `PUT cobv` no Inter e no Sicoob, para validar premissas 🔎 | Backend |
| 5 | **Solicitar propostas** Tecnospeed e Celcoin (e Pluggy) com volumes da §1; matriz de custo real | Produto + Financeiro |
| 6 | **Parecer jurídico** sobre enquadramento (IP/ITP), LGPD (DPA) e contratos | Jurídico |
| 7 | Definir **piloto** (1–2 clientes) e métricas de sucesso: % conciliado automático, tempo liquidação→baixa, incidentes de duplicidade = 0 | Produto |
| 8 | Planejar **Fase 0** (backlog, sprints, ownership por banco) | Tech Lead |

### Perguntas em aberto (precisam de decisão da liderança)
- O Mooduo cobrará **por transação/conexão** do cliente final (repasse de custo de agregador)?
- Haverá interesse em **conta digital/split de pagamentos** no futuro (muda o enquadramento regulatório)?
- Qual o **perfil de certificado** dos clientes (A1 disponível ou só A3)? Impacta onboarding e adoção.
- **SLA** prometido ao cliente para liquidação→baixa e disponibilidade das integrações?

---

### Apêndice A — Glossário rápido
**CIP/NPC** (Câmara Interbancária de Pagamentos / Nova Plataforma de Cobrança) · **DDA** (Débito Direto Autorizado) · **DICT** (diretório de chaves Pix) · **e2eId** (`endToEndId`, ID único do Pix) · **txid** (ID da cobrança Pix) · **ITP/TPP** (Iniciador de Transação de Pagamento) · **FAPI** (Financial-grade API) · **mTLS** (TLS mútuo) · **CNAB** (layout Febraban de arquivo de remessa/retorno) · **OFX** (Open Financial Exchange).

### Apêndice B — Checklist de homologação por banco (modelo)
- [ ] Contrato/convênio de cobrança ativo e dados (carteira, variação, faixa de nosso número)
- [ ] App criado no portal; escopos aprovados; ambiente (sandbox/produção)
- [ ] Certificado mTLS emitido e testado (cadeia, validade)
- [ ] IP de saída liberado (se exigido)
- [ ] Fluxos testados: registrar, consultar, baixar, liquidar, extrato, Pix cob/webhook
- [ ] Webhook registrado e validado (mTLS/origem)
- [ ] Testes de erro: 4xx/5xx, timeout, rate limit, token expirado
- [ ] Suíte de contrato verde com fixtures gravadas
- [ ] Runbook e alertas configurados
- [ ] Aceite do cliente-piloto

*Fim do documento.*
