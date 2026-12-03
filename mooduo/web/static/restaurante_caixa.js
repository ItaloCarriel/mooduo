/* Caixa: "/" busca a mesa; setas escolhem a comanda; Enter abre o fechamento da conta no salão; I imprime a conferência; F fecha a que está quitada. */
(function () {
  var lista = document.getElementById("cx-lista");
  var busca = document.getElementById("cx-busca");
  if (!lista || !busca || !window.RestAtalhos) return;

  function cards() { return Array.prototype.slice.call(lista.querySelectorAll(".cx-card:not([hidden])")); }
  function atual() { var a = document.activeElement; return a && a.classList && a.classList.contains("cx-card") ? a : null; }
  function andar(p) {
    var cs = cards();
    if (!cs.length) return;
    var i = cs.indexOf(atual());
    cs[Math.max(0, Math.min(cs.length - 1, i < 0 ? (p > 0 ? 0 : cs.length - 1) : i + p))].focus();
  }
  function filtrar() {
    var f = busca.value.trim().toLowerCase();
    lista.querySelectorAll(".cx-card").forEach(function (c) { c.hidden = !!f && c.dataset.busca.indexOf(f) < 0; });
  }
  busca.addEventListener("input", filtrar);
  busca.addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); var c = cards()[0]; if (c) location.href = c.dataset.receber || c.dataset.conta; }
    else if (e.key === "ArrowDown") { e.preventDefault(); andar(1); }
  });
  lista.addEventListener("click", function (e) {
    var c = e.target.closest(".cx-card");
    if (c && !e.target.closest("a, button, form")) location.href = c.dataset.receber || c.dataset.conta;
  });
  RestAtalhos.registrar([
    { tecla: "/", descricao: "Buscar mesa ou comanda", curto: "buscar", dica: true, fn: function () { busca.focus(); busca.select(); } },
    { tecla: "ArrowDown", descricao: "Próxima comanda", curto: "escolher", dica: true, fn: function () { andar(1); } },
    { tecla: "ArrowUp", descricao: "Comanda anterior", fn: function () { andar(-1); } },
    { tecla: "Enter", descricao: "Abrir a conta da comanda escolhida", curto: "receber", dica: true, fn: function () { var c = atual(); if (c) location.href = c.dataset.receber || c.dataset.conta; } },
    { tecla: "i", descricao: "Imprimir a conferência da comanda escolhida", curto: "conferência", dica: true, fn: function () {
        var c = atual(); if (c) window.open(c.dataset.conta.replace("/conta", "/conferencia?auto=1"), "_blank", "noopener"); } },
    { tecla: "f", descricao: "Fechar a comanda escolhida (se estiver quitada)", curto: "fechar", dica: true, fn: function () {
        var c = atual(), f = c && c.querySelector("form button"); if (f) f.click(); else if (c) window.alert("Esta comanda ainda não pode fechar: confira itens entregues e a conta."); } },
    { tecla: "Escape", descricao: "Limpar a busca ou voltar ao painel", curto: "voltar", dica: true, digitando: true, fn: function () {
        if (busca.value) { busca.value = ""; filtrar(); } else if (RestAtalhos.digitando({ target: document.activeElement })) { document.activeElement.blur(); } else { location.href = "/restaurante/painel"; } } },
  ]);
  var tentativas = 0;
  (function conectar() {
    var proto = location.protocol === "https:" ? "wss://" : "ws://";
    var ws = new WebSocket(proto + location.host + "/restaurante/kds/ws");
    ws.onopen = function () { tentativas = 0; };
    ws.onmessage = function (m) { if (m.data === "mudou" && !busca.value) location.reload(); };
    ws.onclose = function () { tentativas += 1; setTimeout(conectar, Math.min(1000 * tentativas, 10000)); };
  })();
})();
