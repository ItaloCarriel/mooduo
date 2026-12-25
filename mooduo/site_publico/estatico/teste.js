"use strict";
(() => {
  const form = document.querySelector("#trial-form");
  if (!form) return;
  const fields = Array.from(form.querySelectorAll("[data-step]"));
  const progress = Array.from(document.querySelectorAll(".trial-steps li"));
  const next = document.querySelector("#trial-next");
  const back = document.querySelector("#trial-back");
  const submit = document.querySelector("#trial-submit");
  const error = document.querySelector("#trial-error");
  const modules = Array.from(form.querySelectorAll("[name=modules]"));
  const count = document.querySelector("#app-count");
  const updateCount = () => {
    const total = modules.filter(el => el.checked).length;
    count.textContent = total ? `${total} app(s) ligado(s)` : "Selecione ao menos um app.";
  };
  modules.forEach(el => el.addEventListener("change", updateCount));
  let step = 0;
  const show = (index) => {
    step = index;
    fields.forEach((f, i) => {
      f.hidden = i !== index;
      if (i === index) progress[i].setAttribute("aria-current", "step");
      else progress[i].removeAttribute("aria-current");
    });
    back.hidden = index === 0;
    next.hidden = index === fields.length - 1;
    submit.hidden = !next.hidden;
    error.textContent = "";
    updateCount();
  };
  const valid = () => {
    for (const el of fields[step].querySelectorAll("input,select")) {
      if (!el.reportValidity()) return false;
    }
    if (step === 1 && !modules.some(el => el.checked)) {
      error.textContent = "Selecione ao menos um app.";
      return false;
    }
    return true;
  };
  next.addEventListener("click", () => { if (valid()) show(step + 1); });
  back.addEventListener("click", () => show(step - 1));
  form.addEventListener("submit", ev => {
    if (step !== fields.length - 1 || !valid()) ev.preventDefault();
  });
  form.addEventListener("invalid", ev => {
    const index = fields.findIndex(f => f.contains(ev.target));
    if (index >= 0 && index !== step) show(index);
  }, true);
  const btn = document.querySelector("#consultar");
  const status = document.querySelector("#consulta-status");
  btn.addEventListener("click", async () => {
    const cnpj = form.elements.cnpj.value;
    if (!form.elements.cnpj.reportValidity()) return;
    btn.disabled = true;
    status.textContent = "Consultando CNPJ…";
    try {
      const body = new URLSearchParams({cnpj, csrf: form.elements.csrf.value});
      const resp = await fetch("/teste/cnpj", {method: "POST", body, credentials: "same-origin"});
      const dados = await resp.json();
      if (!resp.ok) {
        status.textContent = dados.erro || "Consulta indisponível. Preencha manualmente.";
        return;
      }
      if (form.elements.cnpj.value !== cnpj) {
        status.textContent = "O CNPJ mudou durante a consulta. Consulte novamente.";
        return;
      }
      for (const key of ["razao_social", "nome_fantasia", "municipio", "uf"]) {
        if (typeof dados[key] === "string" && dados[key]) form.elements[key].value = dados[key];
      }
      status.textContent = "Confira e, se necessário, corrija os dados preenchidos.";
    } catch {
      status.textContent = "Consulta indisponível. Preencha os dados manualmente.";
    } finally {
      btn.disabled = false;
    }
  });
  show(0);
})();
