(function () {
  "use strict";
  if (document.documentElement.dataset.pontoRegistrosEvents) return;
  document.documentElement.dataset.pontoRegistrosEvents = "1";
  document.addEventListener("change", function (event) {
    if (!(event.target instanceof HTMLInputElement)) return;
    var alvo = event.target;
    if (!alvo.matches("[data-ponto-selecao], [data-ponto-selecionar-todos]")) return;
    var lista = alvo.closest(".ponto-lista");
    if (!lista) return;
    var todos = lista.querySelector("[data-ponto-selecionar-todos]");
    var itens = Array.from(lista.querySelectorAll("[data-ponto-selecao]"));
    if (alvo === todos) itens.forEach(function (input) { input.checked = todos.checked; });
    var marcados = itens.filter(function (input) { return input.checked; }).length;
    todos.checked = marcados === itens.length;
    todos.indeterminate = marcados > 0 && marcados < itens.length;
    if (!marcados) {
      var menu = lista.closest(".o-action-manager")?.querySelector(".ponto-imprimir-selecao");
      if (menu) menu.open = false;
    }
  });
  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.button !== 0 ||
        event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (!(event.target instanceof Element) ||
        event.target.closest("a, button, input, select, textarea")) return;
    var row = event.target.closest(".ponto-linha");
    if (!row || !row.closest(".ponto-lista") || window.getSelection()?.toString()) return;
    row.querySelector("a[href]")?.click();
  });
})();
