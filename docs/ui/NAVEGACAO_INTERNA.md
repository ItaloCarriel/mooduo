# Navegação interna (sem recarregar a página)

Arquivo: `mooduo/web/static/spa.js` (carregado no `base.html`, sem biblioteca externa — funciona offline).

## O que vai por dentro
- Clique em link interno (menus, migalhas, paginação, filtros, abas de visão Lista/Kanban, "Novo").
- Clique na linha da lista/kanban (`mooduo.js` chama `window.mooduoIr(url)`).
- Envio de formulário GET (busca, filtros, agrupar por) e POST (salvar, ações). O csrf.js carimba o token antes.
  - POST que redireciona: a tela de destino entra e vira uma nova entrada no histórico.
  - POST que devolve a tela com erro de validação: a tela volta com a mensagem; o endereço fica o mesmo.
  - POST que devolve arquivo: o arquivo é baixado e a tela fica.
- Voltar/avançar do navegador, título da aba, tema do usuário e CSS próprio de cada tela (`<head>`).
- Scripts da tela nova (`pagamento.js`, editor XML do Studio, scripts inline simples) rodam de novo;
  `mooduo.js` e o editor Python também. Ouvintes em `document`/`window` e `setInterval` da tela anterior são soltos.
- Indicador: barra fina no topo e "Carregando…" depois de 120 ms; a área `.o-action-manager` esmaece (`.o-spa-busy`).
- Ao terminar: `window.__mooduoNavs` conta as trocas e o evento `mooduo:tela` é disparado no `document`.

## O que continua pelo navegador (carregamento normal)
- `/login`, `/logout`, `/api`, `/static`, `/design`, `/imagem`, `/sync`, `/pdv` (PWA) e `/t/` (páginas públicas).
- Links com `target`, `download`, `data-spa="off"`, de outro domínio, ou terminados em `/pdf`, `/xml`, `/csv`, `/xlsx`, `/zip`.
- Telas com script de tempo real (`pdv_*`, `restaurante_*`, `site-editor`), telas fora do layout do app (login,
  página de erro) ou com script novo no `<head>` — entrar e sair delas recarrega a página.
- Sessão expirada: o servidor manda para `/login` e a página carrega normalmente.
- Qualquer falha na navegação interna: a página carrega do jeito normal (POST só é reenviado se nem chegou ao servidor).

## Para quem escreve script de tela
- Use IIFE e `var`/`function` (o script roda de novo a cada visita; `let`/`const` no topo daria erro).
- Para navegar por código: `window.mooduoIr(url)`; para recarregar a tela atual: `window.mooduoRecarregar()`.
- Para desligar num link ou form específico: `data-spa="off"`.
