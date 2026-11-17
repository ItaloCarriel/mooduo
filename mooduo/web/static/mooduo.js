// Mooduo — comportamentos mínimos da interface (sem framework)
(function () {
  // Toasts: sucesso some sozinho; erro fica até a pessoa fechar.
  document.querySelectorAll(".toast").forEach(function (t) {
    var close = function () { t.classList.add("hide"); setTimeout(function () { t.remove(); }, 220); };
    t.querySelector(".toast-close").addEventListener("click", close);
    if (!t.classList.contains("toast-error")) setTimeout(close, 4000);
  });

  // Estado de carregamento nos botões de envio.
  document.querySelectorAll("form[data-loading]").forEach(function (f) {
    f.addEventListener("submit", function () {
      var b = f.querySelector("button[type=submit]");
      if (!b || b.disabled) return;
      b.disabled = true; b.classList.add("is-loading");
      b.innerHTML = '<span class="spinner" aria-hidden="true"></span>' + (b.dataset.loadingText || "Aguarde…");
    });
  });

  // Troca de empresa: envia ao mudar o seletor.
  document.querySelectorAll("form[data-autosubmit]").forEach(function (f) {
    f.querySelectorAll("select, input[type=checkbox]").forEach(function (el) {
      el.addEventListener("change", function () { f.submit(); });
    });
  });

  // Confirmação apenas para ações destrutivas (form[data-confirm]).
  var dlg = document.getElementById("confirm-dialog");
  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (ev) {
      if (f.dataset.confirmed === "1" || !dlg || !dlg.showModal) return;
      ev.preventDefault();
      document.getElementById("confirm-title").textContent = f.dataset.confirmTitle || "Tem certeza?";
      document.getElementById("confirm-text").textContent = f.dataset.confirm;
      document.getElementById("confirm-ok").textContent = f.dataset.confirmOk || "Confirmar";
      dlg.returnValue = "";
      dlg.showModal();
      dlg.addEventListener("close", function onClose() {
        dlg.removeEventListener("close", onClose);
        if (dlg.returnValue === "ok") { f.dataset.confirmed = "1"; f.requestSubmit ? f.requestSubmit() : f.submit(); }
      });
    });
  });

  // Indicador de sincronização: atualiza a cada 10 s, sem recarregar a página.
  var pill = document.getElementById("sync-pill");
  if (pill) {
    setInterval(function () {
      fetch("/api/sync-status", { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; })
        .then(function (s) {
          if (!s) return;
          pill.className = "sync-pill sync-" + s.kind;
          pill.title = s.detail;
          pill.querySelector(".sync-text").textContent = s.title;
        }).catch(function () {});
    }, 10000);
  }
})();
