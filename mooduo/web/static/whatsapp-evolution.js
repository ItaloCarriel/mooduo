// Consulta de pareamento apenas na tela/sessão original. Nenhum envio nem alteração de configuração.
(function () {
  "use strict";
  var panel = document.querySelector("[data-evolution-pairing]");
  if (!panel) return;
  var state = panel.querySelector("[data-evolution-state]");
  var instruction = panel.querySelector("[data-evolution-instruction]");
  var params = new URLSearchParams({empresa: panel.dataset.company, instancia: panel.dataset.instance});
  var end = Date.now() + 120000, busy = false, stopped = false, timer;
  function stop() { stopped = true; clearInterval(timer); }
  function show(message) { if (panel.isConnected) state.textContent = message; }
  async function check() {
    if (stopped || busy) return;
    if (!panel.isConnected) { stop(); return; }
    if (Date.now() >= end) { stop(); show("Não foi possível confirmar. Atualize o status ou gere outro QR Code."); return; }
    if (document.hidden) return;
    busy = true;
    var controller = new AbortController();
    var timeout = setTimeout(function () { controller.abort(); }, 12000);
    try {
      var response = await fetch("/whatsapp/evolution/status?" + params.toString(), {
        credentials: "same-origin", cache: "no-store", signal: controller.signal, mooduoBackground: true
      });
      if (!panel.isConnected || stopped) return;
      if (response.status === 401 || response.status === 403 || response.status === 409 || response.redirected) {
        stop(); show("Sessão ou empresa alterada. Abra a Evolution novamente."); return;
      }
      if (!response.ok) return;
      var data = await response.json();
      if (!panel.isConnected || stopped || data.estado !== "open") return;
      stop();
      panel.querySelectorAll(".o-evolution-qr, .o-evolution-code").forEach(function (el) { el.remove(); });
      state.classList.add("is-open");
      show("WhatsApp conectado");
      if (instruction) instruction.textContent = data.chat === true ? "Abrindo o Chat…" : "Atualizando a conexão…";
      // GET explícito: nunca repete o POST de pareamento nem retorna para um QR antigo na navegação.
      window.location.replace(data.chat === true ? "/chat" : "/whatsapp/evolution");
    } catch (_) {
      // Falhas transitórias não viram "conectado". Próxima consulta dentro do prazo.
    } finally { clearTimeout(timeout); busy = false; }
  }
  timer = setInterval(check, 3000);
  check();
})();
