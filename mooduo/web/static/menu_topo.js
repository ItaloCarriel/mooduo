// Mooduo — menu do topo do app: os itens que não cabem na barra vão para "Mais ▾", como no Odoo 17/19.
// Só acima de 900 px (abaixo disso o botão "Menu" abre a gaveta com tudo). Conta pela largura real da barra:
// a área da direita (sincronização, empresa, usuário) nunca é coberta e a página nunca rola para o lado.
// Roda de novo a cada troca de tela da navegação interna (spa.js, REINICIAR), porque a barra vem nova.
(function () {
  "use strict";
  var navbar = document.querySelector(".o-navbar");
  var nav = navbar && navbar.querySelector("nav.o-menu-sections");
  if (window.__moMenuTopo) { window.__moMenuTopo.disconnect(); window.__moMenuTopo = null; }   // barra da tela anterior

  // Página rolada: .is-scrolled no body (o CSS da home dá fundo translúcido à barra). Ouvinte passivo; o spa.js
  // solta os ouvintes do window a cada troca de tela e roda este arquivo de novo, então não acumula.
  var ROLOU = 8, rolada = null;
  function marcarRolagem() {
    var agora = (window.scrollY || window.pageYOffset || 0) > ROLOU;
    if (agora !== rolada) { rolada = agora; document.body.classList.toggle("is-scrolled", agora); }
  }
  marcarRolagem();
  window.addEventListener("scroll", marcarRolagem, { passive: true });
  document.addEventListener("mooduo:tela", marcarRolagem);   // o spa.js só leva a página ao topo depois de rodar este arquivo

  function ligarMensagens() {
    var janela = document.querySelector("[data-chat-recentes]");
    if (!janela) return;
    var resumo = janela.querySelector("summary"), lista = janela.querySelector("[data-chat-lista]");
    var busca = janela.querySelector("[data-chat-busca]"), aviso = janela.querySelector("[data-chat-aviso]");
    var filtros = Array.from(janela.querySelectorAll("[data-chat-tipo]"));
    var pendente, timer, tipo = "tudo";
    var formato = new Intl.DateTimeFormat(document.documentElement.lang || "pt-BR", { day: "numeric", month: "short" });
    function texto(tag, classe, valor) {
      var el = document.createElement(tag);
      el.className = classe;
      el.textContent = valor;
      return el;
    }
    function conversa(c) {
      var li = document.createElement("li"), a = document.createElement("a");
      a.className = "o-chat-recente" + (c.nao_lidas ? " tem-nao-lidas" : "");
      a.href = (c.externo === "whatsapp" ? "/chat/whatsapp/" : (c.externo === "site" ? "/chat/site/" : "/chat/")) + encodeURIComponent(c.id);
      a.setAttribute("data-spa", "off");
      if (!c.externo) a.setAttribute("data-chat-janela", c.id);   // conversa interna: abre a janela
      var avatar = texto("span", "o-chat-recente-avatar", c.externo === "whatsapp" ? "W" : (c.tipo === "canal" ? "#" : c.nome.charAt(0).toLocaleUpperCase()));
      avatar.setAttribute("aria-hidden", "true");
      var dados = texto("span", "o-chat-recente-dados", "");
      dados.append(texto("strong", "o-chat-recente-nome", c.externo === "whatsapp" ? c.nome + " · WhatsApp" : (c.externo === "site" ? c.nome + " · Site" : c.nome)),
        texto("small", "o-chat-recente-previa", c.previa || (c.tipo === "canal" ? "Canal" : "Conversa individual")));
      var fim = texto("span", "o-chat-recente-fim", "");
      if (c.quando) {
        var data = new Date(c.quando);
        if (!Number.isNaN(data.valueOf())) {
          var time = texto("time", "", formato.format(data)); time.dateTime = c.quando; fim.appendChild(time);
        }
      }
      if (c.nao_lidas) {
        var badge = texto("span", "o-badge o-badge-ok", String(c.nao_lidas));
        badge.setAttribute("aria-label", c.nao_lidas + (c.nao_lidas === 1 ? " mensagem não lida" : " mensagens não lidas"));
        fim.appendChild(badge);
      }
      a.append(avatar, dados, fim);
      li.appendChild(a);
      return li;
    }
    function carregar() {
      clearTimeout(timer);
      if (pendente) pendente.abort();
      if (!janela.open) return;
      var pedido = new AbortController();
      pendente = pedido;
      lista.replaceChildren();
      aviso.textContent = "Carregando conversas…";
      lista.setAttribute("aria-busy", "true");
      var params = new URLSearchParams({ tipo: tipo, q: busca.value });
      fetch("/chat/recentes?" + params.toString(), {
        credentials: "same-origin", cache: "no-store", signal: pedido.signal,
        headers: { Accept: "application/json" }
      }).then(function (r) {
        if (!r.ok || !r.headers.get("content-type") || !r.headers.get("content-type").includes("application/json")) {
          throw new Error("Sem acesso às conversas");
        }
        return r.json();
      }).then(function (dados) {
        if (pendente !== pedido || pedido.signal.aborted || !janela.open || !janela.isConnected) return;
        lista.replaceChildren.apply(lista, dados.conversas.map(conversa));
        aviso.textContent = dados.conversas.length ? "" : "Nenhuma conversa encontrada.";
      }).catch(function (err) {
        if (pendente === pedido && err.name !== "AbortError" && janela.open && janela.isConnected) {
          aviso.textContent = "Não foi possível carregar. Abra o Chat ou tente de novo.";
        }
      }).finally(function () {
        if (pendente === pedido) lista.removeAttribute("aria-busy");
      });
    }
    filtros.forEach(function (botao) {
      botao.addEventListener("click", function () {
        tipo = botao.getAttribute("data-chat-tipo");
        filtros.forEach(function (outro) { outro.setAttribute("aria-pressed", String(outro === botao)); });
        carregar();
      });
    });
    busca.addEventListener("input", function () {
      clearTimeout(timer);
      if (pendente) pendente.abort();
      timer = setTimeout(carregar, 200);
    });
    janela.addEventListener("toggle", function () {
      if (janela.open) carregar();
      else {
        clearTimeout(timer);
        if (pendente) pendente.abort();
        lista.replaceChildren();
        aviso.textContent = "";
      }
    });
    // Conversa interna e "Nova mensagem" abrem a janela flutuante (chat_janelas.js), como no Odoo; Ctrl/⌘/botão do
    // meio seguem o link e abrem o app Chat. WhatsApp e "Abrir o Chat" continuam indo para o app.
    janela.addEventListener("click", function (ev) {
      var link = ev.target.closest("a[data-chat-janela], a[data-chat-nova]");
      if (!link || !window.mooduoChat || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
      ev.preventDefault();
      janela.open = false;
      if (link.hasAttribute("data-chat-nova")) window.mooduoChat.nova();
      else window.mooduoChat.abrir(link.getAttribute("data-chat-janela"));
    });
    janela.addEventListener("keydown", function (ev) {
      if (ev.key !== "Escape" || !janela.open) return;
      ev.preventDefault(); ev.stopPropagation(); janela.open = false; resumo.focus();
    });
    if (location.pathname === "/chat" && location.hash === "#ch-direto-pessoa") {
      var alvo = document.getElementById("ch-direto-pessoa");
      if (alvo) alvo.focus();
    }
  }
  ligarMensagens();

  if (!nav) return;

  var FOLGA = 16;                                           // espaço mínimo entre o último item e a sincronização
  var gaveta = window.matchMedia ? window.matchMedia("(max-width: 900px)") : null;
  var CHEV = '<svg class="o-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

  // O botão "Mais" nasce aqui (não precisa de markup no base.html).
  var mais = document.createElement("details");
  mais.className = "o-dropdown o-menu-drop o-menu-mais";
  mais.hidden = true;
  mais.innerHTML = '<summary aria-haspopup="menu" aria-expanded="false" aria-controls="o-menu-mais-lista">Mais ' + CHEV + "</summary>" +
    '<div class="o-dropdown-menu" id="o-menu-mais-lista" role="menu" aria-label="Mais itens do menu"></div>';
  nav.appendChild(mais);
  var resumo = mais.firstElementChild, lista = mais.lastElementChild;
  var itens = [].filter.call(nav.children, function (c) { return c !== mais; });
  var largura = [], larguraMais = 0, quadro = 0;          // larguras medidas com todos os itens à mostra

  function medir() {                                        // larguras com todos os itens à mostra
    itens.forEach(function (c) { c.removeAttribute("data-no-mais"); });
    mais.hidden = false;
    largura = itens.map(function (c) { return c.getBoundingClientRect().width; });
    larguraMais = mais.getBoundingClientRect().width;
    mais.hidden = true;
  }

  function livre() {                                        // largura da barra menos tudo o que não é o menu
    var cs = getComputedStyle(navbar), gap = parseFloat(cs.columnGap) || 0;
    var w = navbar.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    [].forEach.call(navbar.children, function (c) {
      if (c !== nav && c.getClientRects().length) w -= c.getBoundingClientRect().width + gap;
    });
    return w - FOLGA;
  }

  function copiar(c) {                                      // item do topo -> linhas do "Mais"
    if (c.tagName === "A") {
      var a = c.cloneNode(true);
      a.className = "o-dropdown-item" + (c.classList.contains("active") ? " active" : "");
      a.setAttribute("role", "menuitem");
      if (c.classList.contains("active")) a.setAttribute("aria-current", "page");
      return [a];
    }
    var titulo = c.querySelector("summary"), saida = [];
    var h = document.createElement("div");
    h.className = "o-dropdown-header"; h.setAttribute("role", "presentation");
    h.textContent = titulo ? titulo.textContent.trim() : "";
    saida.push(h);
    [].forEach.call(c.querySelectorAll(".o-dropdown-menu a[href]"), function (s) {
      var a = s.cloneNode(true);
      a.className = "o-dropdown-item o-mais-sub" + (s.classList.contains("active") ? " active" : "");
      a.setAttribute("role", "menuitem");
      if (s.classList.contains("active")) a.setAttribute("aria-current", "page");
      saida.push(a);
    });
    return saida;
  }

  function caber() {
    quadro = 0;
    if (!nav.isConnected) return;                           // barra de uma tela que já saiu
    mais.open = false;
    if (gaveta && gaveta.matches) {                         // gaveta: todos os itens, na ordem, sem "Mais"
      itens.forEach(function (c) { c.removeAttribute("data-no-mais"); });
      mais.hidden = true; lista.textContent = "";
      return;
    }
    medir();                                                // mede de novo a cada vez: fonte, zoom e texto da sincronização mudam
    var cabe = livre(), gap = parseFloat(getComputedStyle(nav).columnGap) || 0;
    var total = largura.reduce(function (s, w) { return s + w + gap; }, 0);
    var n = itens.length;
    if (total > cabe) {                                     // corta do fim, guardando lugar para o "Mais"
      var soma = larguraMais;
      for (n = 0; n < itens.length && soma + largura[n] + gap <= cabe; n++) soma += largura[n] + gap;
    }
    aplicar(n);
    // rede de segurança: se ainda encostar na área da direita (arredondamento, zoom), passa mais um item para o "Mais"
    while (n > 0 && encosta()) aplicar(--n);
  }
  function encosta() {
    var tray = navbar.querySelector(".o-systray");
    var fim = nav.getBoundingClientRect().left + nav.scrollWidth;
    return nav.scrollWidth > nav.clientWidth + 1 || (tray && fim + FOLGA > tray.getBoundingClientRect().left + 0.5);
  }
  function aplicar(n) {
    lista.textContent = "";
    var ativoNoMais = false;
    itens.forEach(function (c, i) {
      if (i < n) { c.removeAttribute("data-no-mais"); return; }
      c.setAttribute("data-no-mais", "");
      if (c.classList.contains("active")) ativoNoMais = true;
      copiar(c).forEach(function (e) { lista.appendChild(e); });
    });
    mais.hidden = n === itens.length;
    mais.classList.toggle("active", ativoNoMais);
  }
  function agendar() { if (!quadro) quadro = requestAnimationFrame(caber); }

  // Abrir e fechar: teclado, Esc, clique fora, só um menu aberto por vez, nunca sai da tela.
  mais.addEventListener("toggle", function () {
    resumo.setAttribute("aria-expanded", mais.open ? "true" : "false");
    if (!mais.open) return;
    [].forEach.call(document.querySelectorAll("details[data-dropdown][open]"), function (d) { d.open = false; });
    lista.style.left = "0px";
    var r = lista.getBoundingClientRect();
    if (r.right > document.documentElement.clientWidth - 8) lista.style.left = (document.documentElement.clientWidth - 8 - r.right) + "px";
  });
  function itensDoMenu() { return [].slice.call(lista.querySelectorAll("a[role=menuitem]")); }
  resumo.addEventListener("keydown", function (ev) {
    if (ev.key === "ArrowDown" || ev.key === "Enter" && !mais.open || ev.key === " " && !mais.open) {
      ev.preventDefault(); mais.open = true;
      var p = itensDoMenu()[0]; if (p) p.focus();
    }
  });
  lista.addEventListener("keydown", function (ev) {
    var l = itensDoMenu(), i = l.indexOf(document.activeElement);
    if (ev.key === "ArrowDown") { ev.preventDefault(); (l[i + 1] || l[0]).focus(); }
    else if (ev.key === "ArrowUp") { ev.preventDefault(); (l[i - 1] || l[l.length - 1]).focus(); }
    else if (ev.key === "Home") { ev.preventDefault(); l[0].focus(); }
    else if (ev.key === "End") { ev.preventDefault(); l[l.length - 1].focus(); }
    else if (ev.key === "Tab") { mais.open = false; }
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && mais.open) { mais.open = false; resumo.focus(); }
  });
  document.addEventListener("click", function (ev) { if (mais.open && !mais.contains(ev.target)) mais.open = false; });
  document.addEventListener("toggle", function (ev) {     // outro menu abriu: fecha o "Mais"
    if (ev.target !== mais && ev.target.open && ev.target.matches && ev.target.matches("details[data-dropdown]")) mais.open = false;
  }, true);
  lista.addEventListener("click", function (ev) { if (ev.target.closest("a")) mais.open = false; });

  // Recalcula quando a barra muda de largura, quando o texto da sincronização muda e quando a fonte chega.
  var ro = window.ResizeObserver ? new ResizeObserver(agendar) : null;
  if (ro) {
    ro.observe(navbar);
    var tray = navbar.querySelector(".o-systray"); if (tray) ro.observe(tray);
    var marca = navbar.querySelector(".o-menu-brand"); if (marca) ro.observe(marca);
  }
  window.addEventListener("resize", agendar);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(agendar);
  if (gaveta) (gaveta.addEventListener ? gaveta.addEventListener.bind(gaveta, "change") : gaveta.addListener.bind(gaveta))(agendar);
  window.__moMenuTopo = { disconnect: function () { if (ro) ro.disconnect(); } };

  caber();
})();
