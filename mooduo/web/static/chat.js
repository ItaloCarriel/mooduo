// App Chat, padrão mensageiro: campo que cresce com o texto, Enter envia (Shift+Enter quebra a linha),
// nomes dos anexos escolhidos e a conversa aberta já na última mensagem.
(function () {
  "use strict";
  var rolagem = document.querySelector("[data-ch-rolagem]");
  if (rolagem && !location.hash) rolagem.scrollTop = rolagem.scrollHeight;
  if (rolagem && location.hash === "#fim") rolagem.scrollTop = rolagem.scrollHeight;

  var campo = document.querySelector("[data-ch-campo]");
  if (campo) {
    var crescer = function () {
      campo.style.height = "auto";
      campo.style.height = Math.min(campo.scrollHeight, 132) + "px";
    };
    campo.addEventListener("input", crescer);
    crescer();
    campo.addEventListener("keydown", function (ev) {
      if (ev.key !== "Enter" || ev.shiftKey || ev.isComposing) return;
      ev.preventDefault();
      var form = campo.form;
      if (form) { if (form.requestSubmit) form.requestSubmit(); else form.submit(); }
    });
  }

  var arquivos = document.querySelector("[data-ch-arquivos]");
  var nomes = document.querySelector("[data-ch-anexos-nomes]");
  if (arquivos && nomes) {
    arquivos.addEventListener("change", function () {
      var lista = Array.prototype.map.call(arquivos.files || [], function (f) { return f.name; });
      nomes.textContent = lista.length ? "Anexado: " + lista.join(", ") : "";
    });
  }

  // menu de opções e painel de emoji fecham ao clicar fora
  document.addEventListener("click", function (ev) {
    Array.prototype.forEach.call(document.querySelectorAll(".ch-menu[open], .ch-emojis[open]"), function (d) {
      if (!d.contains(ev.target)) d.removeAttribute("open");
    });
  });

  // Ações da mensagem: escondidas no menu do balão; tocar no balão abre/fecha, tocar fora fecha.
  var menus = document.querySelectorAll(".ch-msg-menu");
  function fecharMenus(exceto) {
    Array.prototype.forEach.call(menus, function (d) {
      if (d !== exceto) { d.removeAttribute("open"); d.classList.remove("ch-abre-cima"); }
    });
  }
  function ajustarDirecao(menu) {
    var lista = menu.querySelector(".ch-msg-menu-lista");
    if (!lista || !rolagem) return;
    menu.classList.remove("ch-abre-cima");
    if (lista.getBoundingClientRect().bottom > rolagem.getBoundingClientRect().bottom) {
      menu.classList.add("ch-abre-cima");
    }
  }
  Array.prototype.forEach.call(menus, function (menu) {
    menu.addEventListener("toggle", function () {
      if (menu.open) { fecharMenus(menu); ajustarDirecao(menu); }
    });
  });
  document.addEventListener("click", function (ev) {
    var balao = ev.target.closest ? ev.target.closest(".ch-balao") : null;
    if (balao && !ev.target.closest("a, button, summary, input, textarea, label, video, audio, details")) {
      var col = balao.closest(".ch-balao-col");
      var menu = col && col.querySelector(".ch-msg-menu");
      if (menu) {
        if (menu.open) menu.removeAttribute("open");
        else { fecharMenus(menu); menu.setAttribute("open", ""); ajustarDirecao(menu); }
        return;
      }
    }
    if (!ev.target.closest || !ev.target.closest(".ch-msg-menu")) fecharMenus(null);
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") fecharMenus(null);
  });
})();

// App Chat: gravar áudio no navegador (MediaRecorder) e mandar junto com a mensagem.
// Sem MediaRecorder ou sem microfone (ou fora de HTTPS), o botão some e fica o aviso para anexar um arquivo de áudio.
(function () {
  "use strict";
  var form = document.querySelector("form[data-ch-composer]");
  if (!form || form.dataset.chPronto) return;
  form.dataset.chPronto = "1";
  var botao = form.querySelector("[data-ch-gravar]");
  var estado = form.querySelector("[data-ch-estado]");
  var campo = form.querySelector("input[data-ch-audio]");
  var aviso = form.querySelector("[data-ch-sem-gravador]");
  if (!botao || !estado || !campo) return;

  var pode = !!(window.MediaRecorder && navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
                window.DataTransfer && window.isSecureContext);
  if (!pode) { if (aviso) aviso.hidden = false; return; }
  botao.hidden = false;

  var TIPOS = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
  var atual = null;            // a gravação em andamento: {gravador, fluxo, inicio, relogio}
  var enviarAoParar = false;

  function tempo(ms) {
    var s = Math.round(ms / 1000);
    return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2);
  }
  function limpar() {
    campo.value = "";
    try { campo.files = new DataTransfer().files; } catch (e) { /* navegador antigo: o value vazio basta */ }
    estado.textContent = "";
    var x = form.querySelector("[data-ch-descartar]");
    if (x) x.remove();
  }
  function soltar(g) {                                 // para o relógio e solta o microfone desta gravação
    if (g.relogio) { clearTimeout(g.relogio); g.relogio = null; }
    g.fluxo.getTracks().forEach(function (t) { t.stop(); });
  }
  function gravando() { return !!(atual && atual.gravador && atual.gravador.state === "recording"); }
  function escolherTipo() {
    for (var i = 0; i < TIPOS.length; i++) {
      if (!MediaRecorder.isTypeSupported || MediaRecorder.isTypeSupported(TIPOS[i])) return TIPOS[i];
    }
    return "";
  }
  function enviar() {
    enviarAoParar = false;
    if (form.requestSubmit) form.requestSubmit(); else form.submit();
  }

  // relógio da gravação; se a tela trocou (navegação interna), para a gravação e solta o microfone
  function tique(g) {
    g.relogio = null;
    if (!botao.isConnected) { if (g.gravador.state === "recording") g.gravador.stop(); soltar(g); return; }
    estado.textContent = "Gravando… " + tempo(Date.now() - g.inicio);
    g.relogio = setTimeout(function () { tique(g); }, 500);
  }

  function terminou(g, pedacos, tipo) {
    soltar(g);
    if (atual === g) atual = null;
    botao.classList.remove("ch-gravando-ativo");
    botao.title = "Gravar áudio"; botao.setAttribute("aria-label", "Gravar áudio");
    var mime = (g.gravador.mimeType || tipo || "audio/webm").split(";")[0];
    var ext = mime.indexOf("ogg") >= 0 ? "ogg" : mime.indexOf("mp4") >= 0 ? "m4a" : "webm";
    var nome = "audio-" + new Date().toISOString().slice(0, 19).replace(/[-:T]/g, "") + "." + ext;
    var arquivo = new File(pedacos, nome, { type: mime });
    if (!arquivo.size) {
      estado.textContent = "Nada foi gravado.";
      if (enviarAoParar) enviar();                 // o texto (se houver) segue mesmo sem o áudio
      return;
    }
    var dt = new DataTransfer();
    dt.items.add(arquivo);
    campo.files = dt.files;
    estado.textContent = "Áudio gravado (" + tempo(Date.now() - g.inicio) + "): vai junto ao enviar.";
    var x = document.createElement("button");
    x.type = "button";
    x.className = "o-btn o-btn-link";
    x.textContent = "Descartar áudio";
    x.setAttribute("data-ch-descartar", "");
    x.addEventListener("click", limpar);
    estado.after(x);
    if (enviarAoParar) enviar();                   // Enviar no meio da gravação: o áudio vai junto
  }

  botao.addEventListener("click", function () {
    if (gravando()) { atual.gravador.stop(); return; }
    if (atual) return;                               // ainda pedindo o microfone
    limpar();
    var pedido = { pendente: true };
    atual = pedido;
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (fluxo) {
      var tipo = escolherTipo();
      var gravador = tipo ? new MediaRecorder(fluxo, { mimeType: tipo }) : new MediaRecorder(fluxo);
      var g = { gravador: gravador, fluxo: fluxo, inicio: Date.now(), relogio: null };
      var pedacos = [];
      atual = g;
      gravador.ondataavailable = function (ev) { if (ev.data && ev.data.size) pedacos.push(ev.data); };
      gravador.onstop = function () { terminou(g, pedacos, tipo); };
      gravador.start();
      botao.classList.add("ch-gravando-ativo");
      botao.title = "Parar gravação"; botao.setAttribute("aria-label", "Parar gravação");
      estado.textContent = "Gravando… 0:00";
      g.relogio = setTimeout(function () { tique(g); }, 500);
    }).catch(function () {
      if (atual === pedido) atual = null;
      estado.textContent = "Sem acesso ao microfone. Libere o microfone no navegador ou anexe um arquivo de áudio.";
    });
  });

  // Enviar com a gravação ainda rodando: para, anexa e só então envia (senão o áudio se perderia). Na fase de captura,
  // antes do mooduo.js pôr o botão em "Enviando…", para o botão não ficar travado.
  form.addEventListener("submit", function (ev) {
    if (!gravando()) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    enviarAoParar = true;
    atual.gravador.stop();
  }, true);

  // sair da página no meio da gravação: solta o microfone
  window.addEventListener("pagehide", function () {
    if (gravando()) { var g = atual; g.gravador.onstop = null; g.gravador.stop(); soltar(g); atual = null; }
  });
})();

// Emoji no campo de envio: insere no cursor do texto.
(function () {
  "use strict";
  var campo = document.querySelector("[data-ch-campo]");
  var botoes = document.querySelectorAll("[data-ch-emoji]");
  if (!campo || !botoes.length) return;
  Array.prototype.forEach.call(botoes, function (b) {
    b.addEventListener("click", function () {
      if (campo.disabled) return;
      var e = b.getAttribute("data-ch-emoji");
      var ini = campo.selectionStart == null ? campo.value.length : campo.selectionStart;
      var fim = campo.selectionEnd == null ? ini : campo.selectionEnd;
      var novo = campo.value.slice(0, ini) + e + campo.value.slice(fim);
      if (campo.maxLength >= 0 && novo.length > campo.maxLength) return;
      campo.value = novo;
      campo.dispatchEvent(new Event("input", { bubbles: true }));
      campo.focus();
      campo.selectionStart = campo.selectionEnd = ini + e.length;
      var painel = b.closest("details");
      if (painel) painel.removeAttribute("open");
    });
  });
})();

// Copiar o texto da mensagem (a área de transferência do navegador; sem ela, o botão só avisa).
(function () {
  "use strict";
  Array.prototype.forEach.call(document.querySelectorAll("[data-ch-copiar]"), function (b) {
    b.addEventListener("click", function (ev) {
      ev.preventDefault();
      var texto = b.getAttribute("data-ch-copiar") || "";
      var original = b.textContent;
      var marcar = function (t) { b.textContent = t; setTimeout(function () { b.textContent = original; }, 1500); };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(texto).then(function () { marcar("Copiado"); }, function () { marcar("Não copiou"); });
      } else {
        marcar("Não copiou");
      }
    });
  });
})();

// Presença: avisa o servidor a cada minuto e acende o ponto verde de quem está online.
(function () {
  "use strict";
  var pontos = document.querySelectorAll("[data-ch-online]");
  if (!pontos.length || !window.fetch) return;
  function atualizar() {
    fetch("/chat/presenca", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (dados) {
        if (!dados || !dados.online) return;
        Array.prototype.forEach.call(document.querySelectorAll("[data-ch-online]"), function (p) {
          var on = dados.online.indexOf(p.getAttribute("data-ch-online")) >= 0;
          p.classList.toggle("ch-online", on);
          p.setAttribute("title", on ? "Online" : "Offline");
        });
      })
      .catch(function () { /* sem rede: tenta de novo no próximo ciclo */ });
  }
  setInterval(atualizar, 60000);
})();

// A busca e os filtros locais operam apenas sobre conversas já autorizadas pelo servidor.
(function () {
  "use strict";
  var input = document.querySelector("[data-ch-lista-busca]");
  var filtros = document.querySelector("[data-ch-lista-filtros]");
  var vazio = document.querySelector("[data-ch-lista-vazia]");
  if (!input || !filtros || !vazio) return;
  var grupos = Array.from(document.querySelectorAll("[data-ch-grupo]"));
  var botoes = Array.from(filtros.querySelectorAll("[data-ch-filtro]"));
  var filtro = "tudo";
  function limpar(t) {
    return (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase("pt-BR").trim();
  }
  function aplicar() {
    var termo = limpar(input.value);
    var total = 0, naoLidas = 0;
    if (botoes.some(function (b) { return b.dataset.chFiltro === filtro && b.hidden; })) {
      filtro = "tudo";
      botoes.forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.chFiltro === filtro)); });
    }
    grupos.forEach(function (grupo) {
      var n = 0;
      Array.from(grupo.children).forEach(function (li) {
        var conversa = li.querySelector(".ch-conversa");
        if (!conversa) { li.hidden = !!termo || filtro !== "tudo"; return; }
        var nome = conversa.querySelector(".ch-nome");
        var previa = conversa.querySelector(".ch-previa");
        var encontrou = !termo || limpar(nome ? nome.textContent : "").includes(termo) ||
          limpar(previa ? previa.textContent : "").includes(termo);
        var naoLida = conversa.querySelector(".ch-nao-lidas");
        if (encontrou && naoLida) naoLidas++;
        var selecionada = filtro === "tudo" || (filtro === "canais" && grupo.dataset.chGrupo === "canais") ||
          (filtro === "nao-lidas" && naoLida) ||
          (filtro === "favoritas" && conversa.dataset && conversa.dataset.chFavorita === "1");
        li.hidden = !(encontrou && selecionada);
        if (!li.hidden) n++;
      });
      var ocultar = n === 0 && (!!termo || filtro !== "tudo");
      grupo.hidden = ocultar;
      if (grupo.previousElementSibling && grupo.previousElementSibling.tagName === "H2") {
        grupo.previousElementSibling.hidden = ocultar;
      }
      total += n;
    });
    vazio.hidden = total > 0 || (!termo && filtro === "tudo");
    botoes.forEach(function (b) {
      if (b.dataset.chFiltro === "nao-lidas") {
        b.textContent = naoLidas ? "Não lidas (" + naoLidas + ")" : "Não lidas";
        b.title = "Conversas com mensagens ainda não exibidas ao operador (lista carregada)";
      }
    });
  }
  botoes.forEach(function (b) {
    b.addEventListener("click", function () {
      filtro = b.dataset.chFiltro;
      botoes.forEach(function (outro) { outro.setAttribute("aria-pressed", String(outro === b)); });
      aplicar();
    });
  });
  filtros.hidden = false;
  input.addEventListener("input", aplicar);
  aplicar();
})();
