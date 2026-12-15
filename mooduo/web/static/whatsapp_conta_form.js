// Reveal the first invalid field even when its notebook page is hidden.
(() => {
  if (document.__waContaInvalid) return;
  document.__waContaInvalid = true;
  const pendentes = new WeakSet();
  document.addEventListener("invalid", (event) => {
    const campo = event.target;
    const form = campo.closest("#wa-edicao");
    if (!form || !form.querySelector("[data-wa-conta-abas]") || pendentes.has(form)) return;
    pendentes.add(form);
    const pagina = campo.closest("[data-tab-page]");
    if (pagina && pagina.hidden) {
      formularioAba(form, pagina.dataset.tabPage)?.click();
    }
    queueMicrotask(() => pendentes.delete(form));
  }, true);

  function formularioAba(form, nome) {
    return Array.from(form.querySelectorAll("[data-wa-conta-abas] [data-tab]"))
      .find((aba) => aba.dataset.tab === nome);
  }
})();
