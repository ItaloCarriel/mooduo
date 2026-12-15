"use strict";
document.querySelectorAll("[data-loja-compartilhar]").forEach((btn) => {
  btn.hidden = false;
  btn.addEventListener("click", async () => {
    const url = location.origin + location.pathname;
    const live = btn.parentElement.querySelector("[data-loja-copia]");
    try {
      if (navigator.share) {
        await navigator.share({title: document.title, url});
      } else if (navigator.clipboard) {
        await navigator.clipboard.writeText(url);
        live.textContent = "Link copiado.";
      } else {
        live.textContent = url;
      }
    } catch (err) {
      if (err.name !== "AbortError") live.textContent = url;
    }
  });
});
