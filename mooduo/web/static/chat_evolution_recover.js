// Selected item only; the native session/CSRF and durable server nonce are authoritative.
// A POST only records the request. State comes from the existing authorized poll.
(function () {
  "use strict";
  const list = document.querySelector("[data-evo-poll]");
  const messages = document.getElementById("evo-mensagens");
  const dialog = document.getElementById("evo-recover-dialog");
  const confirm = document.getElementById("evo-recover-submit");
  const error = document.getElementById("evo-recover-error");
  if (!list || !messages || !dialog || !confirm || !error) return;
  const cid = list.dataset.evoId || "", uuid = /^[0-9a-f-]{36}$/;
  let chosen = null, busy = false;
  function current() {
    if (!chosen || !uuid.test(cid) || location.pathname !== "/chat/evolution/" + cid) return null;
    const button = messages.querySelector('[data-evo-recover="' + chosen.id + '"]');
    return button && !button.disabled && button.dataset.evoNonce === chosen.nonce ? button : null;
  }
  function close() {
    if (busy) return;
    const target = current();
    chosen = null; confirm.disabled = true; error.hidden = true;
    if (dialog.open) dialog.close();
    if (target) target.focus();
  }
  messages.addEventListener("click", event => {
    const help = event.target.closest("[data-evo-recover-help]");
    if (help && messages.contains(help)) {
      help.setAttribute("aria-expanded", help.getAttribute("aria-expanded") === "true" ? "false" : "true");
      return;
    }
    const button = event.target.closest("[data-evo-recover]");
    if (!button || !messages.contains(button) || button.disabled || busy || dialog.open) return;
    const id = button.dataset.evoRecover, nonce = button.dataset.evoNonce, tipo = button.dataset.evoRecoverTipo;
    if (!uuid.test(id) || !uuid.test(nonce) || !uuid.test(cid) || !["imagem", "audio"].includes(tipo)) return;
    chosen = {id, nonce};
    if (!current()) {chosen = null; return;}
    const stamp = new Date(button.dataset.evoQuando), name = document.querySelector("#evo-perfil h1");
    document.getElementById("evo-recover-item").textContent = (tipo === "imagem" ? "Imagem" : "Áudio") +
      (name ? " · " + name.textContent : "");
    document.getElementById("evo-recover-date").textContent = Number.isNaN(stamp.getTime()) ? "" :
      stamp.toLocaleString("pt-BR", {timeZone: list.dataset.evoFuso || "America/Manaus"});
    error.hidden = true; confirm.disabled = false;
    dialog.showModal(); dialog.querySelector("[data-evo-recover-close]").focus();
  });
  confirm.addEventListener("click", async () => {
    if (!dialog.open || busy || confirm.disabled || !current()) return;
    const csrf = typeof window.mooduoCsrfToken === "function" && window.mooduoCsrfToken();
    if (!csrf) { error.textContent = "Sessão inválida. Atualize a conversa."; error.hidden = false; confirm.disabled = true; return; }
    busy = true; confirm.disabled = true; dialog.setAttribute("aria-busy", "true");
    const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch("/chat/evolution/" + cid + "/midia/" + chosen.id + "/recuperar", {
        method: "POST", credentials: "same-origin", redirect: "error", cache: "no-store",
        headers: {"Content-Type": "application/json", "Accept": "application/json", "X-CSRF-Token": csrf},
        body: JSON.stringify({nonce: chosen.nonce, confirmar: true}), signal: controller.signal
      });
      const result = response.status === 202 && await response.json();
      if (!result || result.estado !== "pendente") throw new Error("não registrado");
      busy = false; close();
    } catch (_) {
      // Unknown result is not a failure proof or permission to retry.
      error.textContent = "Não foi possível confirmar a solicitação. Atualize a conversa antes de tentar novamente.";
      error.hidden = false;
    } finally {
      clearTimeout(timeout); busy = false; dialog.removeAttribute("aria-busy");
    }
  });
  for (const button of dialog.querySelectorAll("[data-evo-recover-close]")) button.addEventListener("click", close);
  dialog.addEventListener("cancel", event => {event.preventDefault(); close();});
  dialog.addEventListener("close", () => { if (!busy) {chosen = null; confirm.disabled = true;} });
  // Poll may redraw the chosen item, revoke eligibility, or remove it.
  if (typeof MutationObserver === "function") {
    new MutationObserver(() => { if (dialog.open && !busy && !current()) close(); })
      .observe(messages, {childList: true, subtree: true});
  }
})();
