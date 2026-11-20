/* Assinatura do cliente: desenha no canvas (dedo ou mouse) e manda a imagem PNG no envio do formulário. */
(function () {
  "use strict";
  document.querySelectorAll("form[data-assinatura]").forEach(function (form) {
    var canvas = form.querySelector("canvas"), campo = form.querySelector("input[name=imagem]");
    if (!canvas || !campo) return;
    var ctx = canvas.getContext("2d"), desenhando = false, riscou = false;
    function ajustar() {
      var r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr);
      ctx.scale(dpr, dpr); ctx.lineWidth = 2.2; ctx.lineCap = "round"; ctx.lineJoin = "round";
      ctx.strokeStyle = "#111"; riscou = false;
    }
    function ponto(ev) { var r = canvas.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; }
    canvas.addEventListener("pointerdown", function (ev) {
      desenhando = true; canvas.setPointerCapture(ev.pointerId);
      var p = ponto(ev); ctx.beginPath(); ctx.moveTo(p.x, p.y); ev.preventDefault();
    });
    canvas.addEventListener("pointermove", function (ev) {
      if (!desenhando) return;
      var p = ponto(ev); ctx.lineTo(p.x, p.y); ctx.stroke(); riscou = true; ev.preventDefault();
    });
    ["pointerup", "pointercancel"].forEach(function (n) { canvas.addEventListener(n, function () { desenhando = false; }); });
    form.querySelector("[data-limpar]").addEventListener("click", function () {
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, canvas.width, canvas.height); ajustar();
    });
    form.addEventListener("submit", function (ev) {
      if (!riscou) { ev.preventDefault(); alert("Peça ao cliente para assinar no quadro."); return; }
      var fundo = document.createElement("canvas"); fundo.width = canvas.width; fundo.height = canvas.height;
      var c2 = fundo.getContext("2d"); c2.fillStyle = "#fff"; c2.fillRect(0, 0, fundo.width, fundo.height);
      c2.drawImage(canvas, 0, 0);                              // fundo branco: a assinatura aparece em qualquer tema
      campo.value = fundo.toDataURL("image/png");
    });
    ajustar();
  });
})();
