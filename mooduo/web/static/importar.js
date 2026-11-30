/* Importar planilha: arrastar e soltar, nome do arquivo e botão só depois de escolher. */
(function () {
  "use strict";
  var zona = document.querySelector("[data-imp-zona]");
  if (!zona) return;
  var input = zona.querySelector("input[type=file]");
  var nome = zona.querySelector("[data-imp-nome]");
  var botao = document.querySelector("[data-imp-enviar]");
  function mostrar() {
    var f = input.files && input.files[0];
    nome.textContent = f ? f.name + " · " + Math.max(1, Math.round(f.size / 1024)) + " KB" : "";
    zona.classList.toggle("tem", !!f);
    if (botao) botao.disabled = !f;
  }
  input.addEventListener("change", mostrar);
  ["dragenter", "dragover"].forEach(function (ev) {
    zona.addEventListener(ev, function (e) { e.preventDefault(); zona.classList.add("sobre"); });
  });
  ["dragleave", "drop"].forEach(function (ev) {
    zona.addEventListener(ev, function (e) { e.preventDefault(); zona.classList.remove("sobre"); });
  });
  zona.addEventListener("drop", function (e) {
    if (e.dataTransfer && e.dataTransfer.files.length) { input.files = e.dataTransfer.files; mostrar(); }
  });
  mostrar();
})();
