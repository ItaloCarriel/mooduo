// Presentation only. The server remains authoritative for consent, tenant, nonce
// and blocked sends. No attachment uploads, camera/microphone capture, or provider
// requests are performed here until an authorized media transport is integrated.
(function () {
  "use strict";
  const form = document.getElementById("evo-composer");
  if (!form) return;
  const field = document.getElementById("evo-corpo");
  const send = document.getElementById("evo-send");
  const mic = document.getElementById("evo-mic");
  const media = form.querySelector("[data-evo-media]");
  const dialog = document.getElementById("evo-consent-dialog");
  const confirm = document.getElementById("evo-consent-confirm");
  const approve = document.getElementById("evo-consent-submit");
  const consent = document.getElementById("evo-consent-value");
  if (!field || !send || !mic || !media || !dialog || !confirm || !approve || !consent) return;
  let blocked = form.dataset.evoBloqueado !== "0";
  let consented = form.dataset.evoConsentido === "1";
  let approved = false, submitting = false;
  const help = dialog.querySelector("[data-evo-consent-help]");

  function resetConsent() {
    approved = false;
    consent.value = "";
    confirm.checked = false;
    approve.disabled = true;
    if (help) help.setAttribute("aria-expanded", "false");
  }
  function textPresent() { return field.value.trim().length > 0; }
  function update() {
    const hasText = textPresent();
    field.disabled = blocked;
    send.hidden = !hasText && !blocked;
    send.disabled = blocked || submitting || !hasText;
    mic.hidden = blocked || hasText;
    media.hidden = blocked;
    if (mic.hidden) mic.open = false;
    if (media.hidden) media.open = false;
  }
  function closeDialog() {
    resetConsent();
    if (dialog.open) dialog.close();
    if (!field.disabled && !submitting) field.focus();
  }
  function openDialog() {
    resetConsent();
    media.open = mic.open = false;
    if (typeof dialog.showModal !== "function") return;
    dialog.showModal();
    confirm.focus();
  }
  // Capture before the native data-loading handler. No real send before the modal
  // receives an explicit checked confirmation. The checkbox has no form name.
  form.addEventListener("submit", event => {
    if (blocked || submitting || !textPresent()) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (!consented && (!approved || !confirm.checked || !dialog.open)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (!dialog.open) openDialog();
      return;
    }
    consent.value = !consented && approved ? "1" : "";
    approved = false;
    submitting = true;
    // Do not disable form fields here; that would remove them from the POST.
    // Existing server nonce prevents a replay; this also prevents double submits.
  }, true);
  field.addEventListener("input", update);
  confirm.addEventListener("change", () => { approve.disabled = !confirm.checked || blocked || submitting; });
  approve.addEventListener("click", () => {
    if (!dialog.open || !confirm.checked || blocked || submitting || !textPresent()) return;
    approved = true;
    try { form.requestSubmit(send); }
    finally {
      if (!submitting) resetConsent();
    }
  });
  for (const button of dialog.querySelectorAll("[data-evo-consent-close]")) {
    button.addEventListener("click", () => { if (!submitting) closeDialog(); });
  }
  dialog.addEventListener("cancel", event => {
    event.preventDefault();
    if (!submitting) closeDialog();
  });
  dialog.addEventListener("close", () => {
    if (!submitting) resetConsent();
    if (!field.disabled && !submitting) field.focus();
  });
  if (help) help.addEventListener("click", () => {
    help.setAttribute("aria-expanded", help.getAttribute("aria-expanded") === "true" ? "false" : "true");
  });
  // Poll carries the exact selected conversation's read-only ledger state.
  // A remotely granted consent never causes a send; a new click is required.
  document.addEventListener("mooduo:evo-composer", event => {
    if (submitting) return;
    const state = event.detail || {};
    blocked = state.bloqueado !== false;
    if (typeof state.consentido === "boolean") consented = state.consentido;
    if (dialog.open && (blocked || consented)) closeDialog();
    update();
  });
  // Prevent simultaneous overlays without interfering with native emoji handlers.
  for (const panel of [media, mic]) {
    panel.addEventListener("toggle", () => {
      if (!panel.open) return;
      for (const other of form.querySelectorAll("details")) if (other !== panel) other.open = false;
    });
  }
  document.addEventListener("click", event => {
    for (const panel of [media, mic]) if (!panel.contains(event.target)) panel.open = false;
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    for (const panel of [media, mic]) {
      if (panel.open) { panel.open = false; panel.querySelector("summary").focus(); }
    }
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) {
      submitting = false;
      closeDialog();
      // A cached page may hold a consumed nonce. Require current ledger/page.
      window.location.reload();
    }
  });
  resetConsent();
  update();
})();
