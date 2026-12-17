# Padrão de Fechar, Descartar, Cancelar, Voltar e o X

Vale para toda tela, janela (modal), gaveta e passo a passo novos e para os que forem mexidos.
O que já existe no código está marcado como **existente**; o que é novo está marcado como **NOVO**.
Nada aqui muda arquivo protegido (base.html, _arch.html, _ui.html, mooduo.css, apple.css, tokens.css, mooduo.js, app.py).

## 1. Qual rótulo usar

| Situação | Rótulo exato | Tipo de botão |
|---|---|---|
| Formulário ou janela com campos que o usuário pode ter alterado e que vão ser gravados com **Salvar** | **Descartar** | secundário (existente) |
| Pergunta ou ação ("Tem certeza?", abrir caixa, sangria, aplicar desconto) em que o usuário pode desistir | **Cancelar** | secundário |
| Janela ou tela só de consulta (relatório, detalhe, recibo, conta já fechada) | **Fechar** | secundário (ou primário se for o único botão) |
| Passo anterior de um assistente, ou volta de uma tela de consulta para a lista | **Voltar** | secundário ou link |
| Cabeçalho de janela ou gaveta (canto superior direito) | **X** com nome acessível "Fechar" | botão de ícone |

Regras de redação:
- **Descartar** abandona o que foi digitado. Nada é gravado e nada é apagado do sistema. Nunca use "Descartar" para apagar um registro (isso é "Arquivar" ou "Excluir", com confirmação).
- **Cancelar** não deve ser o botão que desiste quando a ação é "cancelar" algo do negócio (venda, nota, pedido). Nesse caso o botão que desiste é **Manter a venda**, **Manter a nota**, **Voltar** (o texto diz o que se mantém) e o botão de confirmar leva o nome da ação ("Cancelar venda"). Assim "Cancelar" nunca significa duas coisas na mesma janela.
- **Fechar** não existe em tela que tem campo editável. Se a tela tem **Salvar**, o par é **Salvar** e **Descartar**.
- **Voltar** nunca fecha janela. Voltar leva a outra tela ou passo.
- Rótulos sempre em português, com inicial maiúscula, sem ponto, sem reticências e sem emoji. Não use "OK", "Sair", "Dispensar", "Fechar janela" nem "×" como texto.

## 2. Posição e estilo

- **Botão secundário**: classe `o-btn o-btn-secondary` (34 px de altura, canto 4 px, borda 1 px, sem sombra). No celular (até 700 px) a altura é 44 px (existente em mooduo.css).
- **Salvar** é o primário (`o-btn o-btn-primary`, verde). Só há **um** primário por barra ou rodapé.
- **Ordem em formulário e em janela de formulário**: primário primeiro (à esquerda), secundário depois. Isso já é assim em `record_form.html:9-12` e nos rodapés de janela (`boleto_form.html:41`).
- **Exceção documentada (telas de toque em tempo real: PDV e restaurante)**: nas janelas de `.o-modal-acoes` o secundário fica à esquerda e o primário à direita, como hoje. Não misturar as duas ordens na mesma janela.
- **Descartar não é vermelho**: ele não destrói dado. Fica secundário, com texto normal.
- **NOVO, opcional, depende de CSS global**: com alteração não salva, o Descartar poderia ganhar texto em cor de perigo (`.o-form-buttons.is-dirty`; a classe `is-dirty` já é posta pelo `mooduo.js`, mas não tem estilo). Não implementar sem autorização do Italo para mexer em mooduo.css.
- **O X**: `<button type="button" class="o-btn-icon" data-dialog-close aria-label="Fechar">{{ ui.icon('x') }}</button>` (existente em `_io.html:20`). Fica no canto superior direito do cabeçalho de janela ou gaveta, alvo de toque de 44 × 44 px no celular. Não usar "×" em texto nem classe própria só para o X. Em tela cheia (formulário, lista) **não há X**; use o par Salvar e Descartar e as migalhas.
- Janela com só consulta e rodapé: o botão "Fechar" no rodapé é suficiente; o X é opcional. Janela com formulário: X no cabeçalho **e** Salvar/Descartar no rodapé.

## 3. Alterações não salvas

- Formulário de registro (`record_form`, `form[data-dirty-track]`): ao digitar, o `mooduo.js` marca `.is-dirty` na barra de botões (existente).
  - Navegar por link, migalha ou menu com `.is-dirty`: o `spa.js` pergunta **"Há alterações não salvas. Sair mesmo assim?"** (existente, `spa.js:212`).
  - Fechar a aba ou recarregar: o navegador mostra o aviso padrão (`beforeunload`, existente).
  - Descartar com `data-descartar`: hoje volta no histórico **sem perguntar** quando há `.is-dirty`. **NOVO, pendente:** perguntar "Há alterações não salvas. Descartar mesmo assim?" exige alterar `mooduo.js` (arquivo global) e foi **adiado** por não estar autorizado; até lá, o aviso só aparece nos links normais (`spa.js`) e no `beforeunload`.
  - Sem alteração: Descartar e qualquer saída acontecem sem pergunta.
- Janela (modal) com formulário: hoje **não há** pergunta. Esc e Descartar fecham direto. **NOVO (fase 2, não prometer):** perguntar com a janela de confirmação já existente (`#confirm-dialog`, `data-confirm`) quando houver campo alterado. Até lá, janela de formulário deve ser curta (poucos campos) para que perder o que foi digitado custe pouco.
- Depois de **Salvar** com sucesso: o formulário de registro permanece no registro (modo leitura/edição, como o `record_form` faz hoje, com o aviso "Salvo"); janela de formulário fecha sozinha e atualiza a tela de trás; passo a passo vai para o próximo passo ou para a tela de resultado. Salvar com erro de validação: **não** fecha, mostra o erro no topo e mantém o que foi digitado.

## 4. Descartar: para onde volta

- Veio de outra tela do sistema (lista, fatura, painel): Descartar volta **no histórico**, mantendo busca, filtro e página. Marcar o link com `data-descartar` e `href` da lista (o `href` é o plano B sem JavaScript).
- A tela é permanente e sem lista acima (Configurações, Layout de documento, Modelo técnico): o `href` aponta para a **própria tela**. Recarregar descarta o digitado. **Não** usar `data-descartar` nesses casos.
- Janela (modal): Descartar é `<button type="button" data-dialog-close>` e só fecha a janela.

## 5. Por tipo de componente

| Componente | Fechar/desistir | Esc | Celular (390) |
|---|---|---|---|
| **Formulário de registro** | Salvar + Descartar no topo; sem X | não faz nada | os dois botões na mesma linha, 44 px, quebram em duas linhas se faltar espaço |
| **Janela de formulário** (`<dialog class="o-modal">`) | X no cabeçalho + Salvar/Descartar no rodapé | fecha a janela (comportamento nativo do `<dialog>`, existente) | largura `min(480px, 100vw − 32px)` (existente); rodapé com botões de 44 px |
| **Janela de confirmação** | Confirmar (ação) + Cancelar, no rodapé; sem X | fecha (= Cancelar) | idem |
| **Janela de consulta** | Fechar no rodapé (X opcional) | fecha | idem |
| **Gaveta / painel lateral** | X no cabeçalho com nome "Fechar o painel" | fecha a gaveta quando a tela já tem esse atalho (restaurante: `restaurante_mapa.js:376`) | a gaveta ocupa a largura; o véu atrás também fecha ao toque |
| **Passo a passo (assistente)** | Voltar (passo anterior), Continuar (primário), Cancelar no primeiro passo | Esc só se não há dado digitado | os botões ficam no rodapé fixo |
| **Tela de consulta** (relatório, detalhe sem edição) | migalhas; botão Voltar só se não há migalha | — | — |

## 6. Tecla Esc

- Janela `<dialog>`: Esc fecha (nativo). Não capturar Esc para outra coisa dentro de janela aberta.
- Telas em tempo real do restaurante têm atalhos próprios (`restaurante_*.js`: Esc limpa busca ou volta). Eles valem quando **não** há janela aberta.
- Formulário de registro: Esc não faz nada (evita perder o que foi digitado).

## 7. Acessibilidade

- X: `aria-label="Fechar"` (ou "Fechar o painel" na gaveta). Ícone `ui.icon('x')` com `aria-hidden`.
- Janela: `aria-label` ou `aria-labelledby` com o título.
- Ao abrir uma janela, o foco vai para o primeiro campo ou para o botão primário; ao fechar, volta para quem abriu (comportamento nativo de `showModal()`).

## 8. Exemplos prontos

Formulário (topo):
`<button type="submit" form="record-form" class="o-btn o-btn-primary" data-loading-text="Salvando…">Salvar</button>`
`<a class="o-btn o-btn-secondary" href="/clientes" data-descartar>Descartar</a>`

Janela de formulário (rodapé):
`<footer><button type="submit" class="o-btn o-btn-primary">Salvar</button><button type="button" class="o-btn o-btn-secondary" data-dialog-close>Descartar</button></footer>`

Janela de consulta:
`<footer><button type="button" class="o-btn o-btn-secondary" data-dialog-close>Fechar</button></footer>`

Confirmação de ação do negócio (PDV):
`<button class="o-btn o-btn-secondary" type="button" data-dialog-close>Manter a venda</button>`
`<button class="o-btn o-btn-danger" type="submit">Cancelar venda</button>`

## 9. O que não fazer

- Dois botões para a mesma saída na mesma janela ("Cancelar" e "Fechar").
- "Descartar" em tela sem campo editável, ou "Fechar" em tela com Salvar.
- Atributos próprios de fechamento em tela nova (`data-fechar`, `data-modal-fechar`, `data-fechar-dlg`, `data-embed-close`). Telas antigas de tempo real podem manter o script, mas o markup novo usa `data-dialog-close`.
- "×" em texto, ✕ em texto, ícone de X com classe própria.
- Fechar a janela de formulário quando o salvamento deu erro.
