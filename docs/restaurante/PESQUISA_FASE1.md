# Módulo de restaurante — Fase 1: pesquisa de mercado e leitura do que o Mooduo já tem

Status: **aguardando a sua confirmação da stack** antes da Fase 2 (decisão) e da Fase 3 (implementação).
Nada foi implementado.

> Observação sobre as fontes: o pedido citava referências numeradas (`[citation:n]`) que não vieram junto. Esta pesquisa usa
> fontes que consultei agora (listadas ao fim). O que não consegui confirmar está marcado como "conhecimento geral".

---

## 1. Ponto de partida: o Mooduo não é um sistema novo

| Fato do projeto | Consequência para a escolha de stack |
|---|---|
| Servidor **Python 3.12 + FastAPI**, ORM próprio, **PostgreSQL com RLS por empresa**, telas Jinja + JS simples | O pedido sugere Node/TypeScript/React; um módulo em outra linguagem viraria um sistema separado, com outro login, outro banco e outra sincronização |
| **Local-first**: nó local com outbox/relay para a nuvem (HLC, idempotência), documento de arquitetura em `docs/Mooduo_Arquitetura_Hibrida.md` | O requisito "POS offline-first" **já é da plataforma** |
| **Multi-empresa** com isolamento no banco (`company_id` + RLS) | O requisito "toda query filtra por restaurante" **já é garantido pelo banco**, não pelo código de cada tela |
| Emissor fiscal próprio (NF-e, **NFC-e**, NFS-e, CT-e, MDF-e), financeiro, estoque, catálogo de produtos | Pagamento fiscal, conta a receber e baixa de estoque não precisam ser refeitos |
| `mooduo_pos_base`, `mooduo_pos_restaurant`, `mooduo_pos_retail` existem **só como esqueleto** (`installable: false`, 1 linha de código); a arquitetura já prevê `rest.comanda`, `rest.comanda_item`, `rest.divisao_conta`, `mooduo_kds`, `mooduo_delivery`, `mooduo_self_order` | O desenho de módulos do restaurante já foi decidido; falta construir |
| `GET /api/pdv/produtos` e `/clientes` já servem carga para um caixa | Há um começo de API de terminal |
| Existe um agendador no servidor (a cada 30 s) e já implementei envio de mensagens (WhatsApp/e-mail) e API com token e idempotência no módulo de Serviços | Peças reaproveitáveis para o KDS e o delivery |

## 2. Comparativo das opções pedidas

Notas de 1 a 5 para **este** caso (restaurante brasileiro, já dentro do Mooduo). "Mercado" resume o que a pesquisa mostrou.

### Backend
| Opção | Mercado | Encaixe no Mooduo | Observação |
|---|---|---|---|
| Node.js (NestJS/Express) | comum em POS/KDS e integrações | 2 | exigiria reescrever login, ORM, RLS e sincronização em outra linguagem |
| Java Spring Boot | alta concorrência, redes grandes | 1 | peso e custo desnecessários para o porte de restaurante |
| PHP/Laravel | MVP e loja única | 1 | idem; sem ganho sobre o que existe |
| KeystoneJS | plataformas open-source de restaurante | 1 | CMS pensado para conteúdo, não para operação de salão |
| **FastAPI (stack atual)** | assíncrono, WebSocket nativo | **5** | mesma base de todos os módulos; WebSocket e tarefas em segundo plano já cabem |

### Frontend
| Opção | Mercado | Encaixe | Observação |
|---|---|---|---|
| React/Next.js | padrão de POS em tablet e KDS | 3 | exige pipeline de build novo, o front atual é Jinja + JS enxuto |
| Vue 3 | boa experiência de desenvolvimento | 2 | idem |
| React Native | app de garçom e staff | 2 | só vale se houver necessidade nativa (impressora Bluetooth, NFC) |
| **PWA leve servida pelo nó** (JS/TS pequeno, sem framework pesado) | o próprio documento de arquitetura do Mooduo prevê PWA com buffer local | **4** | funciona em tablet, mesma sessão do sistema |

### Banco e fila
| Opção | Mercado | Encaixe | Observação |
|---|---|---|---|
| **PostgreSQL** | padrão para menu, pedido e mesa | **5** | já é o banco do Mooduo |
| Redis | fila e cache do KDS | 2 | **dispensável no nó**: PostgreSQL `LISTEN/NOTIFY` + `SELECT … FOR UPDATE SKIP LOCKED` fazem o papel (o documento de arquitetura já adota isso); Redis só se for para a nuvem de rede grande |
| MongoDB | citado em projetos MERN | 1 | dados de restaurante são relacionais (item × modificador × pedido) |

### Tempo real (KDS)
| Opção | Encaixe | Observação |
|---|---|---|
| **WebSocket nativo do FastAPI/Starlette** | **5** | cumpre a regra "KDS usa WebSocket, não polling"; sem dependência nova |
| Socket.io | 2 | exige servidor Node |
| SSE (Server-Sent Events) | 3 | alternativa mais simples para telas só de leitura (painel do cliente) |
| BullMQ | 1 | é fila do ecossistema Node/Redis; aqui o outbox já cobre |

### Integrações
| Item | Mercado | Para o Brasil |
|---|---|---|
| POS prontos (Square, Toast, Clover) | recomendado integrar em vez de construir | **pouco útil aqui**: são plataformas dos EUA, sem NFC-e/SAT, TEF e regras fiscais brasileiras. O Mooduo já tem emissor de NFC-e, então o caminho é **PDV próprio dentro do Mooduo** |
| Pagamentos | Stripe, PayPal | Brasil: **Pix** é o meio dominante; gateways com Pix e QR dinâmico: Mercado Pago, Asaas, Pagar.me; Stripe Pix só em contas elegíveis/convidadas (ver fontes) |
| Delivery | Deliverect, DoorDash Drive, Uber Direct | Brasil: **iFood** (API própria) e Keeta/99Food/Rappi; Deliverect/agregadores como alternativa de uma integração só |

## 3. O que a pesquisa mostrou (com fonte)

1. **KDS offline-first, em rede local.** Cozinha tem Wi-Fi instável; o KDS deve rodar na rede local e sincronizar com a nuvem de forma assíncrona; rotear POS→KDS pela nuvem transforma qualquer queda de internet em atraso na cozinha. Atraso perceptível acima de ~500 ms no envio ao KDS. (dev.family, 2026)
2. **O KDS precisa do tipo do pedido e do prazo** (salão, retirada, delivery), não só da lista de itens, para priorizar. (dev.family)
3. **Falhas comuns de integração**: cardápio que "desvia" entre PDV e agregador (corrige-se com sincronização agendada **e** evento a cada mudança), pontos/ações duplicados por webhook reenviado (corrige-se com **chave de idempotência**, não com limite de tentativas) e KDS sem tipo de pedido. (dev.family)
4. **Para 1–3 lojas basta um PDV bem configurado**; integração completa só compensa com 10+ lojas, 2+ agregadores ou programa de fidelidade grande. (dev.family)
5. **iFood**: eventos de pedido por **polling** (`orders:polling` + `acknowledgment`, recomendado para começar) ou **webhook** (escalável). O webhook **não garante ordem**, **não tem confirmação de recebimento** e descarta o evento após ~15 minutos de falha; a recomendação oficial é manter **polling a cada 5 minutos como reconciliação**. (developer.ifood.com.br)
6. **Pix**: Pagar.me cobra 0,99% no Pix do plano Essencial; Asaas oferece QR Code dinâmico com expiração e "copia e cola" por cobrança; Stripe Pix: 1,19% para contas elegíveis ou convidadas. (documentação dos fornecedores e guia de gateways 2026 — **preços mudam, confirmar na contratação**)
7. **Offline-first em POS deixou de ser opcional**: o mercado trata como requisito, com filas locais e sincronização posterior. (artigos do setor)

## 4. Lacunas do Mooduo frente ao pedido (o que precisa ser construído)

| Pedido | Já existe | Falta |
|---|---|---|
| Cardápio, categorias, modificadores com preço, disponibilidade por horário, imagem | catálogo de produtos com imagem, grupos e tipos | modificadores/grupos de modificador, janela de horário por item, "item de cardápio" × produto |
| Pedido com máquina de estados e cancelamento condicionado | padrão de situações/transições (módulo de Serviços) | `rest.comanda` e `rest.comanda_item` com snapshot de preço |
| KDS em tempo real, por estação, timer, "bump" | nada | `kds.ticket`, estações, tela PWA, WebSocket |
| Mesas, mapa e QR | nada | mesas, QR por mesa, cardápio público com contexto da mesa |
| Pagamento, divisão de conta, gorjeta | pagamento parcial, diários, formas de pagamento, Pix/boleto na fatura | divisão por pessoa/item, gorjeta/taxa de serviço (já há a configuração `restaurante.taxa_servico`), interface de gateway |
| Impressão de comanda e recibo | impressão de OS/DANFE em PDF | abstração de impressora térmica (ESC/POS) |
| Offline no PDV | sincronização local-first do nó | buffer do terminal quando cai o nó (nível 2 do documento de arquitetura) |
| Idempotência e auditoria | `Idempotency-Key` na API de serviços, linha do tempo de OS | aplicar na criação de comanda (`client_request_id`) |

## 5. Recomendação preliminar (para a sua confirmação)

**Construir o restaurante como módulos do próprio Mooduo, em Python/FastAPI**, e não como um sistema Node/React/TypeScript à parte:

- módulos `mooduo_pos_base` → `mooduo_pos_restaurant` → `mooduo_kds` → (depois) `mooduo_self_order` e `mooduo_delivery`, como já previsto;
- KDS por **WebSocket do FastAPI** com **PostgreSQL LISTEN/NOTIFY**; Redis fica fora do nó;
- telas de POS/garçom/KDS/cliente como **PWA leve** servida pelo nó (TypeScript opcional para o buffer offline);
- pagamento: gateway por **interface** (Pix com Mercado Pago ou Asaas) e mock nos testes; fiscal pelo emissor NFC-e que já existe;
- delivery: **iFood direto** (webhook + polling de reconciliação a cada 5 min, com idempotência) e agregador depois;
- isolamento por empresa **já garantido pelo RLS**.

Isso **contraria duas das "regras críticas" do pedido** (Node/React/TypeScript; integrar POS externo em vez de construir o PDV), e eu preciso que você decida isso explicitamente.

## 6. O que preciso que você confirme

1. **Stack**: seguir o Mooduo (Python/FastAPI, recomendado) ou realmente criar um sistema Node/React/TypeScript separado?
2. **PDV**: construir o PDV dentro do Mooduo (recomendado, por causa da NFC-e) ou integrar um POS externo?
3. **Porte**: uma loja ou rede (define Redis e o isolamento)? Hoje o Mooduo já separa por empresa.
4. **Delivery**: começar com iFood direto, ou com um agregador?
5. **Pagamentos**: qual gateway Pix (Mercado Pago, Asaas, Pagar.me) para a primeira versão?
6. **Primeiro incremento**: cardápio com modificadores + comanda + KDS (recomendado), ou mesas/QR primeiro?

## Fontes consultadas
- dev.family, "Restaurant Tech Stack in 2026: POS, KDS, Loyalty, Delivery" (jul/2026): KDS offline-first, 500 ms, idempotência, menu drift, quando integrar.
- developer.ifood.com.br: guia da Order API, visão geral do webhook, fundamentos (polling × webhook, limites, reconciliação).
- docs.asaas.com (QR Code Pix dinâmico), apis.io/providers/pagar-me (preço Pix 0,99%), docs.stripe.com/payments/pix, paritydeals.com "Best Payment Gateways in Brazil 2026".
- Artigos do setor sobre POS offline-first (Medium; GitHub topics de POS open-source) e comparativos de POS 2026.
- Conhecimento geral (não verificado agora): detalhes de Toast/Square/Clover, impressoras ESC/POS, Socket.io × WebSocket, LISTEN/NOTIFY.
