/* Assinatura (rubrica) do usuário: desenha no canvas (dedo ou mouse) e manda o PNG
   transparente no envio do formulário. Importar arquivo dispensa o desenho. */
(function () {
  "use strict";
  document.querySelectorAll("[data-rubrica]").forEach(function (bloco) {
    var canvas = bloco.querySelector("canvas");
    if (!canvas) return;
    var campo = bloco.querySelector("input[name$=_desenho]");
    var arquivo = bloco.querySelector("[data-rubrica-arquivo]");
    var nomeArquivo = bloco.querySelector("[data-rubrica-nome-arquivo]");
    var ctx = canvas.getContext("2d"), desenhando = false, riscou = false;
    function ajustar() {
      var r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.lineWidth = 2.4; ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.strokeStyle = "#111";
      riscou = false; if (campo) campo.value = "";
    }
    function ponto(ev) { var r = canvas.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; }
    canvas.addEventListener("pointerdown", function (ev) {
      desenhando = true; canvas.setPointerCapture(ev.pointerId);
      var p = ponto(ev); ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(p.x + 0.1, p.y + 0.1); ctx.stroke();
      riscou = true; ev.preventDefault();
    });
    canvas.addEventListener("pointermove", function (ev) {
      if (!desenhando) return;
      var p = ponto(ev); ctx.lineTo(p.x, p.y); ctx.stroke(); riscou = true; ev.preventDefault();
    });
    ["pointerup", "pointercancel"].forEach(function (n) {
      canvas.addEventListener(n, function () { desenhando = false; });
    });
    var limpar = bloco.querySelector("[data-rubrica-limpar]");
    if (limpar) limpar.addEventListener("click", ajustar);
    if (arquivo) arquivo.addEventListener("change", function () {
      if (nomeArquivo) nomeArquivo.textContent = arquivo.files.length ? arquivo.files[0].name : "";
      if (arquivo.files.length) ajustar();   // arquivo escolhido: o desenho não vale mais
    });
    var form = bloco.closest("form");
    if (form) form.addEventListener("submit", function () {
      if (campo) campo.value = riscou ? canvas.toDataURL("image/png") : "";
    });
    ajustar();
  });
})();
