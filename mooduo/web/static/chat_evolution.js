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
  const destino = document.getElementById("evo-destino"), destinoNumero = document.getElementById("evo-destino-numero");
  const reviewDialog = document.getElementById("evo-review-dialog");
  const reviewForm = document.getElementById("evo-review-form");
  const reviewConfirm = document.getElementById("evo-review-confirm");
  const reviewSubmit = document.getElementById("evo-review-submit");
  let reviewing = "";
  const cancelDialog = document.getElementById("evo-cancel-dialog");
  const cancelForm = document.getElementById("evo-cancel-form");
  const cancelConfirm = document.getElementById("evo-cancel-confirm");
  const cancelSubmit = document.getElementById("evo-cancel-submit");
  let cancelling = "", cancelMode = "", cancelReturnFocus = null;
  let busy = false, stopped = false, listKey = "", messageKey = "", profileKey = "";

  function elem(tag, cls, value) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (value !== undefined) node.textContent = value;
    return node;
  }
  function avatarNode(row) {
    const expected = "/chat/evolution/" + row.id + "/foto";
    const name = row.nome || "";
    const fallback = elem("span", "ch-avatar" + (!name.trim() ? " ch-avatar-pessoa" : ""), name.trim().split(/\s+/).slice(0,2).map(w => [...w][0] || "").join("").toUpperCase());
    fallback.setAttribute("aria-hidden", "true");
    const version = typeof row.foto === "string" && row.foto.startsWith(expected + "?v=") ?
      row.foto.slice(expected.length + 3) : "";
    if (row.foto !== expected && !/^[0-9a-f-]{36}$/.test(version)) return fallback;
    const img = elem("img", "ch-avatar");
    img.src = version ? expected + "?v=" + version : expected; img.alt = ""; img.loading = "lazy"; img.style.objectFit = "cover";
    img.addEventListener("error", () => img.replaceWith(fallback), {once:true});
    return img;
  }
  function redrawProfile(info) {
    if (!perfil || !perfilAvatar || !info || info.id !== selected) return;
    const snapshot = JSON.stringify([info.nome, info.numero, info.foto]);
    if (snapshot === profileKey) return;
    profileKey = snapshot;
    const heading = perfil.querySelector("h1");
    heading.textContent = info.nome || info.numero;
    heading.title = info.nome ? info.numero : "";
    perfil.querySelector("p").textContent = "WhatsApp";
    if (destino && destinoNumero) {
      destinoNumero.textContent = info.numero;
      destino.querySelector("summary").setAttribute("aria-label", "Número do WhatsApp: " + info.numero);
      destino.hidden = !info.nome;
      if (destino.hidden) destino.open = false;
    }
    perfilAvatar.replaceChildren(avatarNode(info));
  }
  function clearProfile() {
    if (perfil) perfil.replaceChildren();
    if (perfilAvatar) perfilAvatar.replaceChildren();
    if (destino && destinoNumero) {
      destinoNumero.textContent = "";
      destino.querySelector("summary").setAttribute("aria-label", "Número do WhatsApp");
      destino.hidden = true;
      destino.open = false;
    }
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
      if (row.favorita === true) a.dataset.chFavorita = "1";
      const unread = Number.isSafeInteger(row.nao_lidas) && row.nao_lidas > 0 ? row.nao_lidas : 0;
      if (row.id === selected) a.setAttribute("aria-current", "page");
      const avatar = elem("span", "ch-avatar-wrap");
      avatar.append(avatarNode(row));
      const body = elem("span", "ch-conversa-corpo");
      const top = elem("span", "ch-conversa-topo");
      top.append(elem("span", "ch-nome" + (unread ? " ch-tem-nao-lidas" : ""), row.nome || row.numero));
      if (row.quando) {
        const parts = dateParts(row.quando), today = dateParts(new Date()), yesterday = dateParts(new Date(Date.now() - 86400000));
        if (parts.date) {
          const time = elem("time", "ch-quando" + (unread ? " ch-quando-nova" : ""), parts.date === today.date ? parts.hour :
            parts.date === yesterday.date ? "Ontem" : parts.date);
          time.dateTime = row.quando; time.title = parts.date + " " + parts.hour; top.append(time);
        }
      }
      const below = elem("span", "ch-conversa-baixo");
      const preview = elem("span", "ch-previa ch-evo-previa");
      const receipt = receiptState({direcao: row.previa_direcao, estado: row.previa_estado, recibo: row.previa_recibo});
      const sent = row.previa_direcao === "saida" && row.previa_estado === "aceito";
      if (receipt || sent) {
        const label = makeStatus({direcao: row.previa_direcao, estado: row.previa_estado, recibo: row.previa_recibo});
        if (label) preview.append(label);
      }
      if (["imagem", "audio"].includes(row.previa_midia)) {
        const type = elem("span", "ch-evo-tipo ch-evo-tipo-" + row.previa_midia);
        type.setAttribute("role", "img");
        type.setAttribute("aria-label", row.previa_midia === "imagem" ? "Imagem" : "Áudio");
        preview.append(type);
      }
      preview.append(elem("span", "ch-evo-previa-texto", row.previa || "Sem mensagens"));
      below.append(preview);
      if (row.favorita === true) {
        const mark = elem("span", "ch-evo-favorita-marca");
        mark.title = "Conversa favorita"; mark.setAttribute("aria-label", mark.title);
        below.append(mark);
      }
      if (unread) {
        const badge = elem("span", "ch-nao-lidas", unread > 99 ? "99+" : String(unread));
        badge.title = unread + " mensagens não lidas"; below.append(badge);
      }
      body.append(top, below); a.append(avatar, body); li.append(a); fragment.append(li);
    }
    if (!fragment.children.length) fragment.append(elem("li", "ch-vazio", "Nenhuma conversa no WhatsApp."));
    list.replaceChildren(fragment);
    if (search) search.dispatchEvent(new Event("input"));
  }
  function setBlocked(value, reason, consentido, anexos) {
    if (composer) {
      for (const ctrl of composer.querySelectorAll("textarea,button[type=submit]")) ctrl.disabled = value;
      const emoji = composer.querySelector("[data-evo-emoji]");
      if (emoji) {
        emoji.hidden = value;
        if (value) emoji.open = false;
      }
      document.dispatchEvent(new CustomEvent("mooduo:evo-composer", {
        detail: {bloqueado: value === true, consentido, anexos: anexos === true}
      }));
    }
    if (block) {
      block.hidden = !value;
      if (reason) block.textContent = reason;
      else if (value) block.textContent = "Envio indisponível. Confira a configuração da conta.";
    }
  }
  function closeReview() {
    if (reviewDialog && reviewDialog.open) reviewDialog.close();
    reviewing = "";
    if (reviewConfirm) reviewConfirm.checked = false;
    if (reviewSubmit) reviewSubmit.disabled = true;
  }
  if (reviewDialog && reviewForm && reviewConfirm && reviewSubmit) {
    document.addEventListener("click", event => {
      const button = event.target.closest("[data-evo-review]");
      if (!button || !messages || !messages.contains(button)) return;
      const id = button.dataset.evoReview;
      if (!/^[0-9a-f-]{36}$/.test(id) || !/^[0-9a-f-]{36}$/.test(selected)) return;
      const clock = new Date(button.dataset.evoQuando);
      document.getElementById("evo-review-date").textContent = Number.isNaN(clock.getTime()) ?
        "Mensagem sem confirmação" : "Mensagem de " + clock.toLocaleString("pt-BR");
      document.getElementById("evo-review-body").textContent = (button.dataset.evoCorpo || "").slice(0, 240);
      reviewForm.action = "/chat/evolution/" + selected + "/mensagens/" + id + "/conferencia";
      reviewForm.elements.chave.value = id;
      reviewConfirm.checked = false; reviewSubmit.disabled = true; reviewing = id;
      const menu = button.closest("details"); if (menu) menu.open = false;
      if (!reviewDialog.open) reviewDialog.showModal();
      reviewConfirm.focus();
    });
    reviewConfirm.addEventListener("change", () => { reviewSubmit.disabled = !reviewConfirm.checked; });
    reviewForm.addEventListener("submit", event => {
      if (!reviewing || !reviewConfirm.checked) event.preventDefault();
    });
    for (const button of reviewDialog.querySelectorAll("[data-evo-review-close]")) {
      button.addEventListener("click", closeReview);
    }
    reviewDialog.addEventListener("close", () => {
      reviewing = ""; reviewConfirm.checked = false; reviewSubmit.disabled = true;
    });
    const help = reviewDialog.querySelector("[data-evo-review-help]");
    if (help) help.addEventListener("click", () => {
      help.setAttribute("aria-expanded", help.getAttribute("aria-expanded") === "true" ? "false" : "true");
    });
  }
  function closeCancellation() {
    if (cancelDialog && cancelDialog.open) cancelDialog.close();
    cancelling = ""; cancelMode = "";
    if (cancelConfirm) cancelConfirm.checked = false;
    if (cancelSubmit) cancelSubmit.disabled = true;
  }
  if (cancelDialog && cancelForm && cancelConfirm && cancelSubmit) {
    // Also cover menus created by polling, after the native chat.js initial scan.
    document.addEventListener("toggle", event => {
      const menu = event.target;
      if (!messages || !menu.matches || !menu.matches(".ch-evo-cancel-menu") || !messages.contains(menu)) return;
      menu.classList.remove("ch-abre-cima");
      if (menu.open) {
        for (const other of messages.querySelectorAll(".ch-msg-menu[open]")) {
          if (other !== menu) other.open = false;
        }
        const box = menu.querySelector(".ch-msg-menu-lista"), pane = messages.parentElement;
        if (box && pane && box.getBoundingClientRect().bottom > pane.getBoundingClientRect().bottom) {
          menu.classList.add("ch-abre-cima");
        }
      }
    }, true);
    document.addEventListener("click", event => {
      // The contextual help remains usable by click/touch, keyboard focus and hover.
      const help = event.target.closest("[data-evo-cancel-help]");
      if (help && ((messages && messages.contains(help)) || cancelDialog.contains(help))) {
        help.setAttribute("aria-expanded", help.getAttribute("aria-expanded") === "true" ? "false" : "true");
        return;
      }
      const button = event.target.closest("[data-evo-cancel]");
      if (!button || !messages || !messages.contains(button)) return;
      const id = button.dataset.evoCancel, mode = button.dataset.evoCancelModo;
      if (!/^[0-9a-f-]{36}$/.test(id) || !/^[0-9a-f-]{36}$/.test(selected) ||
          !["antes_disparo", "encerrado_sem_confirmacao"].includes(mode)) return;
      const pre = mode === "antes_disparo", title = pre ? "Cancelar tentativa" : "Encerrar sem confirmação";
      const clock = dateParts(button.dataset.evoQuando);
      document.getElementById("evo-cancel-title").textContent = title;
      document.getElementById("evo-cancel-date").textContent = clock.date ? "Mensagem de " + clock.date + " " + clock.hour : "Tentativa de mensagem";
      document.getElementById("evo-cancel-body").textContent = (button.dataset.evoCorpo || "").slice(0, 240);
      document.getElementById("evo-cancel-status").textContent = pre ? "Aguardando disparo" : "Sem confirmação";
      document.getElementById("evo-cancel-note").hidden = !pre;
      document.getElementById("evo-cancel-warning").hidden = pre;
      document.getElementById("evo-cancel-label").textContent = pre ?
        "Confirmo o cancelamento antes do disparo." :
        "Entendi o risco de duplicidade e autorizo somente novas mensagens.";
      document.getElementById("evo-cancel-tip").textContent = pre ?
        "A tentativa será registrada como não enviada. A decisão e o histórico permanecem no sistema." :
        "O registro não comprova entrega nem falha no WhatsApp. O envio anterior não será repetido.";
      const modalHelp = cancelDialog.querySelector("[data-evo-cancel-help]");
      if (modalHelp) modalHelp.setAttribute("aria-expanded", "false");
      cancelling = id; cancelMode = mode;
      cancelForm.action = "/chat/evolution/" + selected + "/mensagens/" + id + "/cancelamento";
      cancelForm.elements.chave.value = id; cancelForm.elements.modo.value = mode;
      cancelConfirm.checked = false; cancelSubmit.disabled = true; cancelSubmit.textContent = title;
      const menu = button.closest("details");
      cancelReturnFocus = menu ? menu.querySelector("summary") : button;
      if (menu) menu.open = false;
      if (!cancelDialog.open) cancelDialog.showModal();
      cancelConfirm.focus();
    });
    cancelConfirm.addEventListener("change", () => { cancelSubmit.disabled = !cancelConfirm.checked; });
    cancelForm.addEventListener("submit", event => {
      if (!cancelling || !cancelMode || !cancelConfirm.checked || cancelSubmit.disabled ||
          cancelForm.elements.chave.value !== cancelling || cancelForm.elements.modo.value !== cancelMode) {
        event.preventDefault();
      }
    });
    for (const button of cancelDialog.querySelectorAll("[data-evo-cancel-close]")) {
      button.addEventListener("click", closeCancellation);
    }
    cancelDialog.addEventListener("close", () => {
      cancelling = ""; cancelMode = ""; cancelConfirm.checked = false; cancelSubmit.disabled = true;
      cancelForm.elements.chave.value = ""; cancelForm.elements.modo.value = "";
      cancelForm.removeAttribute("action");
      if (cancelReturnFocus && cancelReturnFocus.isConnected) cancelReturnFocus.focus();
      cancelReturnFocus = null;
    });
  }
  function messageSignature(row) {
    return JSON.stringify([row.direcao, row.corpo, row.quando, row.estado,
      row.midia ? [row.midia.tipo, row.midia.estado, row.midia.url, row.midia.recuperacao || null] : null, row.conferencia === true,
      row.cancelamento || "", row.resolucao_motivo || ""]);
  }
  function dateParts(value) {
    const clock = new Date(value);
    if (Number.isNaN(clock.getTime())) return {date: "", hour: ""};
    const timeZone = typeof list !== "undefined" && list.dataset.evoFuso || "America/Manaus";
    const formatter = new Intl.DateTimeFormat("pt-BR", {
      timeZone, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    });
    const parts = Object.fromEntries(formatter.formatToParts(clock).map(part => [part.type, part.value]));
    return {date: parts.day + "/" + parts.month + "/" + parts.year, hour: parts.hour + ":" + parts.minute};
  }
  function addRecovery(bubble, row) {
    const m = row.midia, rec = m && m.recuperacao;
    if (!rec || !["imagem", "audio", "documento"].includes(m.tipo) || !/^[0-9a-f-]{36}$/.test(row.id)) return;
    if (rec.estado === "recuperado" && m.estado === "disponivel") {
      bubble.append(elem("span", "ch-evo-recover-ok", m.tipo === "imagem" ? "Imagem recuperada" : "Áudio recuperado"));
      return;
    }
    if (m.estado !== "indisponivel") return;
    const group = elem("div", "ch-evo-recover-row");
    if (rec.estado === "verificando") {
      const status = elem("span", "ch-evo-recover-progress", "Verificando mídia…");
      status.setAttribute("role", "status"); group.append(status);
    } else {
      if (rec.estado === "recusado") {
        const status = elem("span", "ch-evo-recover-fail", "Não foi possível validar a mídia.");
        status.setAttribute("role", "status"); group.append(status);
      } else {
        const button = elem("button", "ch-evo-recover-btn", "Tentar recuperar");
        button.type = "button";
        if (rec.estado === "elegivel" && /^[0-9a-f-]{36}$/.test(rec.nonce || "")) {
          button.dataset.evoRecover = row.id; button.dataset.evoNonce = rec.nonce;
          button.dataset.evoRecoverTipo = m.tipo; button.dataset.evoQuando = row.quando;
          button.setAttribute("aria-haspopup", "dialog"); button.setAttribute("aria-controls", "evo-recover-dialog");
          group.append(button); bubble.append(group); return;
        }
        button.disabled = true; group.append(button);
      }
      const help = elem("span", "ch-nova-ajuda"), button = elem("button", "", "?");
      button.type = "button"; button.dataset.evoRecoverHelp = "";
      button.setAttribute("aria-label", "Por que a mídia está indisponível?");
      button.setAttribute("aria-expanded", "false");
      const tip = elem("span", "", rec.estado === "recusado" ?
        "Não foi possível confirmar a origem ou a integridade deste arquivo." :
        rec.estado === "aguardar" ? "Aguarde a janela inicial de recuperação." :
        "Não temos prova confiável da origem deste arquivo.");
      tip.id = "evo-recover-tip-" + row.id; tip.setAttribute("role", "tooltip");
      button.setAttribute("aria-describedby", tip.id); help.append(button, tip); group.append(help);
    }
    bubble.append(group);
  }
  function addMedia(bubble, row) {
    if (!row.midia) return;
    const m = row.midia, image = m.tipo === "imagem";
    const title = image ? "Imagem" : m.tipo === "documento" ? "Documento" : "Áudio";
    const expected = "/chat/evolution/" + selected + "/midia/" + row.id;
    if (m.estado !== "disponivel" || m.url !== expected || !["imagem", "audio"].includes(m.tipo)) {
      bubble.append(elem("div", "cv-corpo", title + (m.estado === "rejeitada" ? (image ? " rejeitada" : " rejeitado") : " indisponível")));
      if (m.estado === "indisponivel") addRecovery(bubble, row);
      return;
    }
    const ul = elem("ul", "ch-anexos"), li = elem("li", "ch-anexo ch-anexo-" + m.tipo);
    if (image) {
      const a = elem("a"); a.href = expected; a.target = "_blank"; a.rel = "noopener";
      const img = elem("img"); img.src = expected; img.loading = "lazy"; img.alt = "Imagem do WhatsApp";
      a.append(img); li.append(a);
    } else if (m.tipo === "documento") {
      const link = elem("a", "", "Baixar documento TXT"); link.href = expected; link.download = "documento.txt"; li.append(link);
    } else {
      const player = elem("audio"); player.src = expected; player.controls = true; player.preload = "none";
      player.setAttribute("aria-label", "Áudio do WhatsApp");
      li.append(player);
    }
    ul.append(li); bubble.append(ul); addRecovery(bubble, row);
  }
  function receiptState(row) {
    return row.direcao === "saida" && ["aceito", ""].includes(row.estado) &&
      ["entregue", "lida"].includes(row.recibo) ? row.recibo : "";
  }
  function makeStatus(row) {
    const receipt = receiptState(row);
    if (receipt) {
      const label = elem("span", "ch-evo-estado ch-evo-recibo ch-evo-" + receipt);
      label.title = receipt === "lida" ? "Lida" : "Entregue";
      label.setAttribute("role", "img"); label.setAttribute("aria-label", label.title);
      return label;
    }
    if (!row.estado) return null;
    const accepted = row.estado === "aceito" && row.direcao === "saida";
    const label = elem("span", "ch-evo-estado" + (accepted ? " ch-evo-aceito" : ""), accepted ? "" :
      row.estado === "incerto" ? (row.cancelamento === "antes_disparo" ? "Aguardando disparo" : "Sem confirmação") :
      row.estado === "resolvido_manual" ? (row.resolucao_motivo === "encerrado_sem_confirmacao" ? "Encerrada sem confirmação" : "Conferida manualmente") :
      row.estado === "recusado" ? "Recusada" : "Não enviada");
    if (accepted) {
      label.title = "Aceita pelo provedor, entrega ainda não confirmada";
      label.setAttribute("role", "img"); label.setAttribute("aria-label", label.title);
    } else if (row.estado === "resolvido_manual") label.title = "Registro manual não confirma entrega ou leitura";
    return label;
  }
  function updateReceipt(li, row) {
    const receipt = receiptState(row);
    if (li.dataset.evoRecibo === receipt) return;
    const meta = li.querySelector(".ch-meta");
    if (!meta) return;
    const old = meta.querySelector(".ch-evo-estado");
    const status = makeStatus(row);
    if (old && status) old.replaceWith(status);
    else if (old) old.remove();
    else if (status) meta.append(status);
    li.dataset.evoRecibo = receipt;
  }
  function cancellationMenu(box, row) {
    if (row.direcao !== "saida" || row.estado !== "incerto") return;
    if (["antes_disparo", "encerrado_sem_confirmacao"].includes(row.cancelamento)) {
      const button = elem("button", "", row.cancelamento === "antes_disparo" ? "Cancelar tentativa" : "Encerrar sem confirmação");
      button.type = "button"; button.dataset.evoCancel = row.id; button.dataset.evoCancelModo = row.cancelamento;
      button.dataset.evoCorpo = row.corpo; button.dataset.evoQuando = row.quando;
      button.setAttribute("aria-haspopup", "dialog"); button.setAttribute("aria-controls", "evo-cancel-dialog");
      box.append(button);
    } else if (row.cancelamento === "sem_prova") {
      const blocked = elem("div", "ch-evo-cancel-bloqueado"), label = elem("span", "ch-evo-cancel-label", "Encerrar sem confirmação");
      label.setAttribute("aria-disabled", "true");
      const helpWrap = elem("span", "ch-nova-ajuda"), help = elem("button", "", "?");
      help.type = "button"; help.dataset.evoCancelHelp = "";
      help.setAttribute("aria-label", "Por que o encerramento está indisponível?");
      help.setAttribute("aria-expanded", "false");
      const tip = elem("span", "", ""); tip.id = "evo-cancel-tip-" + row.id;
      tip.setAttribute("role", "tooltip"); help.setAttribute("aria-describedby", tip.id);
      tip.append(elem("strong", "", "Encerramento não comprovado"), elem("br"),
        elem("span", "", "O suporte precisa verificar se os processos de envio antigos foram encerrados. Não tente reenviar."));
      helpWrap.append(help, tip); blocked.append(label, helpWrap); box.append(blocked);
    }
  }
  function messageNode(row, signature) {
    const li = elem("li", "ch-msg ch-evo-mensagem " + (row.direcao === "saida" ? "ch-meu" : "ch-outro"));
    li.dataset.evoId = row.id; li.dataset.evoSig = signature;
    li.dataset.evoDirecao = row.direcao; li.dataset.evoRecibo = receiptState(row);
    const col = elem("div", "ch-balao-col"), bubble = elem("div", "ch-balao");
    if (row.corpo && (!row.midia || !["Imagem", "Áudio"].includes(row.corpo))) {
      bubble.append(elem("div", "cv-corpo", row.corpo));
    }
    addMedia(bubble, row);
    const meta = elem("div", "ch-meta"), parts = dateParts(row.quando);
    const time = elem("time", "", parts.hour);
    time.dateTime = row.quando; time.title = parts.date + " " + parts.hour; meta.append(time);
    const label = makeStatus(row);
    if (label) meta.append(label);
    bubble.append(meta);
    if (row.conferencia === true || (row.direcao === "saida" && row.estado === "incerto" &&
        ["antes_disparo", "encerrado_sem_confirmacao", "sem_prova"].includes(row.cancelamento))) {
      const menu = elem("details", "ch-msg-menu" + (row.cancelamento ? " ch-evo-cancel-menu" : "")), summary = elem("summary", "", "⌄");
      summary.setAttribute("aria-label", "Opções da mensagem"); summary.title = "Opções da mensagem";
      const box = elem("div", "ch-msg-menu-lista");
      if (row.conferencia === true) {
        const button = elem("button", "", "Registrar conferência");
        button.type = "button"; button.dataset.evoReview = row.id;
        button.dataset.evoCorpo = row.corpo; button.dataset.evoQuando = row.quando;
        button.setAttribute("aria-haspopup", "dialog"); button.setAttribute("aria-controls", "evo-review-dialog");
        box.append(button);
      }
      cancellationMenu(box, row);
      menu.append(summary, box); bubble.append(menu);
    }
    col.append(bubble); li.append(col);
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
      let position = 0, lastRow = null;
      for (const row of info.mensagens) {
        if (!/^[0-9a-f-]{36}$/.test(row.id)) continue;
        const signature = messageSignature(row);
        const previous = old.get(row.id);
        let same = false;
        try { same = !!previous && JSON.stringify(JSON.parse(previous.dataset.evoSig)) === signature; } catch (_) {}
        const li = same ? previous : messageNode(row, signature);
        if (same) updateReceipt(li, row);
        const grouped = lastRow && lastRow.direcao === row.direcao && dateParts(lastRow.quando).date === dateParts(row.quando).date;
        li.className = "ch-msg ch-evo-mensagem " + (row.direcao === "saida" ? "ch-meu" : "ch-outro") + (grouped ? " ch-agrupada" : "");
        lastRow = row;
        if (previous && !same) previous.replaceWith(li);
        if (messages.children[position] !== li) messages.insertBefore(li, messages.children[position] || null);
        old.delete(row.id);
        position++;
      }
      for (const obsolete of old.values()) obsolete.remove();
      if (bottom) scroll.scrollTop = scroll.scrollHeight;
    }
    if (typeof reviewing !== "undefined" && reviewing && !info.mensagens.some(row => row.id === reviewing && row.conferencia === true)) {
      closeReview();
    }
    if (typeof cancelling !== "undefined" && cancelling && !info.mensagens.some(row =>
        row.id === cancelling && row.estado === "incerto" && row.cancelamento === cancelMode)) {
      closeCancellation();
    }
    setBlocked(info.bloqueado === true, info.bloqueio, info.consentido === true, info.anexos_habilitados === true);
  }
  function warning(show) { if (status) status.hidden = !show; }
  function localState(active, info) {
    document.dispatchEvent(new CustomEvent("mooduo:evo-local", {
      detail: {active: active === true, conversa: info && info.id === selected ?
        {id: info.id, favorita: info.favorita, vistos_token: info.vistos_token} : null}
    }));
  }
  // One bounded hydration pass per open WhatsApp screen. No network to Evolution
  // from the state poll or for arbitrary numbers; the server independently validates
  // each existing conversation and guards rate, cache, lease, CSRF and account.
  let profileStarted = false;
  async function hydrate(result) {
    if (profileStarted || !result.resumo.perfis_ativos ||
        !window.location.pathname.startsWith("/chat/evolution")) return;
    profileStarted = true;
    const rows = [result.conversa, ...result.resumo.conversas].filter(row => row && row.perfil_pendente === true);
    const ids = [...new Set(rows.map(row => row.id).filter(id => /^[0-9a-f-]{36}$/.test(id)))].slice(0,16);
    for (const id of ids) {
      if (stopped || document.hidden) return;
      const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 16000);
      try {
        const response = await fetch("/chat/evolution/" + id + "/perfil", {
          method: "POST", signal: controller.signal, cache: "no-store",
          credentials: "same-origin", redirect: "error"
        });
        if ([401,403,404,422].includes(response.status)) return;
      } catch (_) { return; }
      finally { clearTimeout(timeout); }
      if (stopped || document.hidden) return;
      await new Promise(resolve => setTimeout(resolve, 6500));
    }
  }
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
        stopped = true; setBlocked(true); warning(true); list.replaceChildren(); if (messages) messages.replaceChildren(); clearProfile(); closeReview(); closeCancellation(); localState(false, null); return;
      }
      if (!response.ok) throw new Error("refresh");
      const result = await response.json();
      if (!result.resumo || !result.resumo.vinculada || !Array.isArray(result.resumo.conversas)) {
        stopped = true; setBlocked(true); warning(true); list.replaceChildren(); if (messages) messages.replaceChildren(); clearProfile(); closeReview(); closeCancellation(); localState(false, null); return;
      }
      redrawList(result.resumo.conversas);
      redrawMessages(result.conversa);
      redrawProfile(result.conversa);
      localState(result.resumo.estado_local_ativo, result.conversa);
      warning(false);
      void hydrate(result);
    } catch (_) { warning(true); }
    finally { clearTimeout(timeout); busy = false; }
  }
  const timer = setInterval(refresh, 6000);
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("pagehide", () => { stopped = true; clearInterval(timer); }, {once: true});
  refresh();
})();
