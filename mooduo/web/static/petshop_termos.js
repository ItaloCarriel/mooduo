/* Copiar o link do termo para o tutor. */
(function () {
  "use strict";
  document.querySelectorAll("[data-copiar]").forEach(function (b) {
    b.addEventListener("click", function () {
      var texto = b.getAttribute("data-copiar");
      function ok() { var t = b.textContent; b.textContent = "Link copiado!"; setTimeout(function () { b.textContent = t; }, 1800); }
      function antigo() {
        var a = document.createElement("textarea");
        a.value = texto; a.setAttribute("readonly", ""); a.style.position = "fixed"; a.style.opacity = "0";
        document.body.appendChild(a); a.select();
        try { document.execCommand("copy"); ok(); } catch (e) { window.prompt("Copie o link:", texto); }
        document.body.removeChild(a);
      }
      if (navigator.clipboard && navigator.clipboard.writeText) { navigator.clipboard.writeText(texto).then(ok, antigo); }
      else { antigo(); }
    });
  });
})();
