// Local per-operator exposure/favorites. No provider calls/read confirmations.
(function () {
  "use strict";
  const list = document.querySelector("[data-evo-poll]");
  if (!list) return;
  const cid = list.dataset.evoId || "";
  const messages = document.getElementById("evo-mensagens");
  const pane = messages && messages.parentElement;
  const favorite = document.getElementById("evo-favorita");
  const filter = document.querySelector('[data-ch-filtro="favoritas"]');
  const search = document.querySelector("[data-ch-lista-busca]");
  const error = document.getElementById("evo-local-erro");
  const UUID = /^[0-9a-f-]{36}$/;
  const DWELL = 350;
  const visibleSince = new Map(), acknowledged = new Set();
  let observer, timer, exposureController, favoriteController, favoriteBusy = false;
  let token = messages && messages.dataset.evoVistosToken || "";
  let active = !!(filter && !filter.hidden);
  let stopped = false, posting = false;

  function eligible() {
    return active && !stopped && !!token && UUID.test(cid) && messages && pane &&
      messages.isConnected && document.visibilityState === "visible" && document.hasFocus() &&
      location.pathname === "/chat/evolution/" + cid && !document.querySelector("dialog[open]") &&
      !!pane.getClientRects().length;
  }
  function visibleNow(bubble) {
    if (!eligible() || !messages.contains(bubble)) return false;
    const rect = bubble.getBoundingClientRect(), p = pane.getBoundingClientRect();
    const top = Math.max(0, rect.top, p.top), bottom = Math.min(innerHeight, rect.bottom, p.bottom);
    const left = Math.max(0, rect.left, p.left), right = Math.min(innerWidth, rect.right, p.right);
    if (bottom - top < Math.min(24, rect.height) || right <= left || rect.height <= 0) return false;
    const hit = document.elementFromPoint((left + right) / 2, (top + bottom) / 2);
    return !!hit && (hit === bubble || bubble.contains(hit));
  }
  function resetObserver() {
    if (observer) observer.disconnect();
    observer = undefined;
    visibleSince.clear();
    clearTimeout(timer); timer = undefined;
  }
  function watch() {
    resetObserver();
    if (!eligible() || !("IntersectionObserver" in window)) return;
    observer = new IntersectionObserver(entries => {
      if (!eligible()) return;
      for (const entry of entries) {
        const row = entry.target.closest("[data-evo-id][data-evo-direcao='entrada']");
        if (!row || !UUID.test(row.dataset.evoId)) continue;
        const id = row.dataset.evoId;
        if (entry.isIntersecting && !acknowledged.has(id) && visibleNow(entry.target)) {
          if (!visibleSince.has(id)) visibleSince.set(id, {bubble: entry.target, since: performance.now()});
        } else visibleSince.delete(id);
      }
      schedule();
    }, {root: pane, threshold: [0, 0.01, 0.5, 1]});
    for (const row of messages.querySelectorAll("[data-evo-id][data-evo-direcao='entrada']")) {
      if (!UUID.test(row.dataset.evoId) || acknowledged.has(row.dataset.evoId)) continue;
      const bubble = row.querySelector(".ch-balao");
      if (bubble) observer.observe(bubble);
    }
  }
  function schedule() {
    clearTimeout(timer); timer = undefined;
    if (!eligible() || posting || !visibleSince.size) return;
    const first = Math.min(...Array.from(visibleSince.values(), x => x.since));
    timer = setTimeout(flush, Math.max(0, DWELL - (performance.now() - first)));
  }
  async function post(path, payload, controller) {
    const csrf = typeof window.mooduoCsrfToken === "function" && window.mooduoCsrfToken();
    if (!csrf) throw new Error("sessão");
    const response = await fetch("/chat/evolution/" + cid + "/" + path, {
      method: "POST", credentials: "same-origin", redirect: "error", cache: "no-store",
      headers: {"Content-Type": "application/json", "Accept": "application/json", "X-CSRF-Token": csrf},
      body: JSON.stringify(payload), signal: controller.signal
    });
    if (!response.ok) throw new Error(String(response.status));
    return response.json();
  }
  async function flush() {
    timer = undefined;
    if (!eligible() || posting) return;
    const now = performance.now(), ids = [];
    for (const [id, item] of visibleSince) {
      if (!visibleNow(item.bubble)) { visibleSince.delete(id); continue; }
      if (now - item.since >= DWELL && !acknowledged.has(id)) ids.push(id);
      if (ids.length === 100) break;
    }
    if (!ids.length) { schedule(); return; }
    posting = true;
    const sentToken = token, controller = new AbortController();
    exposureController = controller;
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const result = await post("lidas", {snapshot: sentToken, entradas: ids}, controller);
      if (result && result.ok === true && !controller.signal.aborted && !stopped) {
        for (const id of ids) { acknowledged.add(id); visibleSince.delete(id); }
      }
    } catch (_) {
      // Retry only after a newly authorized poll/visibility cycle, not in a loop.
      resetObserver();
    } finally {
      clearTimeout(timeout); posting = false;
      if (exposureController === controller) exposureController = undefined;
      schedule();
    }
  }
  function updateFavorite(value) {
    if (!favorite || favoriteBusy) return;
    const known = active && typeof value === "boolean";
    favorite.hidden = !known;
    if (known) favorite.setAttribute("aria-pressed", String(value));
  }
  function updateFilter() {
    if (filter) filter.hidden = !active;
    if (search) search.dispatchEvent(new Event("input"));
  }
  if (favorite) favorite.addEventListener("click", async () => {
    if (!active || favorite.hidden || favoriteBusy || !UUID.test(cid) || stopped ||
        location.pathname !== "/chat/evolution/" + cid) return;
    const desired = favorite.getAttribute("aria-pressed") !== "true";
    favoriteBusy = true; favorite.disabled = true; favorite.setAttribute("aria-busy", "true");
    if (error) error.hidden = true;
    const controller = new AbortController(); favoriteController = controller;
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const result = await post("favorita", {favorita: desired}, controller);
      if (!controller.signal.aborted && active && !stopped && result && result.favorita === desired) {
        favorite.setAttribute("aria-pressed", String(desired));
      }
    } catch (_) {
      if (error && active && !stopped) {
        error.textContent = "Não foi possível atualizar o favorito. Tente novamente.";
        error.hidden = false;
      }
    } finally {
      clearTimeout(timeout); favoriteBusy = false; favorite.disabled = false; favorite.removeAttribute("aria-busy");
      if (favoriteController === controller) favoriteController = undefined;
      if (!active || stopped) favorite.hidden = true;
    }
  });
  function cancelExposure() {
    resetObserver();
    if (exposureController) exposureController.abort();
  }
  document.addEventListener("mooduo:evo-local", event => {
    const d = event.detail || {}, info = d.conversa;
    active = d.active === true;
    token = active && info && info.id === cid && typeof info.vistos_token === "string" ? info.vistos_token : "";
    if (!active) {
      cancelExposure();
      if (favoriteController) favoriteController.abort();
      if (error) { error.textContent = ""; error.hidden = true; }
    }
    updateFavorite(info && info.id === cid ? info.favorita : undefined);
    updateFilter();
    watch();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") watch();
    else cancelExposure();
  });
  window.addEventListener("focus", watch);
  window.addEventListener("blur", cancelExposure);
  window.addEventListener("pagehide", () => {
    stopped = true; cancelExposure();
    if (favoriteController) favoriteController.abort();
  }, {once: true});
  // The conversation is already explicitly open; opening/polling lists alone never marks items.
  watch();
})();
