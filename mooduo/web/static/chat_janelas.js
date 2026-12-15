// Mooduo — janelas flutuantes do chat (balões no canto da tela), como no Odoo.
// Abrir uma conversa pelo menu de mensagens do topo abre uma janela pequena embaixo, à direita, em vez do app Chat;
// "Nova mensagem" abre a janela "Para:" que procura a pessoa e começa a conversa direta.
// As janelas abertas ficam no sessionStorage: a navegação interna (spa.js) troca o <body> e roda este arquivo de novo
// (REINICIAR), que as remonta. Atualiza a cada 5 s só as janelas abertas (não minimizadas) e com a aba visível.
(function () {
  "use strict";
  var CHAVE = "mooduo.chat.janelas", MAX = 3, INTERVALO = 5000, NOVA = "nova";
  var antiga = document.getElementById("mo-chat-dock");
  if (antiga) antiga.remove();
  if (!document.querySelector("[data-chat-recentes]")) { window.mooduoChat = null; return; }   // sem o app Chat

  var dock = document.createElement("div");
  dock.id = "mo-chat-dock";
  dock.className = "o-chat-dock";
  document.body.appendChild(dock);
  var janelas = {};                                          // id -> { el, lista, ultima, min, carregando }
  var formatoHora = new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit" });
  var formatoDia = new Intl.DateTimeFormat("pt-BR", { day: "numeric", month: "short" });
  var ICONES = {
    min: '<path d="M5 12h14"/>',
    fechar: '<path d="M18 6 6 18M6 6l12 12"/>',
    abrir: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    enviar: '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    lapis: '<path d="M17 3a2.85 2.85 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/>',
    emoji: '<circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><path d="M9 9h.01M15 9h.01"/>',
    clipe: '<path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/>',
    camera: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3Z"/><circle cx="12" cy="13" r="3"/>',
    mic: '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/>',
    lixo: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/>'
  };
  var ACEITA = "image/*,video/*,audio/*,application/pdf,.txt,.csv,.zip,.xml,.doc,.docx,.xls,.xlsx,.pptx";
  var TIPOS_AUDIO = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
  var PODE_GRAVAR = !!(window.MediaRecorder && navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
    window.isSecureContext);
  function tempo(ms) {
    var seg = Math.round(ms / 1000);
    return Math.floor(seg / 60) + ":" + ("0" + (seg % 60)).slice(-2);
  }

  function icone(nome) {
    var s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("class", "o-icon");
    s.setAttribute("aria-hidden", "true");
    s.innerHTML = ICONES[nome];                               // constante acima, nunca dado de usuário
    return s;
  }
  function el(tag, classe, texto) {
    var e = document.createElement(tag);
    if (classe) e.className = classe;
    if (texto != null) e.textContent = texto;
    return e;
  }
  function botao(nome, rotulo, fn) {
    var b = el("button", "o-chat-janela-btn");
    b.type = "button";
    b.title = rotulo;
    b.setAttribute("aria-label", rotulo);
    b.appendChild(icone(nome));
    b.addEventListener("click", function (ev) { ev.stopPropagation(); fn(); });
    return b;
  }

  function lerEstado() {
    try {
      var v = JSON.parse(sessionStorage.getItem(CHAVE) || "[]");
      return Array.isArray(v) ? v.filter(function (j) { return j && typeof j.id === "string"; }).slice(0, MAX) : [];
    } catch (e) { return []; }
  }
  function gravarEstado() {
    var v = Array.prototype.map.call(dock.children, function (n) {
      var id = n.getAttribute("data-id");
      return { id: id, min: !!(janelas[id] && janelas[id].min), nome: janelas[id] && janelas[id].nome || "" };
    });
    try { sessionStorage.setItem(CHAVE, JSON.stringify(v)); } catch (e) { /* modo privado: só não lembra */ }
  }

  function json(r) {
    var tipo = r.headers.get("content-type") || "";
    if (!tipo.includes("application/json")) throw new Error("Não foi possível falar com o Chat.");
    return r.json().then(function (d) {
      if (!r.ok) throw new Error(d && d.erro || "Não foi possível falar com o Chat.");
      return d;
    });
  }

  function fechar(id) {
    var j = janelas[id];
    if (!j) return;
    if (j.pararGravacao) j.pararGravacao();
    j.el.remove();
    delete janelas[id];
    gravarEstado();
  }
  function minimizar(id, valor) {
    var j = janelas[id];
    if (!j) return;
    j.min = valor == null ? !j.min : valor;
    j.el.classList.toggle("is-min", j.min);
    gravarEstado();
    if (!j.min && j.carregar) j.carregar();
  }
  function limitar(novaId) {
    // no máximo MAX janelas: a mais antiga (a da esquerda) sai para dar lugar à nova
    while (dock.children.length > MAX) {
      var ultimo = dock.lastElementChild, id = ultimo.getAttribute("data-id");
      if (id === novaId) break;
      fechar(id);
    }
  }

  function moldura(id, titulo) {
    var caixa = el("section", "o-chat-janela");
    caixa.setAttribute("data-id", id);
    caixa.setAttribute("role", "dialog");
    caixa.setAttribute("aria-label", titulo);
    var topo = el("header", "o-chat-janela-topo");
    topo.addEventListener("click", function () { minimizar(id); });
    caixa.appendChild(topo);
    dock.insertBefore(caixa, dock.firstChild);                // a mais nova fica à direita (row-reverse no CSS)
    return { caixa: caixa, topo: topo };
  }

  // ------------------------------------------------------------------ conversa
  // Balão no estilo do WhatsApp: as suas à direita (verde), as dos outros à esquerda (branco), nome de quem escreveu
  // dentro do balão nos canais, hora no canto de baixo; mensagens seguidas da mesma pessoa ficam juntas, sem "rabinho".
  function bolha(m, anterior, canal) {
    var li = el("li", "o-chat-msg" + (m.meu ? " is-minha" : ""));
    var quando = m.quando ? new Date(m.quando) : null;
    var valida = quando && !Number.isNaN(quando.valueOf());
    var antes = anterior && anterior.quando ? new Date(anterior.quando) : null;
    if (valida && (!antes || antes.toDateString() !== quando.toDateString())) {
      li.appendChild(el("div", "o-chat-msg-dia", formatoDia.format(quando)));
    }
    var juntar = anterior && anterior.autor === m.autor && valida && antes && (quando - antes) < 5 * 60 * 1000;
    if (juntar) li.classList.add("is-seguida");
    var balao = el("div", "o-chat-msg-balao");
    if (canal && !m.meu && !juntar) balao.appendChild(el("strong", "o-chat-msg-autor", m.autor));
    if (m.responde_a) {
      var cit = el("blockquote", "o-chat-msg-cita");
      cit.appendChild(el("strong", "", m.responde_a.autor));
      cit.appendChild(el("span", "", m.responde_a.corpo || "Mensagem apagada"));
      balao.appendChild(cit);
    }
    (m.anexos || []).forEach(function (a) {
      if (a.tipo === "audio" || a.tipo === "video") {
        var midia = el(a.tipo === "audio" ? "audio" : "video", "o-chat-msg-" + a.tipo);
        midia.controls = true; midia.preload = "metadata"; midia.src = a.url;
        midia.setAttribute("aria-label", a.nome);
        balao.appendChild(midia);
      } else if (a.tipo === "imagem") {
        var link = el("a", "o-chat-msg-img");
        link.href = a.url; link.target = "_blank"; link.rel = "noopener";
        var img = el("img"); img.src = a.url; img.alt = a.nome; img.loading = "lazy";
        link.appendChild(img);
        balao.appendChild(link);
      } else {
        var arq = el("a", "o-chat-msg-arquivo", "📎 " + a.nome);
        arq.href = a.url + "?baixar=1";
        balao.appendChild(arq);
      }
    });
    if (m.apagada) balao.appendChild(el("em", "o-chat-msg-apagada", "Mensagem apagada"));
    else if (m.corpo) balao.appendChild(el("span", "o-chat-msg-texto", m.corpo));
    var meta = el("span", "o-chat-msg-meta", (m.editada && !m.apagada ? "editada · " : "") +
      (valida ? formatoHora.format(quando) : ""));
    if (valida) meta.title = formatoDia.format(quando) + ", " + formatoHora.format(quando);
    balao.appendChild(meta);
    li.appendChild(balao);
    return li;
  }

  function abrir(id, opcoes) {
    opcoes = opcoes || {};
    if (janelas[NOVA] && opcoes.daNova) fechar(NOVA);
    if (janelas[id]) {
      dock.insertBefore(janelas[id].el, dock.firstChild);
      minimizar(id, false);
      var campo = janelas[id].el.querySelector("textarea");
      if (campo && !opcoes.semFoco) campo.focus();
      gravarEstado();
      return;
    }
    var m = moldura(id, "Conversa");
    var avatar = el("span", "o-chat-janela-avatar", "·");
    avatar.setAttribute("aria-hidden", "true");
    var status = el("span", "o-chat-janela-status");
    var nome = el("strong", "o-chat-janela-nome", "Carregando…");
    var abrirApp = el("a", "o-chat-janela-btn");
    abrirApp.href = "/chat/" + encodeURIComponent(id);
    abrirApp.title = "Abrir no Chat";
    abrirApp.setAttribute("aria-label", "Abrir no Chat");
    abrirApp.setAttribute("data-spa", "off");
    abrirApp.appendChild(icone("abrir"));
    abrirApp.addEventListener("click", function (ev) { ev.stopPropagation(); fechar(id); });
    var acoes = el("span", "o-chat-janela-acoes");
    acoes.append(abrirApp, botao("min", "Minimizar", function () { minimizar(id); }),
      botao("fechar", "Fechar", function () { fechar(id); }));
    var ident = el("span", "o-chat-janela-ident");
    ident.append(avatar, status, nome);
    m.topo.append(ident, acoes);

    var lista = el("ol", "o-chat-janela-lista");
    lista.setAttribute("aria-live", "polite");
    var aviso = el("p", "o-chat-janela-aviso", "Carregando conversa…");
    aviso.setAttribute("role", "status");
    var corpo = el("div", "o-chat-janela-corpo");
    corpo.append(aviso, lista);

    // campo de envio no jeito do WhatsApp: emoji, anexo e foto à esquerda; à direita o microfone (campo vazio) ou
    // o avião de enviar. Arquivos escolhidos ficam como etiquetas acima e vão juntos no próximo envio.
    var form = el("form", "o-chat-janela-envio");
    var pendentes = el("ul", "o-chat-janela-pendentes");
    pendentes.setAttribute("aria-label", "Arquivos para enviar");
    var estado = el("p", "o-chat-janela-estado");
    estado.setAttribute("role", "status");
    var linha = el("div", "o-chat-janela-linha");
    var painel = el("div", "o-chat-janela-emojis");
    painel.hidden = true;
    painel.setAttribute("role", "group");
    painel.setAttribute("aria-label", "Emojis");
    var btEmoji = botao("emoji", "Emoji", function () { painel.hidden = !painel.hidden; });
    var arquivoIn = el("input");
    arquivoIn.type = "file"; arquivoIn.multiple = true; arquivoIn.accept = ACEITA; arquivoIn.hidden = true;
    var fotoIn = el("input");
    fotoIn.type = "file"; fotoIn.accept = "image/*,video/*"; fotoIn.setAttribute("capture", "environment"); fotoIn.hidden = true;
    var btAnexo = botao("clipe", "Anexar arquivo (imagem, vídeo, áudio ou documento)", function () { arquivoIn.click(); });
    var btFoto = botao("camera", "Foto ou vídeo", function () { fotoIn.click(); });
    var campo = el("textarea");
    campo.rows = 1;
    campo.maxLength = 4000;
    campo.placeholder = "Mensagem…";
    campo.setAttribute("aria-label", "Mensagem");
    var enviar = el("button", "o-chat-janela-btn o-chat-janela-enviar");
    enviar.type = "submit";
    enviar.title = "Enviar";
    enviar.setAttribute("aria-label", "Enviar");
    enviar.appendChild(icone("enviar"));
    var btGravar = botao("mic", "Gravar áudio", function () { gravar(); });
    btGravar.classList.add("o-chat-janela-enviar");
    var gravacao = el("div", "o-chat-janela-gravacao");
    gravacao.hidden = true;
    var relogio = el("span", "o-chat-janela-relogio", "0:00");
    var btDescartar = botao("lixo", "Descartar áudio", function () { pararGravacao(false); });
    var btEnviarAudio = botao("enviar", "Enviar áudio", function () { pararGravacao(true); });
    btEnviarAudio.classList.add("o-chat-janela-enviar");
    gravacao.append(btDescartar, el("span", "o-chat-janela-rec", ""), relogio, btEnviarAudio);
    linha.append(btEmoji, btAnexo, btFoto, campo, btGravar, enviar);
    form.append(painel, pendentes, estado, linha, gravacao, arquivoIn, fotoIn);
    m.caixa.append(corpo, form);

    var j = { el: m.caixa, lista: lista, ultima: null, min: !!opcoes.min, carregando: false, enviando: false,
      nome: typeof opcoes.nome === "string" ? opcoes.nome.slice(0, 120) : "" };
    janelas[id] = j;
    m.caixa.classList.toggle("is-min", j.min);

    function noFim() { return corpo.scrollHeight - corpo.scrollTop - corpo.clientHeight < 40; }
    function carregar() {
      if (j.carregando || !janelas[id]) return;
      j.carregando = true;
      fetch("/chat/" + encodeURIComponent(id) + "/janela", {
        credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" }
      }).then(json).then(function (d) {
        if (!janelas[id]) return;
        nome.textContent = j.nome = d.nome;
        gravarEstado();
        m.caixa.setAttribute("aria-label", "Conversa com " + d.nome);
        avatar.textContent = d.direto ? (d.nome || "?").charAt(0).toLocaleUpperCase() : "#";
        status.className = "o-chat-janela-status" + (d.direto ? (d.online ? " is-online" : " is-offline") : "");
        status.title = d.direto ? (d.online ? "Online" : "Offline") : "";
        campo.placeholder = d.membro ? "Mensagem" : "Entre no canal pelo Chat";
        campo.disabled = btEmoji.disabled = btAnexo.disabled = btFoto.disabled = !d.membro;
        btGravar.hidden = !PODE_GRAVAR;
        btGravar.disabled = !d.membro || j.enviando;
        enviar.disabled = !d.membro || j.enviando;
        j.maxAnexos = d.max_anexos || 10;
        j.limiteMb = d.limite_mb || 0;
        if (!painel.childElementCount && d.emojis) {
          d.emojis.forEach(function (e) {
            var b = el("button", "o-chat-janela-emoji", e);
            b.type = "button";
            b.setAttribute("aria-label", "Inserir " + e);
            b.addEventListener("click", function () { inserir(e); });
            painel.appendChild(b);
          });
        }
        trocarBotao();
        var ultima = d.mensagens.map(function (x) { return x.id + (x.apagada ? "a" : "") + (x.editada ? "e" : "") +
          x.corpo.length; }).join("|");
        if (ultima === j.ultima) return;
        var tocando = Array.prototype.some.call(lista.querySelectorAll("audio, video"), function (x) { return !x.paused; });
        if (tocando && j.ultima != null) return;              // não corta o áudio/vídeo: redesenha no próximo aviso
        var estavaNoFim = j.ultima == null || noFim();
        j.ultima = ultima;
        aviso.textContent = d.mensagens.length ? "" : "Nenhuma mensagem ainda. Diga oi!";
        lista.replaceChildren.apply(lista, d.mensagens.map(function (msg, i) { return bolha(msg, d.mensagens[i - 1], !d.direto); }));
        if (estavaNoFim) corpo.scrollTop = corpo.scrollHeight;
      }).catch(function (err) {
        if (!janelas[id]) return;
        if (j.ultima == null) { aviso.textContent = err.message; nome.textContent = "Conversa"; }
      }).finally(function () { j.carregando = false; });
    }
    j.carregar = carregar;

    var arquivos = [];                                         // escolhidos e ainda não enviados
    function trocarBotao() {                                  // microfone com o campo vazio, avião com algo a enviar
      var temAlgo = !!campo.value.trim() || arquivos.length > 0;
      enviar.hidden = PODE_GRAVAR && !temAlgo;
      btGravar.hidden = !PODE_GRAVAR || temAlgo;
    }
    function desenharPendentes() {
      pendentes.replaceChildren.apply(pendentes, arquivos.map(function (f, i) {
        var li = el("li", "o-chat-janela-pendente");
        li.appendChild(el("span", "", f.name));
        li.appendChild(botao("fechar", "Tirar " + f.name, function () { arquivos.splice(i, 1); desenharPendentes(); }));
        return li;
      }));
      trocarBotao();
    }
    function juntar(lista) {
      var limite = (j.limiteMb || 0) * 1024 * 1024;
      Array.prototype.forEach.call(lista, function (f) {
        if (arquivos.length >= (j.maxAnexos || 10)) { estado.textContent = "Envie no máximo " + (j.maxAnexos || 10) + " arquivos de uma vez."; return; }
        if (limite && f.size > limite) { estado.textContent = f.name + " passa de " + j.limiteMb + " MB."; return; }
        arquivos.push(f);
      });
      desenharPendentes();
      campo.focus();
    }
    function inserir(texto) {
      var ini = campo.selectionStart == null ? campo.value.length : campo.selectionStart;
      var fim = campo.selectionEnd == null ? ini : campo.selectionEnd;
      campo.value = campo.value.slice(0, ini) + texto + campo.value.slice(fim);
      campo.focus();
      campo.selectionStart = campo.selectionEnd = ini + texto.length;
      painel.hidden = true;
      trocarBotao();
    }
    m.caixa.addEventListener("click", function (ev) {
      if (!painel.hidden && !painel.contains(ev.target) && !btEmoji.contains(ev.target)) painel.hidden = true;
    });
    painel.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); painel.hidden = true; btEmoji.focus(); }
    });
    arquivoIn.addEventListener("change", function () { juntar(arquivoIn.files); arquivoIn.value = ""; });
    fotoIn.addEventListener("change", function () { juntar(fotoIn.files); fotoIn.value = ""; });
    campo.addEventListener("paste", function (ev) {              // colar print/imagem direto no campo
      var cola = ev.clipboardData && ev.clipboardData.files;
      if (cola && cola.length) { ev.preventDefault(); juntar(cola); }
    });
    m.caixa.addEventListener("dragover", function (ev) { if (!campo.disabled) ev.preventDefault(); });
    m.caixa.addEventListener("drop", function (ev) {
      if (campo.disabled || !ev.dataTransfer || !ev.dataTransfer.files.length) return;
      ev.preventDefault();
      juntar(ev.dataTransfer.files);
    });

    function mandar(extra) {
      var texto = campo.value.trim();
      var lista = arquivos.concat(extra ? [extra] : []);
      if (j.enviando && extra) { arquivos.push(extra); desenharPendentes(); return; }   // vai no próximo envio
      if ((!texto && !lista.length) || campo.disabled || j.enviando) return;
      j.enviando = enviar.disabled = btGravar.disabled = true;
      estado.textContent = lista.length ? "Enviando…" : "";
      var dados = new FormData();
      dados.append("corpo", texto);
      lista.forEach(function (f) { dados.append("arquivo", f, f.name); });
      fetch("/chat/" + encodeURIComponent(id) + "/janela/mensagens", {
        method: "POST", body: dados, credentials: "same-origin", headers: { Accept: "application/json" }
      }).then(json).then(function () {
        campo.value = "";
        campo.style.height = "";
        arquivos = arquivos.filter(function (f) { return lista.indexOf(f) < 0; });   // fica o que chegou depois
        desenharPendentes();
        estado.textContent = "";
        j.ultima = null;                                       // força redesenhar e descer até a nova
        carregar();
      }).catch(function (err) {
        estado.textContent = err.message;
      }).finally(function () {
        j.enviando = enviar.disabled = btGravar.disabled = false;
        trocarBotao();
        if (gravacao.hidden) campo.focus();
      });
    }
    form.addEventListener("submit", function (ev) { ev.preventDefault(); mandar(null); });

    // áudio: grava no navegador (MediaRecorder), como a tela do Chat; Enviar para e manda na hora, a lixeira descarta
    var rec = null;
    function gravar() {
      if (rec || campo.disabled) return;
      var pedido = rec = { pendente: true };
      navigator.mediaDevices.getUserMedia({ audio: true }).then(function (fluxo) {
        if (rec !== pedido || !janelas[id]) { fluxo.getTracks().forEach(function (t) { t.stop(); }); return; }
        var tipo = "";
        for (var i = 0; i < TIPOS_AUDIO.length; i++) {
          if (!MediaRecorder.isTypeSupported || MediaRecorder.isTypeSupported(TIPOS_AUDIO[i])) { tipo = TIPOS_AUDIO[i]; break; }
        }
        var gravador = tipo ? new MediaRecorder(fluxo, { mimeType: tipo }) : new MediaRecorder(fluxo);
        var pedacos = [];
        rec = { gravador: gravador, fluxo: fluxo, inicio: Date.now(), tipo: tipo, pedacos: pedacos, enviar: false };
        gravador.ondataavailable = function (ev) { if (ev.data && ev.data.size) pedacos.push(ev.data); };
        var esta = rec;
        gravador.onstop = function () { terminouGravacao(esta); };
        gravador.start();
        linha.hidden = true;
        gravacao.hidden = false;
        relogio.textContent = "0:00";
        // setTimeout em cadeia (o spa.js limpa os setInterval ao trocar de tela, e o microfone ficaria ligado)
        (function tique() {
          if (rec !== esta) return;
          if (!m.caixa.isConnected) { pararGravacao(false); return; }   // a tela trocou: solta o microfone
          relogio.textContent = tempo(Date.now() - esta.inicio);
          esta.relogio = setTimeout(tique, 500);
        })();
      }).catch(function () {
        if (rec === pedido) rec = null;
        estado.textContent = "Sem acesso ao microfone. Libere o microfone no navegador ou anexe um arquivo de áudio.";
      });
    }
    function pararGravacao(enviarAudio) {
      if (!rec) return;
      if (!rec.gravador) { rec = null; return; }              // ainda pedindo o microfone: desiste
      rec.enviar = enviarAudio;
      clearTimeout(rec.relogio);
      if (rec.gravador.state === "recording") rec.gravador.stop(); else terminouGravacao(rec);
    }
    function terminouGravacao(g) {
      g.fluxo.getTracks().forEach(function (t) { t.stop(); });
      if (rec === g) rec = null;
      gravacao.hidden = true;
      linha.hidden = false;
      if (!g.enviar || !janelas[id]) return;
      var mime = (g.gravador.mimeType || g.tipo || "audio/webm").split(";")[0];
      var ext = mime.indexOf("ogg") >= 0 ? "ogg" : mime.indexOf("mp4") >= 0 ? "m4a" : "webm";
      var nomeArq = "audio-" + new Date().toISOString().slice(0, 19).replace(/[-:T]/g, "") + "." + ext;
      var audio = new File(g.pedacos, nomeArq, { type: mime });
      if (!audio.size) { estado.textContent = "Nada foi gravado."; return; }
      mandar(audio);
    }
    j.pararGravacao = function () { pararGravacao(false); };
    campo.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); form.requestSubmit(); }
      else if (ev.key === "Escape") { ev.preventDefault(); fechar(id); }
    });
    campo.addEventListener("input", function () {
      campo.style.height = "";
      campo.style.height = Math.min(campo.scrollHeight, 120) + "px";
      campo.style.overflowY = campo.scrollHeight > 120 ? "auto" : "hidden";
      trocarBotao();
    });
    trocarBotao();

    limitar(id);
    gravarEstado();
    if (j.min) nome.textContent = j.nome || "Conversa";   // minimizada: só carrega (e marca lida) ao abrir
    else carregar();
    if (!j.min && !opcoes.semFoco) campo.focus();
  }

  // ------------------------------------------------------------------ nova mensagem ("Para:")
  function nova(opcoes) {
    opcoes = opcoes || {};
    if (janelas[NOVA]) {
      dock.insertBefore(janelas[NOVA].el, dock.firstChild);
      minimizar(NOVA, false);
      janelas[NOVA].el.querySelector("input").focus();
      return;
    }
    var m = moldura(NOVA, "Nova mensagem");
    var titulo = el("span", "o-chat-janela-ident");
    titulo.append(icone("lapis"), el("strong", "o-chat-janela-nome", "Nova mensagem"));
    var acoes = el("span", "o-chat-janela-acoes");
    acoes.append(botao("fechar", "Fechar", function () { fechar(NOVA); }));
    m.topo.append(titulo, acoes);

    var para = el("label", "o-chat-janela-para");
    para.appendChild(el("span", "", "Para:"));
    var campo = el("input");
    campo.type = "search";
    campo.placeholder = "Iniciar uma conversa";
    campo.maxLength = 80;
    campo.autocomplete = "off";
    campo.setAttribute("aria-label", "Para quem");
    para.appendChild(campo);
    var lista = el("ul", "o-chat-janela-pessoas");
    lista.setAttribute("aria-label", "Pessoas");
    var aviso = el("p", "o-chat-janela-aviso");
    aviso.setAttribute("role", "status");
    var corpo = el("div", "o-chat-janela-corpo");
    corpo.append(para, aviso, lista);
    m.caixa.appendChild(corpo);
    var j = { el: m.caixa, min: !!opcoes.min };
    janelas[NOVA] = j;
    m.caixa.classList.toggle("is-min", j.min);

    var timer, pedido;
    function buscar() {
      if (pedido) pedido.abort();
      var este = pedido = new AbortController();
      fetch("/chat/pessoas?" + new URLSearchParams({ q: campo.value }).toString(), {
        credentials: "same-origin", cache: "no-store", signal: este.signal, headers: { Accept: "application/json" }
      }).then(json).then(function (d) {
        if (este !== pedido || !janelas[NOVA]) return;
        aviso.textContent = d.pessoas.length ? "" : "Ninguém encontrado.";
        lista.replaceChildren.apply(lista, d.pessoas.map(function (p) {
          var li = el("li"), b = el("button", "o-chat-janela-pessoa");
          b.type = "button";
          var av = el("span", "o-chat-msg-avatar", (p.nome || "?").charAt(0).toLocaleUpperCase());
          av.setAttribute("aria-hidden", "true");
          var st = el("span", "o-chat-janela-status " + (p.online ? "is-online" : "is-offline"));
          st.title = p.online ? "Online" : "Offline";
          b.append(av, st, el("span", "", p.nome));
          b.addEventListener("click", function () { comecar(p.id, b); });
          li.appendChild(b);
          return li;
        }));
      }).catch(function (err) {
        if (err.name !== "AbortError" && este === pedido) aviso.textContent = err.message;
      });
    }
    function comecar(usuario, b) {
      b.disabled = true;
      var dados = new FormData();
      dados.append("usuario", usuario);
      fetch("/chat/direto/janela", {
        method: "POST", body: dados, credentials: "same-origin", headers: { Accept: "application/json" }
      }).then(json).then(function (d) {
        abrir(d.id, { daNova: true });
      }).catch(function (err) {
        aviso.textContent = err.message;
        b.disabled = false;
      });
    }
    campo.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(buscar, 200); });
    campo.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { ev.preventDefault(); fechar(NOVA); }
      else if (ev.key === "Enter") {
        ev.preventDefault();
        var primeiro = lista.querySelector("button:not(:disabled)");
        if (primeiro) primeiro.click();
      }
    });
    limitar(NOVA);
    gravarEstado();
    buscar();
    if (!j.min && !opcoes.semFoco) campo.focus();
  }

  window.mooduoChat = { abrir: abrir, nova: nova };

  lerEstado().reverse().forEach(function (j) {               // a ordem gravada é da direita para a esquerda
    if (j.id === NOVA) nova({ min: j.min, semFoco: true });
    else if (/^[0-9a-f-]{36}$/i.test(j.id)) abrir(j.id, { min: j.min, semFoco: true, nome: j.nome });
  });

  setInterval(function () {
    if (document.hidden) return;
    Object.keys(janelas).forEach(function (id) {
      var j = janelas[id];
      if (id !== NOVA && !j.min && j.carregar) j.carregar();
    });
  }, INTERVALO);
})();
