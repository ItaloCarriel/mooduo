/* Mapa do salão: recarrega quando o servidor avisa que algo mudou (mesmo aviso da tela da cozinha).
   Teclado: setas passam de mesa em mesa, Enter abre a comanda da mesa, Esc volta às comandas. */
(function () {
  var grade = document.getElementById("mapa-grade");
  if (!grade) return;
  var tentativas = 0;

  function botoes() { return Array.prototype.slice.call(grade.querySelectorAll("button")); }

  function colunas() {
    var bs = botoes();
    if (bs.length < 2) return 1;
    var topo = bs[0].getBoundingClientRect().top, n = 0;
    bs.forEach(function (b) { if (Math.abs(b.getBoundingClientRect().top - topo) < 4) n += 1; });
    return Math.max(1, n);
  }

  function andar(passo) {
    var bs = botoes();
    if (!bs.length) return;
    var i = bs.indexOf(document.activeElement);
    bs[Math.max(0, Math.min(bs.length - 1, (i < 0 ? 0 : i + passo)))].focus();
  }

  if (window.RestAtalhos) {
    RestAtalhos.registrar([
      { tecla: "ArrowRight", descricao: "Próxima mesa", curto: "mesas", dica: true, fn: function () { andar(1); } },
      { tecla: "ArrowLeft", descricao: "Mesa anterior", fn: function () { andar(-1); } },
      { tecla: "ArrowDown", descricao: "Mesa abaixo", fn: function () { andar(colunas()); } },
      { tecla: "ArrowUp", descricao: "Mesa acima", fn: function () { andar(-colunas()); } },
      { tecla: "Enter", descricao: "Abrir a comanda da mesa", curto: "abrir", dica: true, fn: function () {
          var a = document.activeElement; if (a && a.tagName === "BUTTON" && grade.contains(a)) a.click(); } },
      { tecla: "t", descricao: "Ir para a tela da cozinha", fn: function () { location.href = "/restaurante/kds"; } },
      { tecla: "Escape", descricao: "Voltar às comandas", curto: "voltar", dica: true, fn: function () { location.href = "/restaurante"; } },
    ]);
  }
  var primeiro = botoes()[0];
  if (primeiro) primeiro.focus();

  function conectar() {
    var proto = location.protocol === "https:" ? "wss://" : "ws://";
    var ws = new WebSocket(proto + location.host + "/restaurante/kds/ws");
    ws.onopen = function () { tentativas = 0; };
    ws.onmessage = function (m) { if (m.data === "mudou") location.reload(); };
    ws.onclose = function () { tentativas += 1; setTimeout(conectar, Math.min(1000 * tentativas, 10000)); };
  }
  conectar();
})();
