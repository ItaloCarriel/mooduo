/* Cardápio do cliente: busca, filtros de dieta e de alérgenos, detalhe do prato em janela e galeria de fotos. Sem login. */
(function () {
  var raiz = document.getElementById("cl-raiz");
  if (!raiz) return;
  var busca = document.getElementById("cl-busca");
  var vazio = document.getElementById("cl-vazio");
  var dietas = {}, evitar = {};

  function partes(v) { return v ? v.split("|") : []; }

  function filtrar() {
    var f = (busca.value || "").trim().toLowerCase(), visiveis = 0;
    raiz.querySelectorAll(".cl-item").forEach(function (it) {
      var ds = partes(it.dataset.dieta), cs = partes(it.dataset.contem);
      var ok = (!f || it.dataset.busca.indexOf(f) >= 0)
        && Object.keys(dietas).every(function (d) { return ds.indexOf(d) >= 0 || (d === "Vegetariano" && ds.indexOf("Vegano") >= 0); })
        && Object.keys(evitar).every(function (a) { return cs.indexOf(a) < 0; });
      it.hidden = !ok;
      if (ok) visiveis += 1;
    });
    raiz.querySelectorAll(".cl-cat").forEach(function (c) { c.hidden = !c.querySelector(".cl-item:not([hidden])"); });
    document.querySelectorAll(".cl-categorias a").forEach(function (a) {
      var s = document.querySelector(a.getAttribute("href")); a.hidden = !!s && s.hidden;
    });
    vazio.hidden = visiveis > 0 || !raiz.querySelector(".cl-item");
  }

  busca.addEventListener("input", filtrar);
  document.querySelectorAll(".cl-chip").forEach(function (b) {
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", function () {
      var alvo = b.dataset.nao ? evitar : dietas, chave = b.dataset.nao || b.dataset.dieta;
      if (alvo[chave]) { delete alvo[chave]; b.classList.remove("cl-ativo"); b.setAttribute("aria-pressed", "false"); }
      else { alvo[chave] = true; b.classList.add("cl-ativo"); b.setAttribute("aria-pressed", "true"); }
      filtrar();
    });
  });

  raiz.addEventListener("click", function (e) {
    var abrir = e.target.closest("[data-abrir]");
    if (abrir) { var d = document.getElementById(abrir.dataset.abrir); if (d && d.showModal) d.showModal(); return; }
    var fechar = e.target.closest("[data-fechar]");
    if (fechar) { fechar.closest("dialog").close(); return; }
    var mini = e.target.closest(".cl-mini");
    if (mini) {
      var dlg = mini.closest("dialog"), img = dlg.querySelector(".cl-grande");
      var src = img.getAttribute("src").replace(/\/foto\/([0-9a-f-]+)\/[a-z0-9]+/, "/foto/$1/" + mini.dataset.slot);
      img.setAttribute("src", src);
    }
  });
  document.addEventListener("click", function (e) {          // toque fora da janela fecha
    if (e.target.tagName === "DIALOG" && e.target.classList.contains("cl-detalhe")) e.target.close();
  });
})();
