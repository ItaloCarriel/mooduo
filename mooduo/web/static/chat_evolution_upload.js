// User-selected attachments only. The server remains authoritative.
(function () {
  "use strict";
  const el = id => document.getElementById(id);
  const form = el("evo-composer"), dialog = el("evo-upload-dialog"), file = el("evo-upload-file");
  if (!form || !dialog || !file) return;
  const preview = el("evo-upload-preview"), status = el("evo-upload-status"), name = el("evo-upload-name");
  const send = el("evo-upload-send"), close = el("evo-upload-close"), capture = el("evo-upload-capture");
  const stop = el("evo-upload-stop"), consent = el("evo-upload-consent"), check = el("evo-upload-check");
  const cid = form.dataset.evoConversa;
  const max = 4 * 1024 * 1024, ogg = "audio/ogg;codecs=opus";
  let allowed = false, blocked = true, consented = false, submitting = false, exhausted = false;
  let chosen = null, nonce = "", origin = "", objectUrl = "", stream = null, recorder = null, timer = null;
  let generation = 0, selection = "";
  const audioSupported = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
    typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(ogg));
  const cameraSupported = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  const active = () => allowed && !blocked && !submitting && !exhausted && /^[0-9a-f-]{36}$/.test(cid || "") &&
    typeof crypto.randomUUID === "function";
  function stopTracks(s) { if (s) for (const track of s.getTracks()) track.stop(); }
  function clear() {
    generation++;
    clearTimeout(timer); timer = null;
    if (recorder && recorder.state !== "inactive") { recorder.onstop = null; recorder.stop(); }
    recorder = null; stopTracks(stream); stream = null;
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = ""; chosen = null; nonce = ""; origin = ""; selection = "";
    file.value = ""; preview.replaceChildren(); name.textContent = ""; status.textContent = "";
    capture.hidden = stop.hidden = true; check.checked = false; send.disabled = true;
  }
  function update() {
    const enable = active();
    for (const b of form.querySelectorAll("[data-evo-pick]")) {
      const kind = b.dataset.evoPick;
      b.disabled = !enable || (kind === "camera" && !cameraSupported()) ||
        (kind === "microfone" && !audioSupported());
      if (kind === "camera") b.title = cameraSupported() ? "Abrir câmera" : "Câmera não disponível neste navegador";
      if (kind === "microfone") b.title = audioSupported() ? "Gravar áudio" : "Gravação Ogg/Opus não suportada; selecione um arquivo Ogg";
    }
    el("evo-media-reason").textContent = enable ? "PNG, JPEG, Ogg ou TXT · até 4 MiB" : exhausted ? "Envio anterior pode ter ocorrido. Recarregue e confira o histórico." : "Envio de anexos indisponível nesta conexão.";
    el("evo-mic-reason").textContent = enable ? (audioSupported() ? "Gravação Ogg/Opus · até 5 min" :
      "Gravação Ogg/Opus não suportada. Selecione um áudio Ogg.") : "Envio de áudio indisponível nesta conexão.";
    const micSummary = el("evo-mic").querySelector("summary");
    micSummary.title = enable ? "Áudio" : "Envio de áudio indisponível";
    micSummary.setAttribute("aria-label", micSummary.title);
    consent.hidden = consented;
    send.disabled = !enable || !chosen || (!consented && !check.checked);
  }
  function show() {
    if (!dialog.open) dialog.showModal();
    update();
  }
  function cancel() {
    if (submitting) return;
    clear(); if (dialog.open) dialog.close(); update();
  }
  function typeOf(f) {
    const ext = (f.name.split(".").pop() || "").toLowerCase();
    if (f.type === "image/jpeg" && ["jpg","jpeg"].includes(ext)) return "imagem";
    if (f.type === "image/png" && ext === "png") return "imagem";
    if (["audio/ogg","audio/ogg; codecs=opus",ogg].includes(f.type) && ["ogg","opus"].includes(ext)) return "audio";
    if (f.type === "text/plain" && ext === "txt") return "documento";
    return "";
  }
  function select(f, source, wanted) {
    clear(); if (!active()) return;
    const type = f && typeOf(f);
    if (!type || f.size < 1 || f.size > max || (wanted && wanted !== type)) {
      status.textContent = "Formato inválido ou arquivo acima de 4 MiB. Selecione PNG, JPEG, Ogg/Opus ou TXT.";
      show(); return;
    }
    chosen = f; origin = source; nonce = crypto.randomUUID();
    name.textContent = f.name + " · " + Math.ceil(f.size / 1024) + " KiB";
    if (type === "imagem" || type === "audio") {
      objectUrl = URL.createObjectURL(f);
      const media = document.createElement(type === "imagem" ? "img" : "audio");
      media.src = objectUrl; if (type === "imagem") media.alt = "Prévia local da imagem"; else media.controls = true;
      preview.append(media);
    } else status.textContent = "Arquivo TXT selecionado. Confira o nome antes de enviar.";
    show(); send.focus();
  }
  function choose(kind) {
    if (!active()) return;
    clear();
    selection = kind;
    file.accept = kind === "foto" ? "image/jpeg,image/png" : kind === "audio" ? "audio/ogg,.ogg,.opus" :
      "image/jpeg,image/png,audio/ogg,.ogg,.opus,text/plain,.txt";
    file.click();
  }
  file.addEventListener("change", () => {
    const f = file.files && file.files[0], kind = selection;
    if (f && active()) select(f, "arquivo", kind === "foto" ? "imagem" : kind === "audio" ? "audio" : "");
  });
  async function camera() {
    if (!active() || !cameraSupported()) return;
    clear(); const id = generation; show(); status.textContent = "Aguardando permissão da câmera.";
    try {
      const s = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:"environment"}},audio:false});
      if (id !== generation || !active() || !dialog.open) { stopTracks(s); return; }
      stream = s; const v = document.createElement("video");
      v.autoplay = true; v.muted = true; v.playsInline = true; v.srcObject = s; preview.append(v);
      capture.hidden = false; status.textContent = "Confira a imagem e capture a foto.";
      capture.onclick = () => {
        if (!active() || id !== generation || !v.videoWidth || !v.videoHeight) return;
        capture.disabled = true;
        const canvas = document.createElement("canvas"), scale = Math.min(1, Math.sqrt(12000000 / (v.videoWidth * v.videoHeight)));
        canvas.width = Math.max(1, Math.floor(v.videoWidth * scale)); canvas.height = Math.max(1, Math.floor(v.videoHeight * scale));
        canvas.getContext("2d").drawImage(v, 0, 0, canvas.width, canvas.height);
        canvas.toBlob(blob => {
          capture.disabled = false;
          if (id !== generation || !active()) return;
          select(blob ? new File([blob], "camera.jpg", {type:"image/jpeg"}) : null, "camera", "imagem");
        }, "image/jpeg", 0.85);
      };
    } catch (_) { if (id === generation) status.textContent = "Não foi possível abrir a câmera. Escolha uma imagem."; }
  }
  async function record() {
    if (!active() || !audioSupported()) return;
    clear(); const id = generation; show(); status.textContent = "Aguardando permissão do microfone.";
    try {
      const s = await navigator.mediaDevices.getUserMedia({audio:true,video:false});
      if (id !== generation || !active() || !dialog.open) { stopTracks(s); return; }
      stream = s;
      const rec = new MediaRecorder(s,{mimeType:ogg}); recorder = rec;
      const chunks = []; let size = 0, invalid = false;
      rec.ondataavailable = event => {
        size += event.data.size;
        if (size > max) { invalid = true; if (rec.state !== "inactive") rec.stop(); }
        else chunks.push(event.data);
      };
      rec.onerror = () => { invalid = true; if (rec.state !== "inactive") rec.stop(); };
      rec.onstop = () => {
        stopTracks(s); if (id !== generation || !active()) return;
        recorder = null;
        if (invalid) { clear(); status.textContent = "Gravação excedeu o limite ou falhou."; show(); return; }
        select(new File(chunks,"gravacao.ogg",{type:ogg}),"microfone","audio");
      };
      stop.onclick = () => { if (rec.state !== "inactive") rec.stop(); };
      rec.start(1000); stop.hidden = false; status.textContent = "Gravando áudio. Pare para ouvir antes de enviar.";
      timer = setTimeout(() => { if (rec.state !== "inactive") rec.stop(); },300000);
    } catch (_) {
      stopTracks(stream); stream = null;
      if (id === generation) status.textContent = "Não foi possível gravar Ogg/Opus. Escolha um áudio Ogg.";
    }
  }
  for (const b of form.querySelectorAll("[data-evo-pick]")) b.addEventListener("click", () => {
    if (!active() || b.disabled) return;
    const panel = b.closest("details"); if (panel) panel.open = false;
    const kind = b.dataset.evoPick;
    if (kind === "camera") void camera(); else if (kind === "microfone") void record(); else choose(kind);
  });
  check.addEventListener("change",update);
  close.addEventListener("click",cancel);
  dialog.addEventListener("cancel",e=>{e.preventDefault();cancel();});
  dialog.addEventListener("close",()=>{if (!submitting) clear();});
  send.addEventListener("click", async () => {
    if (!active() || !dialog.open || !chosen || (!consented && !check.checked) || !nonce) return;
    const token = document.querySelector('meta[name="csrf-token"]')?.content || form.querySelector('[name="csrf_token"]')?.value;
    if (!token) { status.textContent = "Sessão inválida. Recarregue a conversa."; return; }
    const body = new FormData();
    body.append("arquivo",chosen); body.append("chave",nonce); body.append("origem",origin);
    body.append("confirmar","1"); body.append("consentimento",consented ? "0" : "1");
    submitting = true; exhausted = true; close.disabled = true; update(); status.textContent = "Enviando anexo…";
    try {
      const response = await fetch("/chat/evolution/" + cid + "/anexos",{method:"POST",body,
        headers:{"X-CSRF-Token":token},credentials:"same-origin",redirect:"error",cache:"no-store"});
      const result = await response.json();
      if (!response.ok || result.estado !== "aceito") {
        status.textContent = "Envio não confirmado. Recarregue a conversa e confira o histórico antes de tentar novamente.";
        return;
      }
      status.textContent = "Anexo aceito pelo provedor.";
      window.location.reload();
    } catch (_) { status.textContent = "Envio não confirmado. Recarregue a conversa e confira o histórico."; }
    finally { submitting = false; close.disabled = false; clearTimeout(timer); update(); }
  });
  function apply(state) {
    allowed = state.anexos === true; blocked = state.bloqueado !== false;
    if (typeof state.consentido === "boolean" && state.consentido !== consented) { consented = state.consentido; check.checked = false; }
    if (!active() && !submitting && dialog.open && !exhausted) cancel();
    update();
  }
  document.addEventListener("mooduo:evo-composer", e=>apply(e.detail || {}));
  window.addEventListener("pagehide",clear,{once:true});
  apply({anexos:form.dataset.evoAnexos === "1",bloqueado:form.dataset.evoBloqueado !== "0",consentido:form.dataset.evoConsentido === "1"});
})();
