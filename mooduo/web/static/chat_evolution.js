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
  const perfil = document.getElementById("evo-perfil"), perfilAvatar = document.getElementById("evo-perfil-avatar");
  let busy = false, stopped = false, listKey = "", messageKey = "", profileKey = "";

  function elem(tag, cls, value) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (value !== undefined) node.textContent = value;
    return node;
  }
  function avatarNode(row) {
    const expected = "/chat/evolution/" + row.id + "/foto";
    const name = row.nome || "W";
    const fallback = elem("span", "ch-avatar", name.trim().split(/\s+/).slice(0,2).map(w => [...w][0] || "").join("").toUpperCase() || "W");
    fallback.setAttribute("aria-hidden", "true");
    if (row.foto !== expected) return fallback;
    const img = elem("img", "ch-avatar");
    img.src = expected; img.alt = ""; img.loading = "lazy"; img.style.objectFit = "cover";
    img.addEventListener("error", () => img.replaceWith(fallback), {once:true});
    return img;
  }
  function redrawProfile(info) {
    if (!perfil || !perfilAvatar || !info || info.id !== selected) return;
    const snapshot = JSON.stringify([info.nome, info.numero, info.foto]);
    if (snapshot === profileKey) return;
    profileKey = snapshot;
    perfil.querySelector("h1").textContent = info.nome || info.numero;
    perfil.querySelector("p").textContent = (info.nome ? info.numero + " · " : "") + "WhatsApp";
    perfilAvatar.replaceChildren(avatarNode(info));
  }
  function clearProfile() {
    if (perfil) perfil.replaceChildren();
    if (perfilAvatar) perfilAvatar.replaceChildren();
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
      const avatar = elem("span", "ch-avatar-wrap");
      avatar.append(avatarNode(row));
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
  function messageSignature(row) {
    return JSON.stringify([row.direcao, row.corpo, row.quando, row.estado,
      row.midia ? [row.midia.tipo, row.midia.estado, row.midia.url] : null]);
  }
  function addMedia(bubble, row) {
    if (!row.midia) return;
    const m = row.midia, image = m.tipo === "imagem";
    const title = image ? "Imagem" : "Áudio";
    const expected = "/chat/evolution/" + selected + "/midia/" + row.id;
    if (m.estado !== "disponivel" || m.url !== expected || !["imagem", "audio"].includes(m.tipo)) {
      bubble.append(elem("div", "cv-corpo", title + (m.estado === "rejeitada" ? (image ? " rejeitada" : " rejeitado") : " indisponível")));
      return;
    }
    const ul = elem("ul", "ch-anexos"), li = elem("li", "ch-anexo ch-anexo-" + m.tipo);
    if (image) {
      const a = elem("a"); a.href = expected; a.target = "_blank"; a.rel = "noopener";
      const img = elem("img"); img.src = expected; img.loading = "lazy"; img.alt = "Imagem do WhatsApp";
      a.append(img); li.append(a);
    } else {
      const player = elem("audio"); player.src = expected; player.controls = true; player.preload = "none";
      player.setAttribute("aria-label", "Áudio do WhatsApp");
      li.append(player);
    }
    ul.append(li); bubble.append(ul);
  }
  function messageNode(row, signature) {
    const li = elem("li", "ch-msg " + (row.direcao === "saida" ? "ch-meu" : "ch-outro"));
    li.dataset.evoId = row.id; li.dataset.evoSig = signature;
    const col = elem("div", "ch-balao-col"), bubble = elem("div", "ch-balao");
    if (row.corpo && (!row.midia || !["Imagem", "Áudio"].includes(row.corpo))) {
      bubble.append(elem("div", "cv-corpo", row.corpo));
    }
    addMedia(bubble, row);
    const meta = elem("div", "ch-meta"), clock = new Date(row.quando);
    const time = elem("time", "", Number.isNaN(clock.getTime()) ? "" :
      clock.toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit"}));
    time.dateTime = row.quando; meta.append(time);
    if (row.estado) meta.append(elem("span", "", row.estado === "aceito" ? "Aceita" :
      row.estado === "incerto" ? "Sem confirmação" : "Não enviada"));
    bubble.append(meta); col.append(bubble); li.append(col);
    return li;
  }
  function redrawMessages(info) {
    if (!messages || !info || info.id !== selected) return;
    const snapshot = JSON.stringify(info.mensagens);
    if (snapshot !== messageKey) {
      messageKey = snapshot;
      const scroll = messages.parentElement;
      const bottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 80;
      // Keep unchanged DOM/audio elements alive while newer messages arrive.
      const old = new Map(Array.from(messages.children).map((n) => [n.dataset.evoId, n]));
      let position = 0;
      for (const row of info.mensagens) {
        if (!/^[0-9a-f-]{36}$/.test(row.id)) continue;
        const signature = messageSignature(row);
        const previous = old.get(row.id);
        let same = false;
        try { same = !!previous && JSON.stringify(JSON.parse(previous.dataset.evoSig)) === signature; } catch (_) {}
        const li = same ? previous : messageNode(row, signature);
        if (previous && !same) previous.replaceWith(li);
        if (messages.children[position] !== li) messages.insertBefore(li, messages.children[position] || null);
        old.delete(row.id);
        position++;
      }
      for (const obsolete of old.values()) obsolete.remove();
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
        stopped = true; setBlocked(true); warning(true); list.replaceChildren(); if (messages) messages.replaceChildren(); clearProfile(); return;
      }
      if (!response.ok) throw new Error("refresh");
      const result = await response.json();
      if (!result.resumo || !result.resumo.vinculada || !Array.isArray(result.resumo.conversas)) {
        stopped = true; setBlocked(true); warning(true); list.replaceChildren(); if (messages) messages.replaceChildren(); clearProfile(); return;
      }
      redrawList(result.resumo.conversas);
      redrawMessages(result.conversa);
      redrawProfile(result.conversa);
      warning(false);
    } catch (_) { warning(true); }
    finally { clearTimeout(timeout); busy = false; }
  }
  const timer = setInterval(refresh, 6000);
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("pagehide", () => { stopped = true; clearInterval(timer); }, {once: true});
  refresh();
})();
