/* Salão em PDV: grade de mesas e comandas, painel lateral (sem recarregar a página) e o modal "Fechar conta".
   As regras ficam no servidor (conta, comanda e caixa de sempre); aqui só se troca o pedaço da tela.
   Atualiza quando o servidor avisa que algo mudou (mesmo aviso da tela da cozinha) e, de reserva, a cada 30 s.
   Teclado: setas passam de mesa em mesa, Enter mostra a mesa no painel, Esc fecha o painel ou volta às comandas. */
(function () {
  var raiz = document.getElementById("salao-pdv");
  if (!raiz) return;
  var corpo = document.getElementById("salao-painel-corpo");
  var modal = document.getElementById("salao-modal");
  var modalCorpo = document.getElementById("salao-modal-corpo");
  var btnDividir = document.getElementById("salao-dividir");
  var btnCheia = document.getElementById("salao-tela-cheia");
  var sel = null, aba = "pedidos", mudouNoModal = false, gradePendente = false, tentativas = 0, wsAberto = false;

  function $$(s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); }
  function cards() { return $$(".salao-card", raiz).filter(function (b) { return b.offsetParent !== null; }); }
  function moeda(v) { return "R$ " + v.toFixed(2).replace(".", ",").replace(/\B(?=(\d{3})+(?!\d))/g, "."); }
  function num(t) {
    var s = String(t || "").replace(/R\$|\s/g, "");
    if (s.indexOf(",") >= 0) s = s.replace(/\./g, "").replace(",", ".");
    var v = parseFloat(s); return isNaN(v) ? 0 : v;
  }
  function chave() {
    return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : Date.now() + "-" + Math.random().toString(16).slice(2);
  }
  function pedir(url, opcoes) {
    opcoes = opcoes || {};
    opcoes.credentials = "same-origin";
    opcoes.headers = Object.assign({ "X-Requested-With": "fetch" }, opcoes.headers || {});
    return fetch(url, opcoes).then(function (r) {
      if (r.redirected && /\/login/.test(r.url)) { location.href = r.url; throw new Error("login"); }
      return r.text();
    });
  }

  // ------------------------------------------------------------ seleção e painel
  function marcar() {
    $$(".salao-card", raiz).forEach(function (b) {
      var ok = sel && ((sel.mesa && b.dataset.mesa === sel.mesa) || (!sel.mesa && sel.comanda && b.dataset.comanda === sel.comanda && !b.dataset.mesa));
      b.classList.toggle("is-sel", !!ok);
      b.setAttribute("aria-pressed", ok ? "true" : "false");
      if (ok && btnDividir) btnDividir.disabled = !b.dataset.comanda;
    });
  }

  function urlPainel() {
    if (!sel) return "/restaurante/mapa/painel";
    return "/restaurante/mapa/painel?" + (sel.mesa ? "mesa=" + sel.mesa : "comanda=" + sel.comanda);
  }

  function mostrarPainel(html) {
    corpo.innerHTML = html;
    ligarPainel();
    var cab = corpo.querySelector("[data-painel-comanda]");
    if (sel) sel.comandaAberta = cab ? cab.getAttribute("data-painel-comanda") : null;
    if (btnDividir) btnDividir.disabled = !(sel && sel.comandaAberta && corpo.querySelector("[data-salao-fechar]"));
  }

  function carregarPainel() { return pedir(urlPainel()).then(mostrarPainel).catch(function () {}); }

  function selecionar(b) {
    sel = { mesa: b.dataset.mesa || null, comanda: b.dataset.mesa ? null : (b.dataset.comanda || null) };
    marcar();
    raiz.classList.add("salao-aberto");
    corpo.setAttribute("aria-busy", "true");
    carregarPainel().then(function () { corpo.removeAttribute("aria-busy"); });
  }

  function aplicarAba() {
    $$(".salao-aba", corpo).forEach(function (t) { t.setAttribute("aria-selected", t.dataset.aba === aba ? "true" : "false"); });
    $$("[data-painel-aba]", corpo).forEach(function (s) { s.hidden = s.getAttribute("data-painel-aba") !== aba; });
  }

  function ligarPainel() {
    aplicarAba();
    $$(".salao-aba", corpo).forEach(function (t) { t.addEventListener("click", function () { aba = t.dataset.aba; aplicarAba(); }); });
    $$("[data-salao-fechar]", corpo).forEach(function (b) {
      b.addEventListener("click", function () { abrirModal(b.getAttribute("data-salao-fechar"), 0); });
    });
    $$("[data-salao-post]", corpo).forEach(function (b) {
      b.addEventListener("click", function () {
        b.disabled = true;
        pedir(b.getAttribute("data-salao-post"), { method: "POST" }).then(function (html) { mostrarPainel(html); atualizarGrade(); });
      });
    });
  }

  raiz.addEventListener("click", function (ev) {
    var b = ev.target.closest(".salao-card");
    if (b && raiz.contains(b)) { ev.preventDefault(); selecionar(b); return; }
    if (ev.target.closest("[data-gaveta-fechar]")) raiz.classList.remove("salao-aberto");
  });

  // ------------------------------------------------------------ modal "Fechar conta"
  function abrirModal(rid, dividir) {
    if (!rid) return;
    modalCorpo.innerHTML = '<div class="o-modal-body"><p class="o-muted">Carregando a conta…</p></div>';
    if (!modal.open) modal.showModal();
    pedir("/restaurante/mapa/comanda/" + rid + "/fechar" + (dividir ? "?dividir=" + dividir : "")).then(function (html) {
      mostrarModal(html);
      if (dividir) { var s = document.getElementById("salao-dividir-sec"); if (s) s.scrollIntoView({ block: "start" }); }
    });
  }

  function mostrarModal(html) { modalCorpo.innerHTML = html; ligarModal(); }

  function ligarModal() {
    $$("[data-chave]", modalCorpo).forEach(function (i) { i.value = chave(); });
    $$("[data-modal-fechar]", modalCorpo).forEach(function (b) { b.addEventListener("click", function () { modal.close(); }); });
    $$("form[data-salao-form]", modalCorpo).forEach(function (f) {
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var msg = f.getAttribute("data-confirmar");
        if (msg && !window.confirm(msg)) return;
        $$("button", f).forEach(function (b) { b.disabled = true; });
        mudouNoModal = true;
        pedir(f.action, { method: "POST", body: new FormData(f) }).then(mostrarModal);
      });
    });
    $$("form[data-salao-get]", modalCorpo).forEach(function (f) {
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        pedir(f.action + "?" + new URLSearchParams(new FormData(f)).toString()).then(function (html) {
          mostrarModal(html);
          var s = document.getElementById("salao-dividir-sec"); if (s) s.scrollIntoView({ block: "start" });
        });
      });
    });
    var pagar = modalCorpo.querySelector("form[data-pagar]");
    if (pagar) {
      var valor = pagar.querySelector("[data-valor]"), rec = pagar.querySelector("[data-recebido]"), troco = pagar.querySelector("[data-troco]");
      var conta = function () {
        var dinheiro = (pagar.querySelector("input[name=forma]:checked") || {}).value === "dinheiro";
        $$("[data-so-dinheiro]", pagar).forEach(function (el) { el.hidden = !dinheiro; });
        var t = rec.value ? Math.max(num(rec.value) - num(valor.value), 0) : 0;
        troco.textContent = moeda(t);
      };
      pagar.addEventListener("change", conta);
      pagar.addEventListener("input", conta);
      conta();
      var primeiro = pagar.querySelector("input[name=forma]:checked");
      if (primeiro) primeiro.focus();
    }
  }

  modal.addEventListener("close", function () {
    modalCorpo.innerHTML = "";
    if (mudouNoModal || gradePendente) { mudouNoModal = false; atualizarGrade(true); }
  });

  // ------------------------------------------------------------ rodapé: exibir, dividir e tela cheia
  function lembrar(id, classe) {
    var el = document.getElementById(id);
    if (!el) return;
    var k = "mooduo.salao." + id;
    try { if (localStorage.getItem(k) === "0") el.checked = false; } catch (e) { /* sem armazenamento */ }
    var aplicar = function () { raiz.classList.toggle(classe, !el.checked); try { localStorage.setItem(k, el.checked ? "1" : "0"); } catch (e) { /* */ } };
    el.addEventListener("change", aplicar);
    aplicar();
  }
  lembrar("salao-ver-comandas", "sem-comandas");
  lembrar("salao-ver-mesas", "sem-mesas");

  if (btnDividir) btnDividir.addEventListener("click", function () { if (sel && sel.comandaAberta) abrirModal(sel.comandaAberta, 2); });
  if (btnCheia) {
    if (!document.documentElement.requestFullscreen) btnCheia.hidden = true;
    btnCheia.addEventListener("click", function () {
      if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(function () {});
    });
    document.addEventListener("fullscreenchange", function () {
      btnCheia.textContent = document.fullscreenElement ? "Sair da tela cheia" : "Tela cheia";
      raiz.classList.toggle("is-tela-cheia", !!document.fullscreenElement);
    });
  }

  // ------------------------------------------------------------ atualização dos status
  var espera = null;
  function atualizarGrade(agora) {
    if (modal.open && !agora) { gradePendente = true; return; }
    clearTimeout(espera);
    espera = setTimeout(function () {
      gradePendente = false;
      pedir("/restaurante/mapa").then(function (html) {
        var novo = new DOMParser().parseFromString(html, "text/html").getElementById("salao-mapa");
        var atual = document.getElementById("salao-mapa");
        if (!novo || !atual) return;
        var foco = document.activeElement && document.activeElement.classList.contains("salao-card")
          ? (document.activeElement.dataset.mesa || document.activeElement.dataset.comanda) : null;
        atual.innerHTML = novo.innerHTML;
        marcar();
        if (foco) { var f = raiz.querySelector('[data-mesa="' + foco + '"], [data-comanda="' + foco + '"]'); if (f) f.focus(); }
        if (!modal.open) carregarPainel();
      }).catch(function () {});
    }, agora ? 0 : 400);
  }

  function conectar() {
    var proto = location.protocol === "https:" ? "wss://" : "ws://";
    var ws = new WebSocket(proto + location.host + "/restaurante/kds/ws");
    ws.onopen = function () { tentativas = 0; wsAberto = true; };
    ws.onmessage = function (m) { if (m.data === "mudou") atualizarGrade(); };
    ws.onclose = function () { wsAberto = false; tentativas += 1; setTimeout(conectar, Math.min(1000 * tentativas, 10000)); };
  }
  conectar();
  setInterval(function () { if (!document.hidden) atualizarGrade(); }, 30000);
  carregarPainel();

  // ------------------------------------------------------------ teclado
  function colunas() {
    var bs = cards();
    if (bs.length < 2) return 1;
    var topo = bs[0].getBoundingClientRect().top, n = 0;
    bs.forEach(function (b) { if (Math.abs(b.getBoundingClientRect().top - topo) < 4) n += 1; });
    return Math.max(1, n);
  }
  function andar(passo) {
    var bs = cards();
    if (!bs.length) return;
    var i = bs.indexOf(document.activeElement);
    bs[Math.max(0, Math.min(bs.length - 1, (i < 0 ? 0 : i + passo)))].focus();
  }
  if (window.RestAtalhos) {
    RestAtalhos.registrar([
      { tecla: "ArrowRight", descricao: "Próxima mesa", curto: "mesas", dica: true, fn: function () { andar(1); } },
      { tecla: "ArrowLeft", descricao: "Mesa anterior", fn: function () { andar(-1); } },
      { tecla: "ArrowDown", descricao: "Mesa abaixo", fn: function () { andar(colunas()); } },
      { tecla: "ArrowUp", descricao: "Mesa acima", fn: function () { andar(-colunas()); } },
      { tecla: "Enter", descricao: "Mostrar a mesa no painel", curto: "abrir", dica: true, fn: function () {
          var a = document.activeElement; if (a && a.classList.contains("salao-card")) selecionar(a); } },
      { tecla: "f", descricao: "Fechar a conta da mesa escolhida", fn: function () { if (sel && sel.comandaAberta) abrirModal(sel.comandaAberta, 0); } },
      { tecla: "t", descricao: "Ir para a tela da cozinha", fn: function () { location.href = "/restaurante/kds"; } },
      { tecla: "Escape", descricao: "Fechar o painel ou voltar às comandas", curto: "voltar", dica: true, fn: function () {
          if (modal.open) return;
          if (raiz.classList.contains("salao-aberto") && window.matchMedia("(max-width: 1100px)").matches) { raiz.classList.remove("salao-aberto"); return; }
          location.href = "/restaurante"; } },
    ]);
  }
  var primeiro = cards()[0];
  if (primeiro) primeiro.focus({ preventScroll: true });
})();
