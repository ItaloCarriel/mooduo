// Native recipient chooser. Only the selected customer exposes its allowed phone fields.
(function () {
  "use strict";
  const dialog = document.getElementById("ch-nova-dialog");
  const trigger = document.querySelector("[data-ch-nova]");
  if (!dialog || !trigger || typeof dialog.showModal !== "function") return;
  const tabs = Array.from(dialog.querySelectorAll("[data-ch-nova-tab]"));
  const panels = Array.from(dialog.querySelectorAll("[data-ch-nova-panel]"));
  const form = dialog.querySelector("[data-ch-nova-cliente]");
  const search = document.getElementById("ch-nova-buscar");
  const results = document.getElementById("ch-nova-resultados");
  const select = document.getElementById("ch-nova-telefone");
  const internal = dialog.querySelector("[data-ch-nova-interna]");
  let timer = null, pending = null, generation = 0;

  function showPanel(name, focus = true) {
    panels.forEach((panel) => { panel.hidden = panel.dataset.chNovaPanel !== name; });
    tabs.forEach((tab, i) => {
      const active = tab.dataset.chNovaTab === name;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active || (name === "interno" && i === 0) ? 0 : -1;
    });
    if (focus) {
      const panel = panels.find((p) => p.dataset.chNovaPanel === name);
      const field = panel && panel.querySelector("input:not([type=hidden]),select");
      if (field) field.focus();
    }
  }
  trigger.addEventListener("click", () => {
    if (!dialog.open) {
      showPanel(tabs.length ? "cliente" : "interno", false);
      dialog.showModal();
      showPanel(tabs.length ? "cliente" : "interno");
    }
  });
  dialog.querySelectorAll("[data-ch-nova-fechar]").forEach((b) => {
    b.addEventListener("click", () => dialog.close());
  });
  dialog.addEventListener("close", () => {
    cancel();
    if (search) { search.value = ""; results.replaceChildren(); resetSelection(); status(""); }
    trigger.focus();
  });
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => showPanel(tab.dataset.chNovaTab));
    tab.addEventListener("keydown", (event) => {
      const delta = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : null;
      if (delta === null && event.key !== "Home" && event.key !== "End") return;
      event.preventDefault();
      const target = tabs[event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 :
        (i + delta + tabs.length) % tabs.length];
      showPanel(target.dataset.chNovaTab, false);
      target.focus();
    });
  });
  if (internal) internal.addEventListener("click", () => showPanel("interno"));
  dialog.querySelectorAll("[data-ch-nova-ajuda]").forEach((button) => {
    button.addEventListener("click", () => button.setAttribute("aria-expanded", String(button.getAttribute("aria-expanded") !== "true")));
    button.addEventListener("blur", () => button.setAttribute("aria-expanded", "false"));
  });

  function cancel() {
    generation++;
    clearTimeout(timer);
    if (pending) pending.abort();
    pending = null;
  }
  function status(message, error = false) {
    if (!form) return;
    const box = form.querySelector("[data-ch-nova-erro]");
    box.textContent = message;
    box.hidden = !message;
    box.dataset.error = String(error);
  }
  function option(value, label) {
    const node = document.createElement("option");
    node.value = value;
    node.textContent = label;
    return node;
  }
  function resetSelection() {
    form.elements.parceiro.value = "";
    select.replaceChildren(option("", "Escolha o cliente"));
    select.disabled = true;
    form.querySelector("[type=submit]").disabled = true;
  }
  async function request(path, valid) {
    const controller = new AbortController();
    pending = controller;
    const deadline = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(path, {credentials: "same-origin", cache: "no-store",
        redirect: "error", signal: controller.signal});
      if (!response.ok) throw new Error("indisponível");
      const payload = await response.json();
      return valid() ? payload : null;
    } catch (err) {
      if (valid()) status("Não foi possível concluir a consulta. Tente novamente.", true);
      return null;
    } finally {
      clearTimeout(deadline);
      if (pending === controller) pending = null;
    }
  }
  async function choose(row, button) {
    cancel();
    resetSelection();
    status("");
    results.querySelectorAll("button").forEach((item) => item.setAttribute("aria-pressed", String(item === button)));
    const id = row.id, current = generation;
    const response = await request("/chat/evolution/clientes/" + encodeURIComponent(id),
      () => generation === current && dialog.open);
    if (!response) return;
    const phones = Array.isArray(response.telefones) ? response.telefones.filter((item) =>
      ["telefone", "telefone_2"].includes(item.campo) && /^\+[1-9][0-9]{6,14}$/.test(item.numero)) : [];
    if (!phones.length) { status("O cliente não possui telefone válido.", true); return; }
    form.elements.parceiro.value = id;
    select.replaceChildren(option("", "Escolha o telefone"));
    for (const item of phones) select.append(option(item.campo, item.numero + " · " + item.rotulo));
    select.disabled = false;
    if (phones.length === 1) select.value = phones[0].campo;
    form.querySelector("[type=submit]").disabled = !select.value;
    select.focus();
  }
  async function lookup(q, current) {
    const response = await request("/chat/evolution/clientes?q=" + encodeURIComponent(q),
      () => generation === current && dialog.open && search.value.trim() === q);
    if (!response) return;
    const list = document.createDocumentFragment();
    for (const row of Array.isArray(response.clientes) ? response.clientes : []) {
      if (!/^[0-9a-f-]{36}$/.test(row.id) || typeof row.nome !== "string") continue;
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = row.nome;
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", () => choose(row, button));
      list.append(button);
    }
    if (!list.children.length) status("Nenhum cliente com telefone válido encontrado.");
    results.replaceChildren(list);
  }
  if (form) {
    search.addEventListener("input", () => {
      cancel(); resetSelection(); results.replaceChildren(); status("");
      const q = search.value.trim(), current = generation;
      if (q.length >= 2) timer = setTimeout(() => lookup(q, current), 300);
    });
    select.addEventListener("change", () => {
      form.querySelector("[type=submit]").disabled = !form.elements.parceiro.value || !select.value;
    });
    form.addEventListener("submit", (event) => {
      if (!form.elements.parceiro.value || !select.value) {
        event.preventDefault();
        status("Escolha o cliente e o telefone.", true);
      }
    });
  }
})();
