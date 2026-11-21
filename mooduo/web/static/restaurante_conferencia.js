/* Conferência impressa: abre pronta para imprimir (?auto=1). Enter imprime, T e A trocam o papel, Esc volta à conta. */
(function () {
  var corpo = document.body;
  function imprimir() { window.print(); }
  var botao = document.getElementById("cf-imprimir");
  if (botao) botao.addEventListener("click", imprimir);
  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    var k = (e.key || "").toLowerCase();
    var foco = document.activeElement;
    var emLink = foco && foco.tagName === "A";
    if (k === "enter" && !emLink) { e.preventDefault(); imprimir(); }
    else if (k === "t") { location.search = "?formato=termica"; }
    else if (k === "a") { location.search = "?formato=a4"; }
    else if (k === "escape") {
      if (window.opener && !window.opener.closed) window.close();
      else location.href = corpo.dataset.voltar || "/restaurante";
    }
  });
  if (corpo.dataset.auto === "1") setTimeout(imprimir, 300);
  if (botao) botao.focus();
})();
