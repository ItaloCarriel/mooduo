// Mooduo — navegação sem recarregar a página, como no Odoo.
// Clicar num link interno busca a nova tela, troca o conteúdo e mostra "Carregando…" só enquanto espera.
// A barra do topo, as fontes e o CSS não são recarregados, então a tela não pisca nem treme.
// Tudo o que não for uma tela comum (PDF, download, login, página com script próprio) segue o caminho normal.
(function () {
  "use strict";
  if (window.__mooduoSpa || !window.fetch || !window.DOMParser || !history.pushState) return;
  window.__mooduoSpa = true;

  var nativeAdd = EventTarget.prototype.addEventListener;
  var nativeInterval = window.setInterval;
  var registry = [], intervals = [], scriptText = null, busy = 0, indicator = null, timer = null;

  // O mooduo.js liga ouvintes no document/window e cria timers. Anotamos cada um para soltar antes de rodá-lo de novo.
  EventTarget.prototype.addEventListener = function (type, fn, opts) {
    if (this === document || this === window) registry.push([this, type, fn, opts]);
    return nativeAdd.call(this, type, fn, opts);
  };
  window.setInterval = function () {
    var id = nativeInterval.apply(window, arguments);
    intervals.push(id);
    return id;
  };

  function teardown() {
    registry.forEach(function (r) { r[0].removeEventListener(r[1], r[2], r[3]); });
    registry = [];
    intervals.forEach(function (id) { clearInterval(id); });
    intervals = [];
  }

  function mostrar(sim) {
    if (!indicator) {
      indicator = document.createElement("div");
      indicator.className = "o-loading"; indicator.setAttribute("role", "status");
      indicator.innerHTML = '<span class="o-loading-bar"></span><span class="o-loading-txt">Carregando…</span>';
    }
    if (sim) {
      if (!indicator.isConnected) document.body.appendChild(indicator);
      indicator.classList.add("on");
    } else if (indicator) {
      indicator.classList.remove("on");
    }
  }

  function interno(a) {
    if (!a || !a.href || a.target && a.target !== "_self" || a.hasAttribute("download") || a.dataset.spa === "off") return false;
    var u = new URL(a.href, location.href);
    if (u.origin !== location.origin) return false;
    if (/^\/(static|design|login|logout|api|imagem)\b/.test(u.pathname) || /\/(pdf|download|xml|csv|xlsx)$/.test(u.pathname)) return false;
    if (u.pathname === location.pathname && u.search === location.search && u.hash) return false;   // só âncora
    return true;
  }

  function scriptsDaPagina(doc) {
    // páginas com script próprio, CSS extra ou fora do layout padrão: carregamento normal
    if (!doc.body || !doc.body.classList.contains("o-webclient") || doc.body.classList.contains("o-login-page")) return false;
    var temScript = Array.prototype.some.call(doc.body.querySelectorAll("script"), function (s) { return !s.src || !/\/static\/mooduo\.js/.test(s.src); });
    if (temScript) return false;
    var atuais = {};
    Array.prototype.forEach.call(document.head.querySelectorAll("link[rel=stylesheet],script[src]"), function (e) { atuais[(e.href || e.src).split("?")[0]] = 1; });
    return !Array.prototype.some.call(doc.head.querySelectorAll("link[rel=stylesheet],script[src]"), function (e) { return !atuais[(e.href || e.src).split("?")[0]]; });
  }

  function rodarScript() {
    var run = function (txt) {
      window.__mooduoErrors = false;                     // o registro de erros do navegador liga de novo
      var s = document.createElement("script");
      s.textContent = txt;
      document.body.appendChild(s);
      s.remove();
    };
    if (scriptText) return Promise.resolve(run(scriptText));
    var src = Array.prototype.map.call(document.querySelectorAll("script[src]"), function (s) { return s.src; })
      .filter(function (u) { return /\/static\/mooduo\.js/.test(u); })[0];
    return fetch(src, { credentials: "same-origin" }).then(function (r) { return r.text(); }).then(function (t) { scriptText = t; run(t); });
  }

  // Tela com script próprio (PDV, editor…) chega por carregamento normal, e o script dela roda antes deste arquivo
  // (que é defer): os timers e ouvintes dela não entram no registro acima. Trocar só o conteúdo ao sair deixaria esses
  // timers rodando sobre elementos que não existem mais (ex.: o relógio do PDV); então sair dela também é normal.
  var telaPropria = !scriptsDaPagina(document);

  function navegar(url, push) {
    if (telaPropria) { window.__mooduoLeaving = true; location.href = url; return; }
    var mine = ++busy;
    if (document.querySelector(".is-dirty") && push !== "pop" && !window.confirm("Há alterações não salvas. Sair mesmo assim?")) return;
    clearTimeout(timer);
    timer = setTimeout(function () { if (mine === busy) mostrar(true); }, 120);
    try { history.replaceState({ y: window.scrollY }, ""); } catch (e) { /* ignora */ }
    fetch(url, { credentials: "same-origin", headers: { "X-Mooduo-Spa": "1" } }).then(function (r) {
      var tipo = r.headers.get("content-type") || "";
      if (!r.ok || tipo.indexOf("text/html") < 0) throw new Error("fora");
      return r.text().then(function (html) { return [r.url, html]; });
    }).then(function (res) {
      if (mine !== busy) return;
      var doc = new DOMParser().parseFromString(res[1], "text/html");
      if (!scriptsDaPagina(doc)) throw new Error("fora");
      var trocar = function () {
        teardown();
        telaPropria = false;
        var novo = document.importNode(doc.body, true);
        document.title = doc.title;
        var tema = doc.documentElement.getAttribute("data-theme");     // o tema do usuário pode mudar ao salvar o cadastro
        if (tema) document.documentElement.setAttribute("data-theme", tema); else document.documentElement.removeAttribute("data-theme");
        document.body.replaceWith(novo);
        if (push === true) history.pushState({ y: 0 }, "", res[0]);
        else if (res[0] !== location.href) history.replaceState(history.state, "", res[0]);
        return rodarScript().then(function () {
          window.scrollTo(0, push === "pop" && history.state && history.state.y || 0);
        });
      };
      // View Transitions: a tela nova entra com fade (a barra do topo fica parada). Sem suporte ou com
      // "reduzir movimento", troca direto. Se a transição falhar, a troca já aconteceu (updateCallbackDone).
      if (document.startViewTransition && !(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches)) {
        return document.startViewTransition(trocar).updateCallbackDone;
      }
      return trocar();
    }).catch(function () {
      if (mine === busy) { window.__mooduoLeaving = true; location.href = url; }
    }).then(function () {
      if (mine === busy) { clearTimeout(timer); mostrar(false); }
    });
  }

  // clique: roda por último (window, fase de borbulhar) para respeitar quem já tratou o clique
  nativeAdd.call(window, "click", function (ev) {
    if (ev.defaultPrevented || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
    var a = ev.target.closest && ev.target.closest("a[href]");
    if (!interno(a)) return;
    ev.preventDefault();
    navegar(a.href, true);
  });
  nativeAdd.call(window, "popstate", function () { navegar(location.href, "pop"); });
  try { history.scrollRestoration = "manual"; } catch (e) { /* ignora */ }
})();
