(() => {
  const botao = document.querySelector("[data-inf-copy]");
  const campo = document.getElementById("inf-link");
  const feedback = document.querySelector("[data-inf-feedback]");
  if (!botao || !campo || !feedback) return;
  botao.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(campo.value);
      feedback.textContent = "Link copiado.";
    } catch {
      campo.focus();
      campo.select();
      feedback.textContent = "Selecione e copie o link manualmente.";
    }
  });
})();
