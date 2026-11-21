/* Copiar o texto de uma mensagem ao cliente. */
(function () {
  "use strict";
  document.querySelectorAll("[data-msg-copiar]").forEach(function (b) {
    b.addEventListener("click", function () {
      var area = b.closest(".msg").querySelector("[data-msg-texto]");
      var texto = area.value;
      function ok() { var t = b.textContent; b.textContent = "Copiado!"; setTimeout(function () { b.textContent = t; }, 1500); }
      if (navigator.clipboard && navigator.clipboard.writeText) { navigator.clipboard.writeText(texto).then(ok, function () { area.select(); document.execCommand("copy"); ok(); }); }
      else { area.select(); document.execCommand("copy"); ok(); }
    });
  });
})();
