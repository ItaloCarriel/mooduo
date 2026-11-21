/* Mapa do salão: recarrega quando o servidor avisa que algo mudou (mesmo aviso da tela da cozinha). */
(function () {
  if (!document.getElementById("mapa-grade")) return;
  var tentativas = 0;
  function conectar() {
    var proto = location.protocol === "https:" ? "wss://" : "ws://";
    var ws = new WebSocket(proto + location.host + "/restaurante/kds/ws");
    ws.onopen = function () { tentativas = 0; };
    ws.onmessage = function (m) { if (m.data === "mudou") location.reload(); };
    ws.onclose = function () { tentativas += 1; setTimeout(conectar, Math.min(1000 * tentativas, 10000)); };
  }
  conectar();
})();
