/* Painel: uma letra abre cada tela (G garçom, M mapa, K cozinha, C caixa, D delivery, E gerente, Q QR, I cardápio). */
(function () {
  if (!window.RestAtalhos) return;
  var atalhos = [];
  document.querySelectorAll(".pn-tile[data-tecla]").forEach(function (a) {
    var nome = (a.querySelector("b") || {}).textContent || a.href;
    atalhos.push({ tecla: a.dataset.tecla, descricao: "Abrir " + nome, curto: nome.toLowerCase(), dica: true, fn: function () { location.href = a.href; } });
  });
  var tiles = Array.prototype.slice.call(document.querySelectorAll(".pn-tile"));
  function andar(p) {
    var i = tiles.indexOf(document.activeElement);
    var novo = tiles[Math.max(0, Math.min(tiles.length - 1, (i < 0 ? 0 : i + p)))];
    if (novo) novo.focus();
  }
  atalhos.push({ tecla: "ArrowRight", descricao: "Próxima tela", fn: function () { andar(1); } },
               { tecla: "ArrowLeft", descricao: "Tela anterior", fn: function () { andar(-1); } },
               { tecla: "ArrowDown", descricao: "Tela abaixo", fn: function () { andar(2); } },
               { tecla: "ArrowUp", descricao: "Tela acima", fn: function () { andar(-2); } });
  RestAtalhos.registrar(atalhos);
  if (tiles[0]) tiles[0].focus({ preventScroll: true });
  var tentativas = 0;
  (function conectar() {                                  // recarrega quando chega pedido, chamado ou muda a cozinha
    var proto = location.protocol === "https:" ? "wss://" : "ws://";
    var ws = new WebSocket(proto + location.host + "/restaurante/kds/ws");
    ws.onopen = function () { tentativas = 0; };
    ws.onmessage = function (m) { if (m.data === "mudou") location.reload(); };
    ws.onclose = function () { tentativas += 1; setTimeout(conectar, Math.min(1000 * tentativas, 10000)); };
  })();
})();
