(() => {
  "use strict";
  const campo = document.querySelector("[data-portal-token]");
  if (!campo) return;
  const codigo = window.location.hash.slice(1);
  if (/^[a-f0-9]{64}$/.test(codigo)) {
    campo.value = codigo;
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }
})();
