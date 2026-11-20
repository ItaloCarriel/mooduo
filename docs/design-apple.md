# Camada visual Apple do Mooduo

O Mooduo segue a **estrutura e o padrão de uso do Odoo** (menus, barra de controle, migalhas, listas,
formulários, kanban, modais, painel de busca). A camada Apple é só pele e movimento por cima disso: nenhum
componente foi removido nem reorganizado.

| Arquivo | Papel |
|---|---|
| `mooduo/web/static/tokens.css` | Todos os tokens (cantos, espaços, tipografia, movimento, material, cores claro/escuro). Carrega **depois** de `/design/mooduo.css` e `mooduo.css`, então sobrescreve os valores sem mudar seletor. |
| `mooduo/web/static/apple.css` | Componentes: navbar/barra de controle com blur, botões, campos, cards, abas, modais, toasts, View Transitions, squircle, correções do modo escuro, `prefers-reduced-motion`. |
| `mooduo/web/static/spa.js` | Troca de tela com `document.startViewTransition` quando o navegador suporta. |

Para mudar o visual, edite os tokens. Para fixar um tema: `<html data-theme="light">` ou `data-theme="dark"`;
sem o atributo vale o tema do sistema (`prefers-color-scheme`).

## Cantos

| Token | Valor | Uso |
|---|---|---|
| `--radius-s` | 8px | chips, itens de menu, campos pequenos |
| `--radius-m` | 12px | botões de ícone, campos, menu de relação |
| `--radius-l` | 16px | menus, painel de busca, toasts, kanban |
| `--radius-card` | 20px | folha de formulário, grupos de configuração, card de login |
| `--radius-sheet` | 28px | modais e sheets |
| `--radius-pill` | 999px | botões, abas, busca, etiquetas |

`corner-shape: squircle` (curva contínua) liga por `@supports` nos cards e modais; sem suporte, vale o `border-radius`.

## Tipografia

Pilha: SF Pro nos aparelhos Apple (`-apple-system`), Inter nos demais. Escala adaptada ao ERP denso:

| Token | Tamanho | Uso |
|---|---|---|
| `--fs-large-title` | 34px | marca no login |
| `--fs-title` | 28px | título do registro |
| `--fs-title-2` | 22px | tela vazia |
| `--fs-title-3` | 18px | título de modal |
| `--fs-headline` | 15px / 600 | títulos de cartão |
| `--fs-body` | 13px | corpo de listas e formulários (em toque, 15px) |
| `--fs-caption` | 12px | rótulos, metadados |

Espaçamento: `--space-1…12` (4, 8, 12, 16, 20, 24, 32, 40, 48px), sempre múltiplos de 4.

## Cores semânticas

| Apple | Token |
|---|---|
| label | `--mooduo-text` |
| secondaryLabel | `--mooduo-text-muted` |
| separator | `--mooduo-border` (e `--hairline`, versão a 80%) |
| systemBlue | `--system-blue` (links, foco) |
| systemGray | `--system-gray` |
| fundo agrupado | `--mooduo-bg` · cartões: `--mooduo-surface` · elevado: `--surface-raised` |

A cor de ação continua o verde Mooduo (`--mooduo-primary`).
Contraste AA: texto ≥ 4,5:1 (claro: label 16,1:1, secondaryLabel 5,9:1; escuro: 15,4:1 e 6,9:1) e borda de controle ≥ 3:1.

## Material translúcido

`--material-filter: blur(20px) saturate(180%)` com fundo `--material-bg` (72%) na navbar e na barra de controle
fixas, e `--material-bg-sheet` (86%) em modais e toasts. Janelas grandes com tabela (busca, exportar, cadastro
embutido) usam 95% para o texto não vazar. **Menus e painéis que nascem dentro de uma barra com blur ficam
opacos** (`--surface-raised`): um `backdrop-filter` aninhado não enxerga a página, só a barra. Sem suporte a
`backdrop-filter`, tudo cai para o fundo opaco.

## Movimento

| Token | Valor | Uso |
|---|---|---|
| `--ease-standard` | `cubic-bezier(.25,.1,.25,1)` | hover, toque, troca de aba |
| `--ease-emphasized` | `cubic-bezier(.4,0,.2,1)` | menus, troca de tela, fundo do modal |
| `--ease-spring` | `cubic-bezier(.34,1.56,.64,1)` | sheet, toast, interruptor, ícones do início |
| `--dur-tap` | 150ms | toque/hover |
| `--dur-fade` | 200ms | menus, fade de tela |
| `--dur-sheet` | 350ms | modais |
| `--press-scale` | .97 | botões, ícones, cards clicáveis em `:active` |

Receitas:

- **Sheet modal**: `@starting-style` parte de `opacity 0; translateY(24px) scale(.96)` e vai a `none` em 350ms com mola (só entrada; fechar é imediato, porque `dialog:not([open])` precisa de `display: none`).
- **Toast**: `@keyframes ap-toast-in` (de `translateY(-24px) scale(.94)`), 350ms com mola; ao fechar sobe 12px e some.
- **Toque**: `transform: scale(.97)` em `:active`, 150ms.
- **Foco**: anel suave de 3px a 38–45% do `--mooduo-focus`; campo sublinhado ganha tinta leve no fundo.
- **Troca de tela**: `document.startViewTransition` no `spa.js`; o fade da raiz dura 200ms e a navbar tem `view-transition-name` próprio, então fica parada. Sem suporte ou com “reduzir movimento”, troca direto.
- **Só `transform` e `opacity` animam.** Cores e sombras mudam de estado sem transição (nada de paint animado, nada de layout).
- **Reduzir movimento**: `prefers-reduced-motion` zera as durações (`--dur-*: 0ms`) e desliga View Transitions; só os spinners seguem girando.

## Desempenho

Sem JS novo além de 8 linhas no `spa.js`; sem biblioteca. O CSS (~20 KB somados) vem com cache por versão (`?v=`).
Nenhum handler novo; nada lê layout.

## Escolha de tema pelo usuário

Em **Configurações → Geral → Aparência** a pessoa escolhe Automático (segue o sistema), Claro ou Escuro.
A escolha fica em `localStorage["mooduo-theme"]` (por navegador) e vira `data-theme` no `<html>`.
`static/tema.js` é um script pequeno e síncrono no `<head>`: aplica o tema antes da primeira pintura (sem piscar) e cuida dos botões da tela de Configurações. Os ouvintes ficam no `<html>` para sobreviver à troca de tela do `spa.js`.
