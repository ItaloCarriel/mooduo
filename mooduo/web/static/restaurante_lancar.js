/* Lançar itens: "/" busca o prato, Enter abre o primeiro e já cai na quantidade, Enter lança, Ctrl+Enter envia à cozinha,
   Esc volta à comanda. Os pratos são <details>, então Tab e Enter também funcionam sem este arquivo. */
(function () {
  var busca = document.getElementById("lc-busca");
  if (!busca || !window.RestAtalhos) return;
  var voltar = busca.dataset.voltar;

  function pratos() { return Array.prototype.slice.call(document.querySelectorAll(".rest-item")); }

  function filtrar() {
    var f = busca.value.trim().toLowerCase();
    pratos().forEach(function (d) {
      var nome = (d.querySelector("summary").textContent || "").toLowerCase();
      d.hidden = !!f && nome.indexOf(f) < 0;
    });
    document.querySelectorAll(".rest-cat").forEach(function (c) {
      c.hidden = !c.querySelector(".rest-item:not([hidden])");
    });
  }

  function abrir(d) {
    pratos().forEach(function (x) { if (x !== d) x.open = false; });
    d.open = true;
    var campo = d.querySelector('input[name="mod"], input[name="quantidade"]');
    (campo || d.querySelector("summary")).focus();
  }

  busca.addEventListener("input", filtrar);
  busca.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.ctrlKey) {
      e.preventDefault();
      var v = pratos().filter(function (d) { return !d.hidden; });
      if (v.length) abrir(v[0]);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      var s = document.querySelector(".rest-item:not([hidden]) summary");
      if (s) s.focus();
    }
  });
  document.addEventListener("keydown", function (e) {
    var s = e.target && e.target.tagName === "SUMMARY" ? e.target : null;
    if (!s || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
    e.preventDefault();
    var todos = Array.prototype.slice.call(document.querySelectorAll(".rest-item:not([hidden]) summary"));
    var i = todos.indexOf(s) + (e.key === "ArrowDown" ? 1 : -1);
    if (i < 0) busca.focus(); else if (todos[i]) todos[i].focus();
  });

  RestAtalhos.registrar([
    { tecla: "/", descricao: "Buscar prato", curto: "prato", dica: true, fn: function () { busca.focus(); busca.select(); } },
    { tecla: "Enter", descricao: "Abrir o prato / lançar com a quantidade escolhida", curto: "abrir", dica: true, fn: function () {
        var a = document.activeElement; if (a && a.tagName === "SUMMARY") a.click(); } },
    { tecla: "Enter", ctrl: true, descricao: "Enviar à cozinha", curto: "enviar", dica: true, digitando: true, fn: function () {
        var f = document.getElementById("lc-enviar"); if (f) f.submit(); } },
    { tecla: "i", descricao: "Imprimir a conferência para o cliente", curto: "imprimir", dica: true, fn: function () {
        var l = document.querySelector('a[href*="/conferencia"]'); if (l) window.open(l.href, "_blank", "noopener"); } },
    { tecla: "Escape", descricao: "Fechar o prato aberto ou voltar à comanda", curto: "voltar", dica: true, digitando: true, fn: function () {
        var aberto = document.querySelector(".rest-item[open]");
        if (busca.value) { busca.value = ""; filtrar(); return; }
        if (aberto) { aberto.open = false; var s = aberto.querySelector("summary"); if (s) s.focus(); return; }
        if (voltar) location.href = voltar; } },
  ]);
  busca.focus();
})();
