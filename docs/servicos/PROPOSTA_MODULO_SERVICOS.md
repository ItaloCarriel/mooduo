# Módulo de Serviços genérico — estudo e proposta (Etapas 0 a 2)

Status: **proposta, aguardando aprovação**. Nada foi implementado. A Etapa 3 só começa depois das decisões da seção 9.

---

## Etapa 0 — O que já existe no Mooduo

### 0.1 Arquitetura e padrões
- **Stack**: FastAPI + Jinja (sem SPA; `spa.js` só troca de página), ORM próprio (`mooduo/orm`), PostgreSQL com RLS por empresa, migrações SQL por módulo (`addons/<mod>/migrations/000N_*.sql`), visões em XML estilo Odoo (`views/*.xml`: form, list, search, kanban), configurações em `settings.yaml` (tipos `bool/int/str/conta…`, escopo `company`, máx. 5 itens por bloco), manifesto `mooduo_module.yaml` (depends, models, multi_company, sync).
- **Multi-empresa**: todo modelo transacional herda `_company_scoped` com `company_id`; `check_company=True` nos Many2one.
- **Local-first + nuvem**: módulos declaram `runtime: both|local`; o que sincroniza é publicado por `_Sincronizado` + outbox/relay (HLC, idempotência). Binários viajam em base64 (padrão do boleto).
- **Extensão sem código**: Studio cria campos/modelos/visões/automações (gatilho + ações) e crons; `showif` esconde campos por valor de outro campo; campos personalizados entram nas visões.
- **UI**: padrão Odoo (barra de controle, migalhas, busca com facetas, filtro/agrupamento personalizados, modais, painel de histórico/auditoria).

### 0.2 O módulo `mooduo_service` já existe (≈1.850 linhas) — e é uma oficina
| Peça | Estado atual |
|---|---|
| `svc.ordem` | OS com cliente, funcionário, `tipo` (serviço/orçamento/garantia), `atende` (veículo/equipamento), fase `aberta/fechada/cancelada`, **situação** cadastrável, entrada/previsão, defeito, laudo, itens, checklist, descontos, forma/condição de pagamento, ligação a pedido e fatura |
| `svc.situacao` | situações cadastráveis por empresa, com cor, ordem e **fase** — já é um workflow simples |
| `svc.item` | linhas `peça` ou `serviço`, desconto, comissão %, conta de receita |
| `svc.checklist` / `svc.ordem_check` | modelo de checklist por empresa; a OS copia os itens e marca "feito" |
| `svc.veiculo` (+ km, marca, modelo, fabricante) / `svc.equipamento` | ativos do cliente; **veículo é específico de oficina** (placa, renavam, km) |
| Regras (`servico.py`) | abrir, enviar orçamento, abrir checklist, lançar comissão, **receber** (pedido + fatura; peça → receita de mercadoria, serviço → receita de serviço), baixar/devolver estoque, cancelar, estornar, reabrir, crédito do cliente |
| Configurações | prazo padrão, pré-cadastro, equipamento do cadastro, baixa de estoque do equipamento, teto de desconto de peça/serviço |
| Telas | consulta por modo, imprimir/PDF, aviso de crédito |
| Testes | `tests/test_servico.py` (fluxo orçamento → recebimento → estorno) |

### 0.3 Lacunas frente ao pedido
1. **Oficina fixa no núcleo**: `placa`, `renavam`, `selo`, `inmetro`, `quilometragem` e `atende ∈ {veículo, equipamento}` estão na `svc.ordem`. Petshop e celular não cabem sem gambiarra.
2. **Sem perfil de negócio**: não há "tipo de atendimento" que ligue/desligue comportamentos. Só 4 flags soltas em `settings.yaml`.
3. **Sem aprovação do orçamento pelo cliente** (o flag `orcamento_enviado` é só marca).
4. **Sem agenda/recursos** (nenhum calendário no projeto), **sem apontamento de horas**, **sem anexos/fotos/assinatura**, **sem notificações** ao cliente.
5. **Sem vários técnicos por OS** (há um `funcionario_id`).
6. **Sem API para app do técnico** (existem só `/api/produtos`, `/api/outbox`, `/api/sync-status`, autenticados por sessão/cookie) e `svc.*` **não sincroniza** (`publish: []`).
7. **Permissões** são só `is_admin`/`is_developer`; funcionário é um parceiro (`eh_funcionario`, `tecnico`), não um usuário.

---

## Etapa 1 — Como os sistemas de serviço funcionam (síntese)

> Síntese a partir do conhecimento de produtos como Odoo Repair/Field Service e sistemas brasileiros de OS (oficinas, assistência técnica, petshop). Não é pesquisa web atualizada: o que depende de regra legal ou de concorrente específico deve ser confirmado antes de virar requisito.

### 1.1 Comum a todos os negócios (vai para o núcleo)
- **OS**: número sequencial, cliente, ativo atendido, responsável, datas de entrada/previsão/conclusão, relato do cliente, laudo, observações.
- **Ciclo**: rascunho/orçamento → aguardando aprovação → aprovada → em execução (± aguardando peça) → concluída → entregue/faturada, mais cancelada.
- **Itens**: serviço (mão de obra, às vezes por hora) + produto/peça, quantidade, preço, desconto, total.
- **Checklist/inspeção** com modelo por tipo e marcação por OS.
- **Histórico** do cliente, do ativo e da OS (quem mudou o quê).
- **Financeiro**: contas a receber, parcelamento, entrada/sinal.
- **Comissão** por técnico; **estoque** quando há produto.
- **Relatórios**: OS por situação, tempo médio, faturamento por tipo/técnico, orçamentos aprovados × recusados.

### 1.2 Específico por negócio (vira configuração/preset)
| Tema | Oficina | Assistência (celular/eletrônico) | Petshop |
|---|---|---|---|
| Ativo | veículo (placa, km, ano) | aparelho (IMEI/série, marca, modelo, senha/acessórios) | pet (espécie, raça, porte, nascimento, vacinas, alergias) |
| Entrada | km, nível de combustível, avarias | estado físico, acessórios, "liga/não liga" | observações de pelagem/comportamento |
| Checklist | inspeção de saída, itens de segurança | testes funcionais (tela, câmera, bateria) | check-in/check-out (pulgas, nós, hematomas) |
| Orçamento | quase sempre | quase sempre, com prazo de validade | raro (preço de tabela); extras (pacote, taxa) |
| Agenda | box/elevador/mecânico | bancada, pouco | **central** (banhista, tosador, horário, duração por porte) |
| Peças/estoque | central | central | produtos de banho/venda, menor |
| Garantia | por serviço/peça | por reparo (90 dias) | não costuma |
| Recorrência | revisão por km/tempo | não | pacote mensal, retorno de vacina |

### 1.3 App do técnico (o que costuma existir)
Ver minhas OS do dia, abrir OS, preencher checklist, anexar fotos/vídeo, apontar tempo (iniciar/pausar), mudar situação, lançar peça/serviço, assinatura do cliente na entrega, funcionar offline e sincronizar depois.

---

## Etapa 2 — Desenho proposto

**Princípio**: evoluir `mooduo_service` sem quebrar o que existe (retrocompatibilidade), tirando o "jeito oficina" do núcleo e levando-o para **tipos de atendimento** configuráveis. Presets prontos (Oficina, Assistência técnica, Petshop) são só dados iniciais, não código.

### 2.1 Modelo de dados

| Entidade | Papel | Novo? |
|---|---|---|
| `svc.tipo` — **Tipo de atendimento** | perfil do negócio: nome, tipo de ativo, **todas as flags** (2.2), checklist padrão, fluxo de situações, sequência de numeração, prazo padrão | novo |
| `svc.ordem` | continua; ganha `tipo_id`, `ativo_id`, `tecnico_ids`, `atributos` (jsonb) para os campos de entrada do tipo; campos de oficina (placa, renavam, selo, inmetro, km) **permanecem** só para não quebrar dados, mas saem das visões genéricas | evolui |
| `svc.ativo_tipo` | Veículo, Aparelho, Pet…: define quais atributos existem (nome, rótulo, tipo de dado, obrigatório, opções) | novo |
| `svc.ativo` — **Ativo do cliente** | o que é atendido: cliente, tipo, nome, identificador (placa/IMEI/microchip), marca, modelo, ano, `atributos` jsonb, ativo | novo (veículo e equipamento viram adaptadores migrados) |
| `svc.situacao` | já existe (fase + cor); ganha `tipo_id` opcional, flags por situação: `notifica_cliente`, `bloqueia_edicao`, `exige_aprovacao`, `inicia_tempo` | evolui |
| `svc.transicao` | transições permitidas situação → situação, com papel que pode executar (opcional: sem linhas = livre, como hoje) | novo |
| `svc.catalogo` (serviço) | serviço vendável: nome, preço, duração padrão, comissão, conta de receita; reaproveita `core.produto` com `tipo=servico` (já existe `_tipo_do_produto`) | reaproveita |
| `svc.checklist_modelo` / itens | evolui `svc.checklist` com `tipo_id` e grupo; OS copia (já faz) | evolui |
| `svc.aprovacao` | pedido de aprovação do orçamento: token, validade, resposta, data, IP, assinatura | novo |
| `svc.agendamento` + `svc.recurso` | horário, duração, recurso (box, bancada, banhista), técnico, OS opcional, conflito | novo |
| `svc.apontamento` | técnico, OS, início, fim, minutos, observação | novo |
| `svc.anexo` | foto/documento/assinatura da OS (base64 no padrão do boleto), legenda, quem enviou | novo |
| `svc.evento` | linha do tempo (situação mudou, orçamento enviado/aprovado, mensagem enviada) — base das notificações e do app | novo |

Atributos por tipo de ativo em `jsonb` + definição (`svc.ativo_tipo`) em vez de uma tabela por nicho: o petshop não precisa de coluna `renavam`, e novos negócios entram por cadastro. O Studio continua podendo adicionar colunas "de verdade" quando o usuário preferir.

### 2.2 Flags de configuração (por **tipo de atendimento**, com padrão por empresa)
Tipo de ativo (veículo/aparelho/pet/nenhum) · ativo obrigatório · checklist obrigatório · exige aprovação do orçamento (e validade em dias) · orçamento separado da OS · baixa de estoque na conclusão · comissão do técnico · agenda com recursos · assinatura do cliente na entrega · fotos/anexos obrigatórios · vários técnicos por OS · apontamento de horas · faturamento automático ao concluir · notificações por situação · garantia (dias) · campos de entrada do tipo (atributos) · teto de desconto (já existe).
`settings.yaml` ficam com o que é da empresa (prazo, pré-cadastro, tetos); o resto vive no `svc.tipo`, que o usuário edita numa tela.

### 2.3 Estados e transições
Mantém as 3 fases macro (`aberta/fechada/cancelada`, usadas em filtros e financeiro) e deixa a **situação** carregar o significado (Orçamento, Aguardando aprovação, Aprovada, Em execução, Aguardando peça, Pronta, Entregue…). Cada tipo traz seu conjunto; `svc.transicao` restringe quando preenchida. Presets criam as situações de cada negócio.

### 2.4 Permissões
Hoje só há admin/desenvolvedor. Proposta mínima: três papéis do serviço — **Atendente** (abre/orça/fatura), **Técnico** (vê e executa as OS onde é técnico; sem preço de custo) e **Gerente** (tudo + configurações). O técnico é um **usuário ligado a um parceiro** (`tecnico`/`eh_funcionario`). Regra de visibilidade por domínio no ORM (técnico enxerga só as suas OS). Isso toca o núcleo de usuários: **decisão 4** abaixo.

### 2.5 APIs e telas
- Telas novas: **Tipos de atendimento** (configuração), **Ativos do cliente**, **Agenda** (dia/semana por recurso), **Aprovação** (página pública por token), aba **Apontamentos/Anexos** na OS, relatórios.
- API (`/api/v1/servicos/…`, JSON, ver 2.6): OS do técnico, detalhe, checklist, situação, apontamento, anexo, assinatura.

### 2.6 Contrato previsto para o app do técnico (não será implementado agora)
- **Autenticação**: token de acesso por usuário/dispositivo (Bearer, expira, revogável), escopo `tecnico`; hoje o sistema só tem sessão por cookie.
- **Endpoints**: `GET /minhas-os?desde=…` · `GET /os/{id}` · `POST /os/{id}/situacao` · `POST /os/{id}/checklist/{item}` · `POST /os/{id}/apontamentos` (iniciar/pausar/fechar) · `POST /os/{id}/anexos` (multipart) · `POST /os/{id}/assinatura` · `POST /os/{id}/itens` (se permitido).
- **Offline/sincronização**: cada escrita leva `Idempotency-Key` e `hlc`; resolução de conflito "o servidor ganha nos campos do atendente, o app ganha em checklist/apontamento/anexos"; reaproveita o outbox/relay existente. Exige publicar os `svc.*` (hoje `publish: []`).
- **Casos de uso**: ver agenda do dia → abrir OS → checklist → fotos → apontar tempo → concluir → colher assinatura.

### 2.7 Integrações reaproveitadas
Financeiro/fatura (recebimento já pronto), estoque (`registrar_estoque`), fiscal (NFS-e/NF-e pela fatura, via `mooduo_fiscal_br`), Studio (campos e automações para notificações simples), busca/filtros do padrão Odoo.
**Notificação** ao cliente: MVP sem integração externa — o evento gera mensagem pronta com link (WhatsApp `wa.me`/e-mail manual) e a página pública de aprovação; canal automático fica para depois (**decisão 5**).

### 2.8 Como cada cenário usa o mesmo núcleo
| | Oficina | Assistência | Petshop |
|---|---|---|---|
| Tipo | "Oficina" | "Assistência técnica" | "Banho e tosa" |
| Ativo | Veículo (placa, km, ano) | Aparelho (IMEI, marca, modelo, acessórios) | Pet (espécie, raça, porte, vacinas) |
| Flags | checklist, aprovação, estoque, comissão, vários técnicos, agenda | checklist, aprovação (validade 7 dias), estoque, garantia 90 dias | agenda, sem aprovação, fatura automática, assinatura opcional |
| Workflow | Orçamento → Aprovada → Execução → Pronta → Entregue | Recebido → Diagnóstico → Orçamento → Aprovado → Reparo → Pronto → Entregue | Agendado → Chegou → Em atendimento → Pronto → Entregue |
| Agenda | box/elevador | bancada (opcional) | banhista/tosador por duração do porte |

---

## 3. MVP × evolução (incrementos revisáveis da Etapa 3)
1. **Núcleo genérico**: `svc.tipo` + flags + `svc.ativo`/`svc.ativo_tipo` (com migração de veículo/equipamento) + presets Oficina/Assistência/Petshop; visões genéricas. *Sem quebrar nada.*
2. **Workflow e aprovação**: situações por tipo, transições, aprovação por token e página pública, linha do tempo (`svc.evento`).
3. **Agenda**: recursos, agendamentos, conflito, tela dia/semana.
4. **Execução**: vários técnicos, apontamento, anexos e assinatura.
5. **API do técnico + sincronização** (contrato da 2.6) e papéis/permissões.
6. **Notificações e relatórios**.

Cada incremento termina com: o que mudou, como testar e quais flags ligar para simular os três cenários.

## 4. Trade-offs principais
- **jsonb × colunas por nicho**: jsonb é flexível e barato de evoluir, mas busca/relatório por atributo é menos direta (resolvido com índices e o filtro personalizado, ou promovendo o atributo a coluna via Studio).
- **Evoluir `mooduo_service` × módulo novo**: evoluir preserva dados e a fatura; custo é carregar campos de oficina legados na `svc.ordem` até uma limpeza futura.
- **Agenda própria × reaproveitar algo**: não há calendário no projeto, então é componente novo (o item mais caro do MVP).
- **Permissões**: o ganho (técnico vê só o dele) exige mexer em usuários, que hoje não têm papéis.

## 9. Decisões que preciso de você
1. **Evoluir o `mooduo_service` atual** (recomendado) ou criar módulo novo e migrar depois?
2. **Ativo genérico com atributos jsonb** (recomendado) ou manter veículo/equipamento e criar uma tabela por nicho?
3. **Escopo do MVP**: incrementos 1 e 2 primeiro (recomendado), ou já incluir agenda (3)?
4. **Papéis** (atendente/técnico/gerente): incluir agora no incremento 5 mexendo em usuários, ou adiar e só filtrar por técnico?
5. **Notificação**: começar com mensagem pronta + link (sem integração) ou já integrar WhatsApp/e-mail?
6. **Anexos**: guardar no banco em base64 (padrão do boleto, sincroniza fácil, pesa) ou em disco/objeto com referência?
