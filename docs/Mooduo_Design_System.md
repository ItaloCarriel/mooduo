# Mooduo Design System v1.0

> Estrutura de interface **Odoo 19** (form, list, kanban, search, control panel, status bar, chatter, wizards) + camada visual **Mooduo** (Brand Book v1.0, nov/2026).
> Implementação de referência: [`mooduo_design/`](../mooduo_design/) · Vitrine navegável: [`docs/design-system/preview.html`](design-system/preview.html) (abrir no navegador a partir de um clone do repositório).

## 0. Como ler este documento

### 0.1 Origem dos valores

| Marcação | Significado |
|---|---|
| **[BB §nn]** | Valor literal do *Mooduo Brand Book v1.0*. O PDF tem **uma única página contínua**, então a referência usa a numeração de seção do próprio Brand Book (§01 Nome … §08 Faça/Não faça), não número de página. |
| **[DER]** | Derivado pelo Design System a partir de um valor [BB] (tint, shade, escala). Contraste WCAG AA verificado (seção 7.3). |
| **[ODOO19]** | Padrão estrutural confirmado na documentação oficial do Odoo 19 ou no código `odoo/odoo` branch `19.0` (ver *Fontes*). |
| **[DS]** | Decisão própria deste Design System. |

### 0.2 Decisões em que o Brand Book prevalece sobre o briefing

| Tema | Briefing | Brand Book | Decisão Mooduo |
|---|---|---|---|
| Texto do offline | "Modo offline", cinza/laranja, ícone nuvem com X | "Operando local", âmbar `#8A5300` sobre `#FCEFD6`; nunca "erro" nem vermelho para falta de internet [BB §03, §05, §08] | **"Sem internet · operando local"**, âmbar, ícone `cloud-off` |
| Corpo de texto | 14px | Plex mínimo 16px; 20px+ em toque [BB §05] | **Decisão do dono (nov/2026): fonte única Inter.** Body **13px** na retaguarda (labels 12px, caption 11px); **20px+ no PDV** (toque) |
| Alvo de toque | `lg` 44px | ≥ 56px no PDV [BB §06-A] | Novo tamanho **`xl` 56px** para PDV; `lg` 44px para tablet/retaguarda |
| Ícones no PDV | 16/20/24px | 28–32px, sempre com rótulo [BB §05] | Token `--mooduo-icon-pos: 28px` |
| Hierarquia H1/H2/H3 | 24/18/16px | (não define tamanhos) | **24/18/15px** (peso 600) — escala ajustada ao corpo de 13px [DS] |
| Sub-marcas | — | Marca única; segmentos = "Mooduo para …"; Local/Nuvem são *modos*, não produtos [BB §07] | Sem logos por módulo; cor de segmento só em tags |

---

## 1. Fundamentos da marca aplicados à interface

| Item | Valor | Fonte |
|---|---|---|
| Nome | Sempre **Mooduo** (uma palavra, inicial maiúscula). Nunca "Moo", "MooDuo", MOODUO em texto corrido | [BB §01, §08] |
| Símbolo | Dois módulos quadrados de mesmo tamanho: **sólido = local**, **contorno = nuvem**. Sólido sempre à esquerda | [BB §05] |
| Logotipo | Sora Bold no Brand Book (a UI usa Inter; o SVG reconstruído usa Inter Bold como reserva até o arquivo oficial em curvas), tracking −4,5%; respiro = largura de 1 módulo; mínimo 80px (horizontal), símbolo a partir de 16px | [BB §05] |
| Logo na UI | Só o símbolo, discreto no canto (PDV); horizontal na barra lateral da retaguarda | [BB §06-A/B] |
| Cores do logo | Verde Mooduo, Grafite ou Papel. **Nunca** Azul Nuvem ou cores de status | [BB §08] |
| Tom de voz | Profissional e próximo, trata por "você", sem gíria; humor leve, **nunca** em erro ou cobrança | [BB §04] |
| Diagramas/documentação | Verde = local, Azul = nuvem, setas em Cinza Médio; código em JetBrains Mono sobre Grafite | [BB §06] |

Assets (reconstruções vetoriais a partir do BB; substituir pelos arquivos oficiais quando existirem): `mooduo_design/assets/mooduo-symbol.svg`, `mooduo-symbol-negative.svg`, `mooduo-logo-horizontal.svg`.

---

## 2. Princípios de Design

| # | Princípio | Descrição | Implicação prática |
|---|---|---|---|
| P1 | **Operação em primeiro lugar** | A interface prioriza a tarefa, não a estética. | Uma tarefa e **uma ação primária por tela**; ação primária sempre visível (topo direito na retaguarda, rodapé direito no PDV); campos essenciais no topo. |
| P2 | **Clareza sob pressão** | O PDV funciona em ambiente caótico (restaurante cheio, fila na loja). | Contraste ≥ 4,5:1; corpo 20px e alvos ≥ 56px no PDV; total em 36px; status de conexão sempre visível. |
| P3 | **Consistência modular** | Todo módulo parece parte do mesmo sistema. | Mesmos 4 view types, mesmo control panel, mesmos tokens. Módulo novo não cria componente sem RFC no DS. |
| P4 | **Híbrido visível, sem alarme** | O usuário sabe se está sincronizado, sincronizando, operando local ou com conflito. | Indicador persistente; offline comunicado com calma ("operando local", âmbar); vermelho só quando o usuário precisa agir. |
| P5 | **Brasileiro na essência** | Fiscal, pagamento e linguagem da realidade local. | NFC-e, NF-e, NFS-e, Pix e TEF pelo nome; vocabulário do balcão (seção 12.4); formatos `R$ 1.234,56`, `dd/mm/aaaa`, CPF/CNPJ mascarados. |
| P6 | **Simples e direto** | Fácil de usar antes de ser completo ([brief de usabilidade](Mooduo_Usabilidade.md)). | Regras U1–U10 da seção 12: uma tarefa por tela, ≤ 5 campos por seção visível, passo a passo com progresso, feedback < 1s, confirmação só no que é destrutivo. |
| P7 | **Status nunca só por cor** | Cor + ícone + texto em todo status. | Badges com ponto/ícone; decorações de lista sempre acompanhadas de badge [BB §05, §08]. |

---

## 3. Estrutura de Views (Odoo-like)

Mapa geral:

| View Odoo 19 | Uso no Mooduo | Onde | Componente CSS |
|---|---|---|---|
| `<form>` | Registro único (venda, cliente, OS, produto) | Retaguarda e PDV (operacional, sem chatter) | `views/form.css` |
| `<list>` | Registros em tabela; linhas do pedido | Todos | `views/list.css` |
| `<kanban>` | Mesas, comandas, OS por etapa, fila de sincronização | Restaurante, Serviços, Sync | `views/kanban.css` |
| `<search>` | Busca, filtros, agrupar, favoritos | Todo multi-registro | `components/control-panel.css` |
| Dialog (`target="new"`) | Wizards e confirmações | Todos | `components/modal.css` |

### 3.1 Form View

**Estrutura Odoo 19 [ODOO19]:** `<form>` → `<header>` (botões + `widget="statusbar"`) → `<sheet>` (`div name="button_box"`, `div class="oe_title"`, `<group>`, `<notebook>/<page>`) → `<chatter/>`. Em dialogs, `<footer>` substitui os botões padrão (Salvar/Descartar).

**Adaptação Mooduo:**

| Elemento | Especificação |
|---|---|
| Sheet | `--mooduo-surface`, borda 1px `--mooduo-border`, raio `--mooduo-radius-lg` (12px), sombra `--mooduo-shadow-sm`, padding 24/32px, largura máx. 1140px |
| Título | H1 Inter 600 24px; subtítulo 14px `--mooduo-text-muted` (caixa · empresa · data/hora) |
| Header | Status bar à **esquerda**; ação primária + "Mais ▾" (ações secundárias em dropdown) à **direita** |
| Agrupamento | `<group>` externo = 2 colunas (1 coluna < 768px); cada `<group string>` vira seção com título CAPS 11px Inter 600, tracking 0,06em, divisor 1px. **Máx. 5 campos visíveis por seção** (seção 12) |
| Label/valor | Grid 40%/60%; label Inter 500 12px; valor 13px; chaves fiscais em JetBrains Mono 12px |
| Notebook | Abas com sublinhado 2px `--mooduo-primary` na ativa |
| Chatter | `<chatter/>` **visível** em retaguarda (OS, cliente, venda, NF); **oculto** em forms operacionais do PDV (`.mo-form--operational`). Coluna de 380px à direita ≥ 1280px; abaixo da sheet em telas menores |
| Wizard | Ver 3.5 |

```xml
<!-- Retaguarda: venda com statusbar, grupos de ≤5 campos e chatter -->
<form string="Venda">
  <header>
    <field name="state" widget="statusbar" statusbar_visible="draft,confirmed,invoiced"/>
    <button name="action_confirm" string="Confirmar" type="object" class="btn-primary"
            invisible="state != 'draft'"/>
    <button name="action_invoice" string="Faturar" type="object" class="btn-primary"
            invisible="state != 'confirmed'"/>
    <button name="%(mooduo_fiscal_br_pos.action_nfce_cancel_wizard)d" string="Cancelar NFC-e"
            type="action" class="btn-danger" invisible="fiscal_status != 'authorized'"/>
  </header>
  <sheet>
    <div name="button_box">
      <button name="action_view_fiscal_docs" type="object" icon="fa-file-text-o">
        <field name="fiscal_doc_count" widget="statinfo" string="NFC-e"/>
      </button>
    </div>
    <div class="oe_title">
      <h1><field name="name" readonly="1"/></h1>
    </div>
    <group>
      <group string="Cliente">
        <field name="partner_id"/>
        <field name="partner_vat" string="CPF na nota"/>
        <field name="company_id" readonly="1" groups="base.group_multi_company"/>
      </group>
      <group string="Dados fiscais">
        <field name="fiscal_status" widget="badge"
               decoration-success="fiscal_status == 'authorized'"
               decoration-warning="fiscal_status == 'contingency'"
               decoration-danger="fiscal_status == 'rejected'"/>
        <field name="nfce_key" readonly="1"/>
        <field name="sync_status" widget="badge"/>
      </group>
    </group>
    <notebook>
      <page string="Itens" name="lines">
        <field name="order_line">
          <list editable="bottom">
            <field name="product_id"/>
            <field name="qty"/>
            <field name="price_unit"/>
            <field name="subtotal" sum="Total"/>
          </list>
        </field>
      </page>
      <page string="Pagamentos" name="payments">
        <field name="payment_ids"/>
      </page>
    </notebook>
  </sheet>
  <chatter/>
</form>
```

```xml
<!-- PDV: form operacional, sem chatter, ação única -->
<form string="Venda" js_class="mooduo_pos_form" class="mo-form--operational" create="0" delete="0">
  <sheet>
    <field name="order_line" nolabel="1">
      <list editable="bottom" class="mo-list--touch">
        <field name="product_id"/>
        <field name="qty"/>
        <field name="subtotal" sum="Total"/>
      </list>
    </field>
  </sheet>
  <footer>
    <button name="action_open_checkout" string="Finalizar venda" type="object" class="btn-primary"/>
  </footer>
</form>
```

### 3.2 List View

**Estrutura Odoo 19 [ODOO19]:** `<list>` com `decoration-{bf,it,danger,info,muted,primary,success,warning}`, `editable="top|bottom"`, `multi_edit`, `default_group_by`, colunas `optional="show|hide"`, `sum`/`avg`, `widget="badge"`. Ao selecionar linhas, o Odoo 19 exibe as ações de seleção dentro do control panel (slot `control-panel-selection-actions`).

**Adaptação Mooduo:**

| Elemento | Especificação |
|---|---|
| Cabeçalho | CAPS 11px Inter 600, tracking 0,06em, `--mooduo-text-muted`, sticky, ordenação ▲▼ |
| Linha | 40px (retaguarda), 32px (densa), **56px** (PDV/toque); borda inferior 1px `--mooduo-border` |
| Hover / seleção | Hover `--mooduo-primary-tint` (#EEF5F2); selecionada `--mooduo-primary-soft` (#E2F0EC); checkbox 18px à esquerda |
| Números | Alinhados à direita, `font-variant-numeric: tabular-nums` |
| Decorações | Cor do texto + barra lateral 3px na 1ª célula; **sempre** acompanhada do badge de status (P7) |
| Ações em lote | **Desvio consciente do Odoo:** barra flutuante Grafite no rodapé (sticky, centralizada) com contador + até 4 ações + "×" limpar. Motivo: em tablet o polegar alcança o rodapé; o topo fica para busca e status |
| Ações da linha | Ícones editar/excluir: aparecem no hover (desktop) e ficam sempre visíveis em `@media (hover: none)` |
| Colunas opcionais | `optional="hide"` → `data-optional="hide"`, ocultas < 1024px; nome e total nunca ocultam |
| Paginação | Rodapé fixo: "1–80 / 312" + ‹ › |

```xml
<list string="Vendas" multi_edit="1" default_order="date desc"
      decoration-danger="sync_status == 'conflict'"
      decoration-warning="sync_status == 'pending'"
      decoration-muted="state == 'cancel'">
  <field name="name"/>
  <field name="partner_id"/>
  <field name="company_id" groups="base.group_multi_company" optional="show"/>
  <field name="date" optional="show"/>
  <field name="amount_total" sum="Total"/>
  <field name="fiscal_status" widget="badge" optional="hide"/>
  <field name="sync_status" widget="badge"
         decoration-success="sync_status == 'synced'"
         decoration-info="sync_status == 'syncing'"
         decoration-warning="sync_status == 'pending'"
         decoration-danger="sync_status == 'conflict'"/>
</list>
```

### 3.3 Kanban View

**Estrutura Odoo 19 [ODOO19]:** `<kanban default_group_by="…">` com `<progressbar>`, `quick_create`, `highlight_color` (borda esquerda colorida) e `<templates><t t-name="card">` (template raiz obrigatório; `t-name="menu"` opcional para o menu ⋮).

**Adaptação Mooduo:**

| Elemento | Especificação |
|---|---|
| Coluna | 300px, fundo Linha 45% sobre Papel, raio 12px, título Inter 600 15px + contador tabular, barra de progresso 4px |
| Card | Branco, borda 1px, raio 12px, sombra sm → md no hover; header título + valor; rodapé badge de status + ações rápidas (ícones 18px em botões 32px) |
| Faixa de status | Barra 4px à esquerda (equivalente ao `highlight_color`) + badge com texto |
| Drag-and-drop | Retaguarda e OS: card inclina 2° com sombra lg; coluna destino com contorno tracejado 2px `--mooduo-primary` e fundo tint. **PDV Restaurante: sem drag-and-drop** — toque abre a mesa |
| Mesa (restaurante) | Card quadrado ≥ 120px, número em Inter 600 22px; status livre/ocupada/aguardando pagamento |

```xml
<kanban default_group_by="stage_id" quick_create="0" highlight_color="color">
  <field name="sync_status"/>
  <progressbar field="sync_status" colors='{"synced": "success", "pending": "warning", "conflict": "danger"}'/>
  <templates>
    <t t-name="card">
      <div class="d-flex justify-content-between">
        <field name="name" class="fw-bold"/>
        <field name="amount_total" widget="monetary"/>
      </div>
      <field name="partner_id" class="text-muted"/>
      <footer>
        <field name="sync_status" widget="badge"/>
        <field name="user_id" widget="many2one_avatar_user"/>
      </footer>
    </t>
  </templates>
</kanban>
```

| Uso | Agrupar por | Estados (coluna/badge) |
|---|---|---|
| Restaurante — mesas | Salão (`floor_id`), sem drag | Livre · Ocupada · Aguardando pagamento |
| Restaurante — comandas/cozinha | `kitchen_state` | Em preparo · Pronto · Entregue |
| Serviços — OS | `stage_id` | Agendada · Em execução · Concluída · Faturada |
| Sincronização | `sync_status` | Pendente · Sincronizando · Sincronizado · Conflito |

### 3.4 Search View

**Estrutura Odoo 19 [ODOO19]:** `<search>` com `<field>` (busca por campo), `<filter>` (domínio, `date=` com períodos), `<separator/>` (filtros do mesmo bloco = OU), `<filter context="{'group_by': …}">` e `<searchpanel>` lateral. O painel abre em 3 colunas: Filtros · Agrupar por · Favoritos.

**Adaptação Mooduo:**

| Elemento | Especificação |
|---|---|
| Barra | No control panel; ícone busca 18px; placeholder **"Buscar por nome, código ou documento..."**; borda `--mooduo-border-strong`, foco anel Azul Nuvem |
| Facets (filtros ativos) | Pills `--mooduo-primary-soft` com texto `--mooduo-primary`, ícone do tipo (filtro/camadas/estrela) + "×" |
| Painel | 3 colunas (Filtros · Agrupar por · Favoritos), títulos CAPS, item marcado com ✓ verde |
| Agrupar por | Opções padrão: **Empresa, Data, Status** |
| Favoritos | Ícone estrela; salvar busca atual por usuário; um favorito pode ser padrão |
| CPF/CNPJ | Busca aceita com ou sem máscara (normaliza dígitos) |

```xml
<search>
  <field name="name" string="Número"/>
  <field name="partner_id" filter_domain="['|', ('partner_id', 'ilike', self), ('partner_id.vat', 'ilike', self)]"/>
  <field name="nfce_key" string="Chave NFC-e"/>
  <filter name="pending_sync" string="Pendentes de sincronizar" domain="[('sync_status', '=', 'pending')]"/>
  <filter name="conflict" string="Com conflito" domain="[('sync_status', '=', 'conflict')]"/>
  <separator/>
  <filter name="filter_date" string="Data" date="date"/>
  <group>
    <filter name="groupby_company" string="Empresa" context="{'group_by': 'company_id'}"/>
    <filter name="groupby_date" string="Data" context="{'group_by': 'date:day'}"/>
    <filter name="groupby_status" string="Status" context="{'group_by': 'state'}"/>
  </group>
  <searchpanel>
    <field name="company_id" icon="fa-building" groups="base.group_multi_company"/>
  </searchpanel>
</search>
```

> No ORM do Mooduo, os `domain` acima são serializados como listas tipadas (conforme a arquitetura); o XML mantém a sintaxe Odoo apenas como referência estrutural.

### 3.5 Wizards e diálogos

**Odoo 19 [ODOO19]:** action com `target="new"` abre form em Dialog; `<footer>` define os botões; `default_focus="1"` em **um** campo da view define o foco inicial; `special="cancel"` fecha.

```xml
<record id="action_nfce_cancel_wizard" model="ir.actions.act_window">
  <field name="name">Cancelar NFC-e</field>
  <field name="res_model">mooduo.nfce.cancel.wizard</field>
  <field name="view_mode">form</field>
  <field name="target">new</field>
</record>

<form string="Cancelar a NFC-e desta venda?">
  <div class="alert alert-danger" role="alert">
    A nota será cancelada na SEFAZ e a venda volta para "Confirmado". Não dá para desfazer.
  </div>
  <group>
    <field name="reason" string="Motivo (mín. 15 caracteres)" default_focus="1" required="1"/>
  </group>
  <footer>
    <button string="Manter nota" special="cancel" class="btn-secondary"/>
    <button name="action_cancel_nfce" string="Cancelar NFC-e" type="object" class="btn-danger"/>
  </footer>
</form>
```

### 3.6 Fluxos em passos (stepper)

O Odoo não tem um view type de stepper; o padrão Odoo-like é um **wizard com campo `step` em statusbar** e páginas condicionadas por `invisible`. O Mooduo usa esse padrão para **finalizar venda/NFC-e, fechar conta, abrir OS** (seção 12).

```xml
<form string="Finalizar venda">
  <header>
    <field name="step" widget="statusbar" statusbar_visible="items,payment,fiscal"/>
  </header>
  <group invisible="step != 'payment'" string="Como o cliente vai pagar?">
    <field name="payment_method" widget="radio" default_focus="1"/>
    <field name="amount_received" invisible="payment_method != 'cash'"/>
  </group>
  <group invisible="step != 'fiscal'" string="Nota fiscal">
    <field name="partner_vat" string="CPF na nota (opcional)"/>
  </group>
  <footer>
    <button name="action_back" string="Voltar" type="object" class="btn-secondary" invisible="step == 'items'"/>
    <button name="action_next" string="Continuar" type="object" class="btn-primary" invisible="step == 'fiscal'"/>
    <button name="action_finish" string="Concluir venda" type="object" class="btn-primary" invisible="step != 'fiscal'"/>
  </footer>
</form>
```

---

## 4. Componentes de Interface

Prefixo de classe: **`.mo-`**. Todos os valores vêm de tokens (seção 11).

### 4.1 Botões — `components/button.css`

| Tipo | Classe | Uso | Visual | Estados |
|---|---|---|---|---|
| Primário | `.mo-btn--primary` | 1 por tela: Salvar, Confirmar, Pagar | Fundo `--mooduo-primary`, texto branco (6,45:1) | Hover `--mooduo-primary-hover` · Active `--mooduo-primary-active` · Disabled opacidade 50% · Loading `aria-busy="true"` (spinner) |
| Secundário | `.mo-btn--secondary` | Cancelar, Voltar, "Mais ▾" | Contorno 1px primária, fundo branco | Hover fundo `--mooduo-primary-tint` |
| Terciário | `.mo-btn--tertiary` | Editar, ações em contexto | Só texto primária | Hover sublinhado |
| Perigo | `.mo-btn--danger` | Excluir, Cancelar venda/NFC-e | Fundo `--mooduo-danger` (6,57:1) | Hover `--mooduo-danger-hover`; **sempre** abre confirmação (9.3) |
| Neutro | `.mo-btn--neutral` | Formas de pagamento alternativas no PDV (Dinheiro, Cartão) | Contorno Grafite [BB §06-A] | Hover fundo Papel |

| Tamanho | Classe | Altura | Fonte | Uso |
|---|---|---|---|---|
| sm | `.mo-btn--sm` | 28px | 12px | Barras densas, chatter |
| md | (padrão) | 36px | 13px | Retaguarda |
| lg | `.mo-btn--lg` | 44px | 15px | Tablet, wizards |
| xl | `.mo-btn--xl` | **56px** | 20px | **PDV toque** [BB §06-A] |

Regras: foco visível = anel 3px Azul Nuvem 35%; ícone 20px à esquerda do rótulo; rótulo é verbo no infinitivo ("Pagar com Pix", não "Pix").

### 4.2 Status Bar e Badges — `status-bar.css`, `badge.css`

**Status bar** (`widget="statusbar"`): pills conectadas (seta 10px), 36px de altura.

| Estado da etapa | Visual |
|---|---|
| Concluída | Fundo `--mooduo-primary-soft`, texto primária, prefixo ✓ |
| Atual (`aria-current="step"`) | Fundo `--mooduo-primary`, texto branco |
| Futura | Fundo `--mooduo-bg`, texto `--mooduo-text-muted` |
| Clicável (`options="{'clickable': 1}"`) | `<button>` com hover tint |
| < 768px | Mostra só a etapa atual |

**Badges**: altura 24px, pílula, Inter 600 11px, tabular, ponto 8px (ou ícone 14px) + texto.

| Domínio | Valor | Classe | Fundo / Texto | Rótulo |
|---|---|---|---|---|
| Sync | `synced` | `--synced` | `#E3F2E8` / `#14703F` | Sincronizado |
| Sync | `syncing` | `--syncing` | `#E6ECFA` / `#2F5BD3` | Sincronizando |
| Sync | `pending` | `--pending` | `#FCEFD6` / `#8A5300` | Pendente |
| Sync | `conflict` | `--conflict` | `#FDECEA` / `#B42318` | Conflito |
| Fiscal | `authorized` | `--authorized` | verde suave | NFC-e autorizada |
| Fiscal | `contingency` | `--contingency` | âmbar suave | Em contingência |
| Fiscal | `rejected` | `--rejected` | vermelho suave | Rejeitada |
| Genérico | `draft` | `--draft` | Papel / Cinza Médio | Rascunho |

**Tags de segmento** (`.mo-tag--retail|restaurant|service`): quadrado 8px na cor do segmento + rótulo JetBrains Mono CAPS — Varejo = Verde, Restaurantes = Azul Nuvem, Serviços = Cinza Médio [BB §04/§07].

### 4.3 Indicador de Status Híbrido — `sync-indicator.css` (crítico)

Componente exclusivo do Mooduo. `<button class="mo-sync" data-state="…">` — pílula 36px, ícone 20px + texto + meta opcional. Clique abre o painel da fila de sincronização (kanban `sync_status`).

| Estado | `data-state` | Ícone (Lucide) | Cor texto / fundo | Texto | Meta |
|---|---|---|---|---|---|
| Online + sincronizado | `synced` | `cloud-check` | `#14703F` / `#E3F2E8` [BB] | **Sincronizado** | "· há 1 min" |
| Online + sincronizando | `syncing` | `refresh-cw` (gira 1,2s; parado com *reduced motion*) | `#2F5BD3` / `#E6ECFA` [BB] | **Sincronizando…** | "12 de 48" |
| Sem internet | `offline` | `cloud-off` | `#8A5300` / `#FCEFD6` [BB] | **Sem internet · operando local** | contador de pendentes |
| Conflito | `conflict` | `triangle-alert` | `#B42318` / `#FDECEA` [BB] | **Conflito — revisar** | contador |

| Regra | Detalhe |
|---|---|
| Posição | Canto superior direito do control panel (retaguarda) e da barra do PDV; **nunca** dentro de menu |
| Persistência | Sempre renderizado, inclusive em modais (o backdrop não cobre a barra do PDV) |
| Transições | `synced → offline`: muda o indicador + banner âmbar (9.4), **sem som, sem modal**. `offline → syncing`: indicador azul. `syncing → synced`: toast "148 vendas enviadas para a nuvem." |
| Multi-company | O indicador agrega todas as empresas da instalação; o painel lista por empresa (CNPJ) |
| Variante compacta | `.mo-sync--compact` oculta a meta em telas < 1024px; ícone + rótulo continuam |
| Acessibilidade | Mudança de estado anunciada por `aria-live="polite"`; vermelho só com ação disponível |

### 4.4 Control Panel — `control-panel.css`

Odoo 19 [ODOO19]: `o_control_panel_breadcrumbs` · `o_control_panel_actions` · `o_control_panel_navigation` (pager + view switcher).

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Vendas / Pedidos           [🔍 facets · Buscar por nome, código… ▾]   [Empresa ▾] [● Sincronizado] │
│ [Novo]                                                         1–80/312 ‹ ›  [☰|▥] │
└──────────────────────────────────────────────────────────────────────────────┘
```

| Área | Conteúdo | Regra |
|---|---|---|
| Esquerda, linha 1 | Breadcrumb (links Azul Nuvem; atual em Inter 600 15px) | Trunca com reticências |
| Esquerda, linha 2 | Ação primária "Novo" | Uma só |
| Centro | Search bar + facets | Ocupa 2fr |
| Direita, linha 1 | Seletor de empresa (nome + CNPJ em mono) + **indicador híbrido** | Sempre visíveis |
| Direita, linha 2 | Pager + view switcher (List, Kanban…) | Ícones 18px, ativo com fundo primária suave |
| Altura | 2 linhas ≈ 96px; sticky no topo, borda inferior 1px | < 1024px: busca vai para linha própria |

### 4.5 Tabelas no PDV — `views/list.css` (`.mo-list--touch`)

| Regra | Valor |
|---|---|
| Altura de linha | 56px |
| Fonte | 20px (contexto `.mo-pos`) |
| Colunas fixas | Produto e Total sempre visíveis; demais `data-optional="hide"` < 1024px |
| Ações da linha | Sempre visíveis em toque (− / + / remover); ícones 28px com rótulo acessível |
| Quantidade | Toque no item soma 1; editar quantidade abre teclado numérico, não modal |

### 4.6 Modais e Wizards — `modal.css`

| Parte | Especificação |
|---|---|
| Overlay | Grafite 48% + `backdrop-filter: blur(4px)` |
| Card | Largura máx. 600px (`--sm` 440px para confirmações), raio 12px, sombra lg; < 768px vira *bottom sheet* |
| Header | Título Inter 600 15px + botão fechar 36px (×) |
| Corpo | Padding 24px; **máx. 5 campos** (seção 12) |
| Footer | Fundo Papel; botões à direita: Secundário, Primário |
| Foco | `default_focus` no campo de ação; Esc fecha; foco volta ao gatilho |
| Primário | Desabilitado até os obrigatórios serem preenchidos |
| Destrutivo | `.mo-modal--danger`: faixa 4px vermelha no topo + bloco de consequência (ícone alerta + texto) |

### 4.7 Componentes adicionais (introduzidos pela seção 12)

| Componente | Arquivo | Uso |
|---|---|---|
| Inputs | `components/input.css` | Campos base (36px; 56px `--lg` no PDV); mono para CPF/CNPJ/chave; erro com `aria-invalid` |
| Stepper | `components/stepper.css` | Fluxos em passos (3.6): número em círculo 28px, sublinhado 3px; concluído ✓ verde |
| Tour | `components/tour.css` | Tour de 3 passos na 1ª venda: balão Grafite 320px, "Passo n de 3", Pular / Próximo, alvo destacado com anel Azul Nuvem |
| Banner | `sync-indicator.css` (`.mo-banner`) | Aviso persistente offline/conflito abaixo do control panel |
| Toast | `sync-indicator.css` (`.mo-toast`) | Confirmação não intrusiva, canto inferior direito, 4s |

---

## 5. Layout e Grid — `tokens/spacing.css`

### 5.1 Estrutura de página

```
┌───────────┬─────────────────────────────────────────────┐
│ Menu      │ Control Panel (breadcrumb · busca · status)  │
│ (Grafite) ├─────────────────────────────────────────────┤
│ só        │ Banner offline/conflito (quando houver)      │
│ retaguarda├─────────────────────────────────────────────┤
│           │ Conteúdo: List / Form (+chatter) / Kanban    │
│           ├─────────────────────────────────────────────┤
│           │ Rodapé: paginação · barra de ações em lote   │
└───────────┴─────────────────────────────────────────────┘
```

PDV: sem menu lateral; barra superior 56px (símbolo + caixa · empresa + indicador híbrido), moldura Grafite [BB §06-A].

### 5.2 Grid

| Breakpoint | Largura | Colunas | Gutter | Margem |
|---|---|---|---|---|
| Desktop | ≥ 1280px | 12 | 16px | 24px |
| Tablet (PDV 10") | 768–1279px | 8 | 12px | 16px |
| Mobile / PDV compacto | < 768px | 4 | 8px | 12px |

### 5.3 Espaçamento (base 4px)

| Token | Valor | Uso típico |
|---|---|---|
| `--mooduo-space-xs` | 4px | Ícone ↔ texto em badge |
| `--mooduo-space-sm` | 8px | Entre botões; padding de célula |
| `--mooduo-space-md` | 16px | Padding de card; entre campos |
| `--mooduo-space-lg` | 24px | Padding de sheet/modal; entre seções |
| `--mooduo-space-xl` | 32px | Padding lateral da sheet; entre colunas do `<group>` |
| `--mooduo-space-2xl` | 48px | Separação de blocos de página |

### 5.4 Raios — `tokens/radius.css`

| Token | Valor | Uso | Fonte |
|---|---|---|---|
| `--mooduo-radius-xs` | 2px | Ícones, tags de segmento | [BB §05] raio 2px |
| `--mooduo-radius-sm` | 6px | Pager, botões de ícone | [DER] |
| `--mooduo-radius-md` | 8px | Botões, inputs, dropdowns | [DER] das aplicações §06 |
| `--mooduo-radius-lg` | 12px | Sheet, card, modal, botão `xl` | [DER] das aplicações §06 |
| `--mooduo-radius-pill` | 999px | Badges, status bar, indicador híbrido | [BB §06-A] |

---

## 6. Tipografia — `tokens/typography.css`

> **Fonte escolhida: Inter** — neo-grotesca sem serifa, desenhada para interfaces de tela: fica legível em 11–13px nas listas e formulários densos, tem algarismos tabulares nativos (valores em R$ alinhados) e boa leitura em tela de toque do PDV. Substitui Sora e IBM Plex Sans (decisão do dono em nov/2026).

### 6.1 Fontes

| Papel | Família | Pesos | Regra |
|---|---|---|---|
| Títulos, corpo, botões, tabelas, labels, badges | **Inter** (token `--mooduo-font-family`) | 400 regular · 500 medium (labels) · 600 semibold (títulos, botões, cabeçalhos) · 700 só em destaque raro | Fonte única de toda a interface; `--mooduo-font-heading` e `--mooduo-font-body` são apelidos dela |
| Código, logs, chaves fiscais, CNPJ | **JetBrains Mono** (`--mooduo-font-mono`) | 400 | Só onde o conteúdo é código/chave; chave NF-e/NFC-e agrupada de 4 em 4 |

Local-first: Inter é **auto-hospedada** em `mooduo_design/assets/fonts/InterVariable.woff2` (fonte variável, licença OFL — texto em `Inter-LICENSE.txt`), carregada por `@font-face` em `tokens/typography.css`; não depende de CDN nem de internet. Pilha de reserva: `system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif`. JetBrains Mono usa a fonte do sistema se instalada e, senão, `ui-monospace`/Consolas.

### 6.2 Hierarquia

| Nível | Token | Tamanho | Peso | Line-height | Cor |
|---|---|---|---|---|---|
| H1 | `--mooduo-fs-h1` | 24px | 600 | 1.25 | `--mooduo-text` |
| H2 | `--mooduo-fs-h2` | 18px | 600 | 1.25 | `--mooduo-text` |
| H3 | `--mooduo-fs-h3` | 15px | 600 | 1.25 | `--mooduo-text` |
| Body | `--mooduo-fs-body` | 13px | 400 | 1.5 | `--mooduo-text` |
| Body touch (PDV) | `--mooduo-fs-body-touch` | 20px | 400 | 1.5 | `--mooduo-text` |
| Controle (botão, célula de lista, busca) | `--mooduo-fs-control` | 13px (16px no PDV) | 600 botões · 400 células | 1 / 1.3 | `--mooduo-text` |
| Label de campo | `--mooduo-fs-label` | 12px | 500 | 1.3 | `--mooduo-text` |
| Small (metadados, ajuda) | `--mooduo-fs-small` | 12px | 400 | 1.4 | `--mooduo-text-muted` |
| Caption / CAPS | `--mooduo-fs-caption` | 11px | 600, tracking 0,06em | 1 | `--mooduo-text-muted` |
| Numeric | `--mooduo-fs-numeric` | 13px | 600 tabular | 1 | `--mooduo-text` |
| Numeric touch (PDV) | `--mooduo-fs-numeric-touch` | 20px | 600 tabular | 1 | `--mooduo-text` |
| Total do PDV | `--mooduo-fs-numeric-pos` | 36px | 600 tabular | 1 | `--mooduo-text` |

Tracking dos títulos: `--mooduo-tracking-heading` = −0,01em (Inter já é compacta). No contexto `.mo-pos` os tokens de controle, label, small, caption e numeric sobem (16 / 14 / 14 / 12 / 20px) para alvos de toque.

### 6.3 Regras

- **Números tabulares**: `font-variant-numeric: tabular-nums` em `.mo-money`, `.mo-num`, `.mo-total`, `.mo-count`, inputs numéricos/monetários (`type=number`, `inputmode=decimal|numeric`), células numéricas e rodapé de totais da lista, contadores e badges com contagem, pager e totais do form. Alinhados à direita, formato `R$ 1.234,56`.
- Peso: título 600, label 500, corpo 400. No máximo **3 pesos** na mesma tela (400/500/600).
- Tamanho mínimo: 11px (só caption/CAPS em badge e cabeçalho de seção); texto corrido nunca abaixo de 12px.
- Line-height 1.5 no corpo e 1.25 nos títulos.
- CAPS só em rótulos curtos (seção de form, cabeçalho de coluna, caption), nunca em frases.
- "Mooduo" nunca em CAPS em texto corrido [BB §08].

---

## 7. Cores — `tokens/colors.css`

### 7.1 Paleta do Brand Book [BB §05]

| Nome BB | HEX | Papel |
|---|---|---|
| Verde Mooduo | `#0B6B57` | Primária: logo, botões principais (6,5:1 sobre branco) |
| Azul Nuvem | `#2F5BD3` | Secundária: links, destaques, tudo que é nuvem e sincronização |
| Grafite | `#1B1D21` | Texto, menus escuros, moldura do PDV |
| Papel | `#F6F5F1` | **Não usar em tela** (neutro quente). Fundo vigente: `#F5F5F7` |
| Cinza Médio | `#5B5F66` | Texto secundário, legendas |
| Linha | `#E3E1DA` | **Não usar em tela** (neutro quente). Borda vigente: `#E1E1E6` |
| Sincronizado | `#14703F` | Status |
| Sincronizando | `#2F5BD3` | Status (reusa Azul Nuvem) |
| Operando local | `#8A5300` sobre `#FCEFD6` | Status: atenção, não erro |
| Erro | `#B42318` | Só falhas que exigem ação |

Proporção: 60% Papel/Branco · 25% Grafite · 10% Verde · 5% Azul e status. Impressão: Pantone 3292 C (verde) e 2728 C (azul).

### 7.2 Mapeamento semântico

| Token | Valor | Fonte | Uso |
|---|---|---|---|
| `--mooduo-primary` | `#0B6B57` | BB | Botão primário, aba ativa, etapa atual |
| `--mooduo-primary-hover` | `#08513F` | DER | Hover primário |
| `--mooduo-primary-active` | `#063F31` | DER | Pressionado |
| `--mooduo-primary-soft` | `#E2F0EC` | DER | Linha selecionada, facet, etapa concluída |
| `--mooduo-primary-tint` | `#EEF5F2` | DER | Hover de linha/item |
| `--mooduo-secondary` / `--mooduo-link` | `#2F5BD3` | BB | Links, breadcrumb, foco, "nuvem" |
| `--mooduo-bg` | `#F5F5F7` | Mooduo | Fundo de página (o Papel `#F6F5F1` não é usado) |
| `--mooduo-surface` | `#FFFFFF` | BB (branco) | Sheet, card, modal |
| `--mooduo-surface-dark` | `#1B1D21` | BB | Menu lateral, moldura PDV, toast, barra em lote |
| `--mooduo-text` | `#1B1D21` | BB | Texto principal |
| `--mooduo-text-muted` | `#5B5F66` | BB | Texto secundário |
| `--mooduo-border` | `#E1E1E6` | Mooduo | Bordas e divisores (a Linha `#E3E1DA` não é usada) |
| `--mooduo-border-strong` | `#8C9097` | DER | Borda de input (3,2:1, contraste não textual) |
| `--mooduo-success` (+`-soft`) | `#14703F` / `#E3F2E8` | BB / DER | Sincronizado, autorizado |
| `--mooduo-syncing` (+`-soft`) | `#2F5BD3` / `#E6ECFA` | BB / DER | Sincronizando |
| `--mooduo-warning` = `--mooduo-offline` (+`-soft`) | `#8A5300` / `#FCEFD6` | BB | Operando local, pendente, contingência |
| `--mooduo-danger` (+`-hover`, `-soft`) | `#B42318` / `#8F1C13` / `#FDECEA` | BB / DER | Conflito, rejeitado, destrutivo |
| `--mooduo-segment-retail/restaurant/service` | Verde / Azul / Cinza Médio | BB §04 | Só em tags de segmento |
| `--mooduo-chart-1/2/3` | Verde → Azul → `#9AA0A6` | BB §06-B / DER | Séries de gráfico; **status nunca são séries** |

### 7.3 Contraste verificado (WCAG 2.x)

| Par (texto / fundo) | Razão | AA texto normal |
|---|---|---|
| Grafite / Branco · Papel | 16,88 · 15,47 | ✅ |
| Cinza Médio / Branco · Papel | 6,42 · 5,88 | ✅ |
| Branco / Verde Mooduo · hover | 6,45 · 9,30 | ✅ |
| Verde Mooduo / primary-soft | 5,50 | ✅ |
| Azul Nuvem / Branco · secondary-soft | 5,90 · 4,99 | ✅ |
| Sincronizado / Branco · soft | 6,14 · 5,30 | ✅ |
| Operando local / Branco · `#FCEFD6` | 6,33 · 5,56 | ✅ |
| Erro / Branco · soft | 6,57 · 5,75 | ✅ |
| Branco / Erro · danger-hover | 6,57 · 8,96 | ✅ |
| `#8C9097` (borda de input) / Branco | 3,21 | ✅ (≥ 3:1, UI não textual) |
| Dark mode provisório: todos os textos sobre `#1E2126` | ≥ 5,98 | ✅ |

### 7.4 Regras de uso

- Mínimo WCAG AA: 4,5:1 texto normal; 3:1 texto ≥ 24px ou bordas de controle.
- **Vermelho só quando há ação a tomar** (conflito, rejeição, destrutivo). Falta de internet é âmbar [BB §08].
- Status sempre com ícone + texto; cores distinguíveis em monitor ruim e para daltônicos (verde/âmbar/vermelho diferem também em luminância e ícone).
- Azul Nuvem = nuvem/sincronização/links; não usar para ações primárias.
- Dark mode: tokens `[data-theme="dark"]` já previstos como **provisórios [DER]**, fora do MVP; requer aprovação de marca.

---

## 8. Iconografia — `assets/icons.svg`

| Item | Especificação | Fonte |
|---|---|---|
| Estilo | Linear, traço 2px, grade 24px, cantos raio 2px, terminais redondos | [BB §05] |
| Estado ativo | Vira preenchido (lógica sólido/contorno do símbolo) | [BB §05] |
| Biblioteca | **Lucide** (ISC), ajustada ao raio | [BB §05] |
| Tamanhos | 16px inline · 20px botões · 24px navegação · **28–32px PDV, sempre com rótulo** | Briefing + [BB §05] |

| Contexto | Ícones (nome Lucide) |
|---|---|
| Sincronização | `cloud-check`, `refresh-cw`, `cloud-off`, `triangle-alert` |
| PDV / pagamento | `qr-code` (Pix), `credit-card` (Cartão/TEF), `banknote` (Dinheiro), `percent` (Desconto), `x` (Cancelar item) |
| Ações | `pencil`, `trash`, `check`, `filter`, `layers` (agrupar), `star` (favorito), `search` |
| Navegação / views | `arrow-left`, `menu`, `list`, `kanban`, `file-text` (documento fiscal) |

O sprite `mooduo_design/assets/icons.svg` contém esses símbolos; uso: `<svg class="mo-icon"><use href="assets/icons.svg#cloud-check"/></svg>`.

---

## 9. Padrões de Interação (Odoo-like)

### 9.1 Ações em lote

| Passo | Comportamento |
|---|---|
| Seleção | Checkbox na linha; checkbox do cabeçalho seleciona a página; Shift+clique seleciona intervalo |
| Barra | Aparece no rodapé (sticky): "**N selecionados**" + até 4 ações (Sincronizar, Exportar, Imprimir, Arquivar) + "×" |
| Mais ações | Além de 4, entram em "Mais ▾" |
| Feedback | Toast: "Sincronizar: 3 registros." Erros parciais: toast + badge na linha afetada |
| Destrutivo em lote | Excluir/cancelar em lote → confirmação (9.3) com a contagem |

### 9.2 Wizards

- Abrem em modal (`target="new"`); foco automático no campo de ação (`default_focus`).
- "Cancelar" sempre presente (secundário, à esquerda do primário).
- Primário desabilitado até os obrigatórios estarem preenchidos.
- Mais de 5 campos ou mais de uma decisão → vira stepper (3.6).

### 9.3 Confirmações destrutivas

| Ação | Confirma? | Conteúdo do modal |
|---|---|---|
| Excluir venda, cancelar NFC-e, cancelar venda paga, estornar pagamento, excluir cadastro em uso | **Sim** | Título em pergunta ("Cancelar a NFC-e da venda V-4822?"), bloco de consequência, botão perigo com o verbo da ação, secundário "Manter …" |
| Remover item do carrinho, trocar mesa, descartar rascunho, arquivar | **Não** — executa e oferece **"Desfazer"** no toast por 5s | — |
| Salvar, confirmar, sincronizar | Não | — |

### 9.4 Feedback de sincronização

| Evento | Feedback | Nunca |
|---|---|---|
| Perdeu internet | Indicador âmbar + banner "**Sem internet.** Pode continuar vendendo — 7 vendas serão enviadas quando a conexão voltar." | Modal, som, vermelho, "erro de conexão" |
| Reconectou | Indicador azul "Sincronizando… 12 de 48" | Bloquear a tela |
| Concluiu | Toast 4s: "148 vendas enviadas para a nuvem." | Toast a cada registro |
| Conflito | Indicador vermelho com contador + badge na linha + banner "2 cadastros precisam de revisão. Revisar agora" | Resolver em silêncio sem auditoria |
| NFC-e em contingência | Badge âmbar "Em contingência" na venda; nada interrompe o caixa | Pedir confirmação para emitir em contingência |

---

## 10. Aplicações por Módulo

### 10.1 PDV Varejo (`mooduo_pos_retail`)

| Aspecto | Especificação |
|---|---|
| Tela | Barra superior (símbolo + "Caixa 02 · Empório Central" + indicador) · grade de produtos (cards ≥ 88px, nome 16–20px, preço 20px tabular) · comanda à direita 360px |
| Comanda | Linhas "2× Café 250g … R$ 59,80" em 16–20px; total "R$ 88,30" em 36px Inter 600 tabular |
| Pagamento | `xl` 56px: **Pagar com Pix** (primário, largura total) · Dinheiro · Cartão (neutros) [BB §06-A] |
| Finalizar | Stepper Itens → Pagamento → Nota fiscal (3.6); NFC-e sai sozinha, inclusive em contingência |
| Cores | Indicador híbrido no topo; estoque negativo = badge âmbar "Sem estoque" (não vermelho, não bloqueia) |
| Primeira venda | Tour de 3 passos (4.7, 12.3) |
| Teclado | F2 buscar produto, F4 pagar, Esc voltar — atalhos exibidos no rótulo em tooltip |

### 10.2 PDV Restaurante (`mooduo_pos_restaurant`)

| Aspecto | Especificação |
|---|---|
| Tela | Kanban de mesas por salão (cards quadrados ≥ 120px) + comanda lateral da mesa aberta |
| Status de mesa | Livre (verde + "Livre") · Ocupada (azul + pessoas · tempo · valor) · Aguardando pagamento (âmbar) |
| Interação | **Toque** para abrir mesa e adicionar itens; **sem drag-and-drop** |
| Ações | Fechar conta (primário) · Dividir · Transferir mesa (secundários) |
| Fechar conta | Stepper: Conferir itens → Dividir (opcional) → Pagamento → Nota fiscal |
| Modos | Mesa / Para levar / Delivery como pills no topo da comanda |
| Cozinha (`mooduo_kds`) | Kanban Em preparo · Pronto · Entregue; card com tempo decorrido; continua recebendo pedidos offline |

### 10.3 Serviços (`mooduo_service`)

| Aspecto | Especificação |
|---|---|
| Tela | Kanban de OS por etapa + form detalhado com chatter |
| Etapas | Agendada · Em execução · Concluída · Faturada (status bar no form; colunas no kanban) |
| Ações | Iniciar → Pausar → Concluir → Faturar: **só a próxima ação aparece como primária** |
| Form OS | Seções ≤ 5 campos: Cliente · Equipamento · Execução · Peças e mão de obra (notebook) · Fiscal (NFS-e) |
| Abrir OS | Stepper: Cliente → Serviço → Agenda |

### 10.4 Retaguarda (`mooduo_estoque`, `mooduo_financeiro`, `mooduo_compras`, `mooduo_fiscal_br`, `mooduo_relatorios`, `mooduo_cloud_consolidacao`)

| Aspecto | Especificação |
|---|---|
| Telas | Form com chatter, list com filtros/agrupamentos, dashboards |
| Navegação | Menu lateral Grafite com logo horizontal negativo; seletor de empresa + indicador no control panel |
| Densidade | Linhas 40px (32px opcional), corpo 13px, células 13px (metadados 12px) |
| Dashboard | KPIs em cards (valor 24px tabular, rótulo 12px muted); "Visão geral · 3 empresas"; "● 7 de 7 caixas sincronizados" [BB §06-B] |
| Gráficos | Ordem Verde → Azul → Cinza; status nunca como série de dados [BB §06-B] |
| Multi-company | Coluna/grupo "Empresa" disponível em todas as listas transacionais; facet de empresa sempre removível |

---

## 11. Diretrizes de Implementação

### 11.1 Estrutura de arquivos (implementada)

```
mooduo_design/
├── tokens/
│   ├── colors.css          # paleta BB + semânticos + dark provisório
│   ├── typography.css      # Inter (@font-face local) · JetBrains Mono
│   ├── spacing.css         # base 4px, grid 12/8/4, alturas de controle, ícones
│   └── radius.css          # raios, anel de foco, motion
├── components/
│   ├── button.css          # .mo-btn + dropdown
│   ├── badge.css           # .mo-badge + .mo-tag (segmentos)
│   ├── input.css           # (adição) campos base
│   ├── status-bar.css      # .mo-statusbar
│   ├── sync-indicator.css  # .mo-sync + .mo-banner + .mo-toast
│   ├── control-panel.css   # breadcrumb, busca, facets, painel, switcher, pager, empresa
│   ├── modal.css           # .mo-modal (wizard e destrutivo)
│   ├── stepper.css         # (adição) fluxos em passos
│   └── tour.css            # (adição) tour de 3 passos
├── views/
│   ├── form.css            # sheet, group, notebook, totais, chatter
│   ├── list.css            # list, decorações, barra em lote
│   └── kanban.css          # colunas, cards, drop zone, mesas
├── assets/
│   ├── icons.svg           # sprite Lucide
│   ├── mooduo-symbol.svg · mooduo-symbol-negative.svg · mooduo-logo-horizontal.svg
└── mooduo.css              # @import de tudo + base mínima
docs/design-system/preview.html   # vitrine navegável de todos os componentes
```

Convenções: prefixo `.mo-`, BEM leve (`.mo-card__title`, `.mo-btn--primary`), estado por atributo ARIA (`aria-current`, `aria-selected`, `aria-busy`, `data-state`). Componentes só consomem tokens semânticos (`--mooduo-primary`), nunca primitivos (`--mooduo-green-500`).

Mapeamento de classes Odoo → Mooduo (para o renderer de views do Mooduo):

| Arch / classe Odoo 19 | Classe Mooduo |
|---|---|
| `btn-primary` / `btn-secondary` / `btn-danger` | `.mo-btn--primary` / `--secondary` / `--danger` |
| `widget="statusbar"` | `.mo-statusbar` |
| `widget="badge"` + `decoration-*` | `.mo-badge--{synced,pending,conflict,…}` |
| `<sheet>` / `oe_title` / `<group>` / `<notebook>` | `.mo-sheet` / `.mo-sheet__title` / `.mo-group` + `.mo-inner-group` / `.mo-notebook` |
| `div name="button_box"` | `.mo-button-box` + `.mo-smart-btn` |
| `<chatter/>` | `.mo-chatter` |
| `<list>` + `decoration-*` | `.mo-list` + `tr.decoration-*` |
| `<kanban>` + `t-name="card"` | `.mo-kanban` + `.mo-card` |
| `o_control_panel_*` | `.mo-control-panel__{crumbs,actions,search,status,nav}` |
| Dialog `target="new"` + `<footer>` | `.mo-modal` + `.mo-modal__footer` |

### 11.2 Ordem de implementação

| # | Entrega | Pronto quando |
|---|---|---|
| 1 | Tokens (cores, tipografia, espaçamento, raio) | Nenhum HEX fora de `tokens/` (lint) |
| 2 | Componentes base: botões, badges, inputs | Todos os estados da vitrine |
| 3 | Control panel + indicador híbrido + banner/toast | 4 estados ligados ao serviço de sync real |
| 4 | List view (mais usada no PDV) | Seleção, lote, decorações, toque 56px |
| 5 | Form view | Sheet, group ≤ 5 campos, notebook, chatter on/off |
| 6 | Kanban view | Agrupado, drag (retaguarda), mesas (toque) |
| 7 | Modais/wizards + stepper + tour | Foco, Esc, destrutivo, tour de 3 passos |

### 11.3 Critérios de validação

| Critério | Como verificar |
|---|---|
| Consistência | Todos os primários usam `.mo-btn--primary`; 1 primário por tela (lint de template) |
| Acessibilidade | axe-core sem violações AA; tabela 7.3 mantida; foco visível em todo controle; status com texto |
| Responsividade | PDV utilizável em 10" (1280×800) e 15" (1366×768 / 1920×1080) sem rolagem horizontal; alvos ≥ 56px |
| Híbrido visível | Indicador presente em 100% das telas (teste E2E); offline nunca exibe vermelho nem "erro" |
| Odoo-like | Usuário de Odoo identifica form/list/kanban/search em teste de 5 minutos sem instrução |
| Marca | Só Inter (UI) e JetBrains Mono (código); logo nunca em Azul ou cor de status; "Mooduo" grafado corretamente |
| Simples e direto | Checklist da seção 12.2 aprovado para cada tela nova |
| Offline | Fontes e ícones carregam sem internet (sem CDN) |

---

## 12. Usabilidade (Simples e Direto)

> Fonte: brief complementar de usabilidade do usuário, texto integral em [`docs/Mooduo_Usabilidade.md`](Mooduo_Usabilidade.md). Regras, checklist e exemplos abaixo são **literais do brief**; a coluna "Aplicação no Design System" e a seção 12.4 são deste DS. Em caso de divergência, o brief prevalece.
>
> **Instrução principal:** o Mooduo deve ser **fácil de usar antes de ser completo**. A interface prioriza a clareza sobre a densidade de informação. O usuário não deve precisar de treinamento para realizar as tarefas do dia a dia.

### 12.1 Regras de usabilidade (obrigatórias)

| # | Regra (brief) | Aplicação no Design System |
|---|---|---|
| U1 | **Uma tarefa por tela.** Cada tela tem um objetivo claro. Se houver mais de uma ação principal, a tela está errada. | Um único `.mo-btn--primary` por tela/modal (lint, 11.3). Retaguarda: topo direito do header; PDV/wizard: rodapé direito |
| U2 | **Pouca informação visível.** Mostre apenas o essencial para a tarefa. Informações secundárias ficam em abas, seções recolhidas ou telas de detalhe. | Secundário vai para `<notebook>`/`<page>`, seção recolhida ou form de detalhe; chatter oculto no PDV (3.1) |
| U3 | **Passo a passo didático.** Fluxos complexos (ex: fechar venda, emitir NFC-e) são divididos em etapas visíveis, com indicador de progresso. | `.mo-stepper` (3.6, 4.7): finalizar venda/NFC-e, fechar conta, abrir OS; máx. 4 passos; "Voltar" sempre disponível |
| U4 | **Feedback imediato e curto.** Toda ação tem resposta visual em menos de 1 segundo: **Sucesso** — mensagem verde curta ("Venda finalizada"); **Erro** — mensagem vermelha clara, dizendo **o que fazer** (não apenas o que falhou); **Processando** — spinner ou botão em estado de loading. | Sucesso: toast com ícone ✓ verde (`.mo-toast`) ou badge `--synced`; Erro: `.mo-field-error` / banner `--conflict` em `--mooduo-danger` + ação; Processando: `aria-busy="true"` no botão (4.1). Resposta otimista local < 1s (latência PDV < 500ms da arquitetura) |
| U5 | **Sem jargão técnico.** Use palavras do dia a dia do lojista/restaurante/prestador. "Salvar" em vez de "Persistir". "Sincronizar" em vez de "Replicar". | Vocabulário 12.4 [BB §04] em rótulos, mensagens e estados |
| U6 | **Botões grandes e claros.** Ação principal sempre destacada (cor primária, tamanho grande). Ações secundárias discretas. | Primário Verde Mooduo; PDV `xl` 56px, tablet/wizard `lg` 44px; secundárias em `--secondary`/`--tertiary` ou "Mais ▾" |
| U7 | **Nunca esconda o status híbrido.** O usuário sempre sabe se está online, offline ou sincronizando — mas sem alarmismo. | `.mo-sync` em toda tela (4.3); offline em âmbar "operando local", sem modal/som; vermelho só em conflito com ação |
| U8 | **Confirmação só para ações destrutivas.** Não peça confirmação para salvar, avançar ou adicionar item. | Tabela 9.3; reversíveis executam direto com "Desfazer" no toast |
| U9 | **Máximo de 5 campos por seção visível.** Se precisar de mais, agrupe em blocos ou abas. | `<group string>` com ≤ 5 campos (3.1); excedentes em novo bloco ou `<page>`; modais idem (4.6) |
| U10 | **Mensagens curtas e acionáveis.** Ex: "Internet caiu. O sistema continua funcionando e sincroniza depois." (não: "Erro de conexão com o servidor remoto.") | Até 2 frases: o que aconteceu + o que acontece/fazer; botão com verbo; textos do banner/toast em 9.4 |

**Recomendações extras deste Design System (não fazem parte do brief):**

| # | Recomendação | Motivo |
|---|---|---|
| R1 | Ação primária sempre no mesmo lugar (topo direito na retaguarda; rodapé direito no PDV e wizards) | Reforça U1/U6 com memória muscular |
| R2 | Padrões inteligentes: empresa, data, caixa e "Consumidor final" pré-preenchidos; último método de pagamento sugerido; busca aceita CPF/CNPJ com ou sem máscara | Menos digitação; reforça U2 |

### 12.2 Checklist de validação (antes de entregar uma tela)

- [ ] Qual é a **única tarefa principal** desta tela?
- [ ] Um usuário novo consegue realizar essa tarefa **sem treinamento**?
- [ ] Há **mais de 5 informações** competindo por atenção? Se sim, o que pode ser ocultado?
- [ ] Toda ação tem **feedback visual** claro e curto?
- [ ] As mensagens de erro dizem **o que fazer**, não apenas o que falhou?
- [ ] O **status híbrido** (online/offline/sincronizando) está visível sem precisar clicar?
- [ ] Os botões de ação principal estão **grandes e destacados**?
- [ ] A linguagem é **do dia a dia do cliente**, sem jargão técnico?

### 12.3 Exemplos práticos

| Situação | ❌ Errado | ✅ Certo |
|----------|----------|----------|
| Erro ao emitir NFC-e | "Falha na comunicação com SEFAZ. Código 539." | "Não foi possível emitir a nota agora. A venda foi salva e será enviada automaticamente quando a conexão voltar." |
| Tela de venda | 20 campos fiscais visíveis | Apenas produto, quantidade, total e botão "Finalizar". Dados fiscais em aba separada. |
| Sincronização | "Sync status: pending (3 items)" | "3 vendas aguardando envio. Sincronizando..." |
| Ação destrutiva | Botão "Excluir" sem confirmação | Modal: "Excluir esta venda? Essa ação não pode ser desfeita." [Cancelar] [Excluir] |
| Onboarding | Manual de 50 páginas | Tour guiado de 3 passos na primeira venda. |

Componentes que implementam os exemplos: NFC-e → badge `--contingency` + mensagem U10; tela de venda → form operacional (3.1) com aba "Dados fiscais"; sincronização → `.mo-sync[data-state="syncing"]` com meta "3 vendas aguardando envio"; ação destrutiva → `.mo-modal--danger` (4.6, 9.3); onboarding → `.mo-tour` (4.7): (1) Toque no produto → (2) Confira o total → (3) Escolha o pagamento, pulável, uma vez por operador.

> **Resumo (brief):** *Construa menos, com mais clareza.* Cada tela deve ser óbvia para um usuário de primeira viagem. Esconda o complexo, mostre o essencial, dê feedback curto e claro, e nunca deixe o usuário sem saber o que aconteceu ou o que fazer em seguida.

### 12.4 Vocabulário de interface [BB §04]

| Usa | Evita |
|---|---|
| Salvar | Persistir |
| Operação, venda | Transação |
| Loja, restaurante, oficina | Unidade de negócio |
| Sincronizar | Replicar |
| Sem internet / operando local | Erro de conexão |
| Módulo | Add-on / plugin |
| Empresa / CNPJ | Tenant / entidade |
| Caixa | Terminal POS |
| Cliente | Usuário final |
| Nota fiscal | Documento eletrônico |
| Começar / ativar | Implementar / deploy |

---

## Fontes

| Referência | O que confirma |
|---|---|
| [Brief de usabilidade — `docs/Mooduo_Usabilidade.md`](Mooduo_Usabilidade.md) | Regras U1–U10, checklist e exemplos da seção 12 |
| Mooduo Brand Book v1.0 (PDF anexado pelo usuário, nov/2026, página única) — §01 a §08 | Paleta, tipografia, iconografia, tom de voz, arquitetura de marca, regras Faça/Não faça, aplicações de PDV e dashboard |
| [Odoo 19.0 — View architectures](https://www.odoo.com/documentation/19.0/developer/reference/user_interface/view_architectures.html) | `<form>`/`<header>`/`<sheet>`/`<footer>`/`button_box`/`oe_title`/`<chatter/>`; `statusbar_visible`, `clickable`; `default_focus`; `<list>` com `decoration-*`, `editable`, `multi_edit`, `optional`; `<kanban>` com `t-name="card"`, `quick_create`, `highlight_color`; `<search>` com `filter`, `group_by`, `searchpanel` |
| [Odoo 19.0 — Window actions (`target="new"`)](https://www.odoo.com/documentation/19.0/developer/reference/backend/actions.html) | Abertura de form em diálogo |
| `odoo/odoo` 19.0 — [`addons/web/static/src/search/control_panel/control_panel.xml`](https://github.com/odoo/odoo/blob/19.0/addons/web/static/src/search/control_panel/control_panel.xml) | Áreas `o_control_panel_breadcrumbs`, `o_control_panel_actions`, `o_control_panel_navigation`; slot `control-panel-selection-actions` |
| `odoo/odoo` 19.0 — [`addons/web/static/src/views/fields/statusbar/statusbar_field.js`](https://github.com/odoo/odoo/blob/19.0/addons/web/static/src/views/fields/statusbar/statusbar_field.js) | Opção `clickable`, `statusbar_visible` |
| `odoo/odoo` 19.0 — [`addons/web/static/src/views/kanban/kanban_arch_parser.js`](https://github.com/odoo/odoo/blob/19.0/addons/web/static/src/views/kanban/kanban_arch_parser.js) | Template raiz `card` |
| `odoo/odoo` 19.0 — [`addons/web/static/src/views/form/form_arch_parser.js`](https://github.com/odoo/odoo/blob/19.0/addons/web/static/src/views/form/form_arch_parser.js) | Atributo `default_focus` |
| `odoo/odoo` 19.0 — [`addons/mail/static/src/chatter/web/form_compiler.js`](https://github.com/odoo/odoo/blob/19.0/addons/mail/static/src/chatter/web/form_compiler.js) | Tag `<chatter/>` no form |
| `odoo/odoo` 19.0 — [`addons/pos_restaurant`](https://github.com/odoo/odoo/tree/19.0/addons/pos_restaurant) | Referência de floor plan/mesas no PDV restaurante |
| [Lucide](https://lucide.dev) (ISC) | Biblioteca de ícones base |
| [WCAG 2.2 — Contrast (Minimum) 1.4.3 e Non-text Contrast 1.4.11](https://www.w3.org/TR/WCAG22/) | Limiares 4,5:1 e 3:1 |
