// Mooduo — escolha de aparência (sistema, claro ou escuro), guardada neste navegador.
// A escolha vale já no carregamento (script curto no <head>) e aqui só cuida da tela de Configurações.
// Os ouvintes ficam no <html>, não no document: o spa.js solta os do document a cada troca de tela.
(function () {
  "use strict";
  var K = "mooduo-theme", root = document.documentElement;
  function get() { try { return localStorage.getItem(K) || "system"; } catch (e) { return "system"; } }
  function aplicar(v) { if (v === "light" || v === "dark") root.setAttribute("data-theme", v); else root.removeAttribute("data-theme"); }
  function marcar() {
    var v = get();
    Array.prototype.forEach.call(document.querySelectorAll("input[name=mooduo-theme]"), function (i) { i.checked = i.value === v; });
  }
  root.addEventListener("change", function (ev) {
    var i = ev.target;
    if (!i || i.name !== "mooduo-theme") return;
    try { localStorage.setItem(K, i.value); } catch (e) { /* sem armazenamento: vale só nesta tela */ }
    aplicar(i.value);
  });
  // a tela troca sem recarregar (spa.js): marca a opção de novo quando o corpo muda
  var t = null;
  new MutationObserver(function () { clearTimeout(t); t = setTimeout(marcar, 30); }).observe(root, { childList: true });
  window.addEventListener("storage", function (ev) { if (ev.key === K) { aplicar(get()); marcar(); } });
  aplicar(get()); marcar();
  document.addEventListener("DOMContentLoaded", marcar);
})();
