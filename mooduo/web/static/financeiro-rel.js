/* Relatórios contábeis: atalho de período, filtros que aplicam sozinhos e linhas da DRE que abrem e fecham. */
(function () {
  "use strict";
  var form = document.querySelector("[data-fin-filtros]");
  if (form) {
    var periodo = form.querySelector("[data-fin-periodo]");
    if (periodo) {
      periodo.addEventListener("change", function () {
        if (periodo.value !== "personalizado") { (form.requestSubmit ? form.requestSubmit() : form.submit()); return; }
        var de = form.querySelector("[name=de]"); if (de) de.focus();
      });
      Array.prototype.forEach.call(form.querySelectorAll("[data-fin-data]"), function (i) {
        i.addEventListener("input", function () { periodo.value = "personalizado"; });
      });
    }
    form.addEventListener("change", function (ev) {
      if (periodo && ev.target === periodo && periodo.value === "personalizado") return;   // espera as datas
      if (ev.target.closest("[data-fin-sem-auto]")) return;                                 // a conta do razão usa o botão
      (form.requestSubmit ? form.requestSubmit() : form.submit());
    });
  }

  var tabela = document.querySelector("[data-fin-dre]");
  if (!tabela) return;
  var linhas = Array.prototype.slice.call(tabela.querySelectorAll("tbody tr"));
  function filhos(id) { return linhas.filter(function (r) { return r.dataset.pai === id; }); }
  function fechar(tr) {
    delete tr.dataset.aberto;
    filhos(tr.dataset.id).forEach(function (f) { f.hidden = true; fechar(f); });
  }
  function abrir(tr) {
    tr.dataset.aberto = "1";
    filhos(tr.dataset.id).forEach(function (f) { f.hidden = false; });
  }
  linhas.forEach(function (tr) {
    if (!tr.hasAttribute("data-abre")) return;
    var fs = filhos(tr.dataset.id);
    if (fs.length && !fs[0].hidden) tr.dataset.aberto = "1";
    tr.addEventListener("click", function (ev) {
      if (ev.target.closest("a")) return;
      if (tr.dataset.aberto) fechar(tr); else abrir(tr);
    });
  });
  var expandir = document.querySelector("[data-fin-expandir]"), recolher = document.querySelector("[data-fin-recolher]");
  if (expandir) expandir.addEventListener("click", function () {
    linhas.forEach(function (r) { r.hidden = false; if (r.hasAttribute("data-abre")) r.dataset.aberto = "1"; });
  });
  if (recolher) recolher.addEventListener("click", function () {
    linhas.forEach(function (r) { if (r.dataset.pai) r.hidden = true; delete r.dataset.aberto; });
  });
})();
