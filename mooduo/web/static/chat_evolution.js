// Bounded, read-only refresh from the authorized company/account ledger. Never fetch Evolution directly.
(function () {
  "use strict";
  const list = document.querySelector("[data-evo-poll]");
  if (!list) return;
  const selected = list.dataset.evoId || "";
  const messages = document.getElementById("evo-mensagens");
  const composer = document.getElementById("evo-composer");
  const block = document.getElementById("evo-block");
  const status = document.getElementById("evo-sync");
  const search = document.querySelector("[data-ch-lista-busca]");
  let busy = false, stopped = false, listKey = "", messageKey = "";

  function elem(tag, cls, value) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (value !== undefined) node.textContent = value;
    return node;
  }
  function redrawList(rows) {
    const snapshot = JSON.stringify(rows);
    if (snapshot === listKey) return;
    listKey = snapshot;
    const fragment = document.createDocumentFragment();
    for (const row of rows) {
      if (!/^[0-9a-f-]{36}$/.test(row.id)) continue;
      const li = elem("li"), a = elem("a", "ch-conversa");
      a.href = "/chat/evolution/" + row.id;
      if (row.id === selected) a.setAttribute("aria-current", "page");
      const avatar = elem("span", "ch-avatar-wrap"), w = elem("span", "ch-avatar", "W");
      w.setAttribute("aria-hidden", "true");
      avatar.append(w);
      const body = elem("span", "ch-conversa-corpo");
      const top = elem("span", "ch-conversa-topo");
      top.append(elem("span", "ch-nome", row.nome || row.numero));
      const below = elem("span", "ch-conversa-baixo");
      below.append(elem("span", "ch-previa", row.previa || "Sem mensagens"));
      body.append(top, below); a.append(avatar, body); li.append(a); fragment.append(li);
    }
    if (!fragment.children.length) fragment.append(elem("li", "ch-vazio", "Nenhuma conversa no WhatsApp."));
    list.replaceChildren(fragment);
    if (search) search.dispatchEvent(new Event("input"));
  }
  function setBlocked(value) {
    if (composer) for (const ctrl of composer.querySelectorAll("textarea,button[type=submit]")) ctrl.disabled = value;
    if (block) block.hidden = !value;
  }
  function redrawMessages(info) {
    if (!messages || !info || info.id !== selected) return;
    const snapshot = JSON.stringify(info.mensagens);
    if (snapshot !== messageKey) {
      messageKey = snapshot;
      const scroll = messages.parentElement;
      const bottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 80;
      const fragment = document.createDocumentFragment();
      for (const row of info.mensagens) {
        const li = elem("li", "ch-msg " + (row.direcao === "saida" ? "ch-meu" : "ch-outro"));
        const col = elem("div", "ch-balao-col"), bubble = elem("div", "ch-balao");
        const body = elem("div", "cv-corpo", row.corpo), meta = elem("div", "ch-meta");
        const clock = new Date(row.quando);
        const time = elem("time", "", Number.isNaN(clock.getTime()) ? "" :
          clock.toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit"}));
        time.dateTime = row.quando;
        meta.append(time);
        if (row.estado) meta.append(elem("span", "", row.estado === "aceito" ? "Aceita" :
          row.estado === "incerto" ? "Sem confirmação" : "Não enviada"));
        bubble.append(body, meta); col.append(bubble); li.append(col); fragment.append(li);
      }
      messages.replaceChildren(fragment);
      if (bottom) scroll.scrollTop = scroll.scrollHeight;
    }
    setBlocked(info.bloqueado === true);
  }
  function warning(show) { if (status) status.hidden = !show; }
  async function refresh() {
    if (busy || stopped || document.hidden) return;
    busy = true;
    const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const params = new URLSearchParams({q: list.dataset.evoQ || ""});
      if (selected) params.set("conversa", selected);
      const response = await fetch("/chat/evolution/estado?" + params, {
        signal: controller.signal, cache: "no-store", credentials: "same-origin", redirect: "error"
      });
      if ([401,403,404].includes(response.status)) {
        stopped = true; setBlocked(true); warning(true); list.replaceChildren(); if (messages) messages.replaceChildren(); return;
      }
      if (!response.ok) throw new Error("refresh");
      const result = await response.json();
      if (!result.resumo || !result.resumo.vinculada || !Array.isArray(result.resumo.conversas)) {
        stopped = true; setBlocked(true); warning(true); list.replaceChildren(); if (messages) messages.replaceChildren(); return;
      }
      redrawList(result.resumo.conversas);
      redrawMessages(result.conversa);
      warning(false);
    } catch (_) { warning(true); }
    finally { clearTimeout(timeout); busy = false; }
  }
  const timer = setInterval(refresh, 6000);
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("pagehide", () => { stopped = true; clearInterval(timer); }, {once: true});
  refresh();
})();
