// Mooduo — comportamentos do cliente web (sem framework)

// Erros do navegador → POST /api/log/client (Configurações › Técnico › Logs de erro).
// Fica num bloco à parte, antes de tudo, para pegar inclusive erros do resto deste arquivo.
(function () {
  "use strict";
  if (window.__mooduoErrors) return;
  window.__mooduoErrors = true;
  var sent = 0, seen = {}, LIMIT = 15, origFetch = window.fetch ? window.fetch.bind(window) : null;
  function report(p) {
    try {
      var key = (p.kind || "") + "|" + (p.message || "") + "|" + (p.line || "");
      if (seen[key] || sent >= LIMIT) return;
      seen[key] = 1; sent++;
      p.url = location.href;
      var body = JSON.stringify(p);
      if (origFetch) {
        origFetch("/api/log/client", { method: "POST", headers: { "Content-Type": "application/json" }, body: body,
          credentials: "same-origin", keepalive: true }).catch(function () {});
      } else if (navigator.sendBeacon) {
        navigator.sendBeacon("/api/log/client", new Blob([body], { type: "application/json" }));
      }
    } catch (e) { /* nunca quebra a página por causa do log */ }
  }
  window.__mooduoReport = report;
  window.addEventListener("error", function (ev) {
    if (ev.target && ev.target !== window && (ev.target.src || ev.target.href)) {
      report({ kind: "resource", message: "não carregou: " + (ev.target.src || ev.target.href) });
      return;
    }
    report({ kind: "error", message: ev.message || String(ev.error), source: ev.filename, line: ev.lineno,
             col: ev.colno, stack: ev.error && ev.error.stack });
  }, true);
  window.addEventListener("unhandledrejection", function (ev) {
    var r = ev.reason || {};
    // a transição suave entre páginas é opcional: se o navegador a cancela, não é erro do sistema
    if (/Transition was (aborted|skipped)|ViewTransition|InvalidStateError.*transition/i.test((r && r.message) || String(r))) { ev.preventDefault(); return; }
    report({ kind: "unhandledrejection", message: (r && r.message) || String(r), stack: r && r.stack });
  });
  // Falha de rede (status 0 / Failed to fetch) no descarregamento da página ou
  // logo depois de o servidor reiniciar não é bug: não manda para o log.
  window.addEventListener("pagehide", function () { window.__mooduoLeaving = true; });
  window.addEventListener("beforeunload", function () { window.__mooduoLeaving = true; });
  function isNetFail(err) {
    var msg = ((err && err.message) || String(err) || "");
    return /failed to fetch/i.test(msg) || /networkerror|load failed|err_connection|network request failed/i.test(msg);
  }
  // Consultas de fundo (o indicador on-line/off-line) falham por rede sempre que o servidor reinicia ou cai: isso é
  // estado esperado do sistema híbrido, mostrado no próprio indicador — não é erro. Falha de rede delas nunca vai
  // para o log (HTTP 500 continua indo). Outra consulta de fundo pode pedir o mesmo com init.mooduoBackground = true.
  var BACKGROUND_POLL = /\/api\/sync-status(\?|$)|\/health(\?|$)/;
  function isBackgroundPoll(url, init) {
    return !!(init && init.mooduoBackground) || BACKGROUND_POLL.test(String(url || "").split("#")[0]);
  }
  window.__mooduoIsBackgroundPoll = isBackgroundPoll;
  function skipNetReport() {
    if (window.__mooduoLeaving) return true;
    if (window.__mooduoRestartAt && (Date.now() - window.__mooduoRestartAt) < 10000) return true;
    return false;
  }
  if (origFetch) {
    window.fetch = function (input, init) {
      var url = typeof input === "string" ? input : (input && input.url) || "";
      var method = (init && init.method) || (input && input.method) || "GET";
      var isLog = url.indexOf("/api/log/client") !== -1;
      return origFetch(input, init).then(function (resp) {
        if (!isLog && resp.status >= 500) {
          report({ kind: "fetch", message: method + " " + url + " → HTTP " + resp.status,
                   fetch: { url: url, method: method, status: resp.status,
                            request_id: resp.headers.get("x-request-id") } });
        }
        return resp;
      }, function (err) {
        // offline é normal no Mooduo (opera local): só registra se o navegador acha que está online
        if (isBackgroundPoll(url, init)) {
          if (window.console && console.debug) console.debug("[mooduo] consulta de fundo sem resposta (off-line?):", method, url);
          throw err;
        }
        if (!isLog && navigator.onLine !== false && !(err && err.name === "AbortError") && !skipNetReport()) {
          if (isNetFail(err)) {
            setTimeout(function () {
              if (skipNetReport()) return;
              origFetch("/health", { method: "HEAD", credentials: "same-origin", cache: "no-store" }).then(function (r) {
                if (skipNetReport()) return;
                if (!r.ok) { window.__mooduoRestartAt = Date.now(); return; }
                report({ kind: "fetch", message: method + " " + url + " falhou: " + (err && err.message || err),
                         fetch: { url: url, method: method, status: 0 } });
              }, function () { window.__mooduoRestartAt = Date.now(); });
            }, 400);
          } else {
            report({ kind: "fetch", message: method + " " + url + " falhou: " + (err && err.message || err),
                     fetch: { url: url, method: method, status: 0 } });
          }
        }
        throw err;
      });
    };
  }
})();


(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  // Notificações: sucesso some sozinho; erro fica até a pessoa fechar.
  $$(".toast").forEach(function (t) {
    var close = function () { t.classList.add("hide"); setTimeout(function () { t.remove(); }, 220); };
    t.querySelector(".toast-close").addEventListener("click", close);
    if (!t.classList.contains("toast-error")) setTimeout(close, 4000);
  });

  // Estado de carregamento nos botões de envio (inclusive botões fora do form, via form="...").
  $$("form[data-loading]").forEach(function (f) {
    f.addEventListener("submit", function (ev) {
      if (ev.defaultPrevented) return;
      var b = ev.submitter || f.querySelector("button[type=submit]") || (f.id && $("button[form='" + f.id + "']"));
      if (!b || b.disabled) return;
      setTimeout(function () {
        b.disabled = true; b.classList.add("is-loading");
        b.innerHTML = '<span class="spinner" aria-hidden="true"></span>' + (b.dataset.loadingText || "Aguarde…");
      }, 0);
    });
  });

  // Uma lista continua sendo uma tabela em qualquer viewport, inclusive nas páginas da SPA.
  $$("table.o-list, table.o-list-table").forEach(function (tb) {
    if (tb.closest("[inert]")) return;  // prévia não interativa do editor de views
    var vp = tb.parentElement;
    if (!vp.hasAttribute("data-list-scroll")) {
      vp = document.createElement("div");
      vp.className = "o-list-rolagem";
      vp.setAttribute("data-list-scroll", "");
      tb.before(vp);
      vp.appendChild(tb);
    }
    // Telas legadas usavam <br> para material secundário na mesma célula.
    tb.querySelectorAll("td br, th br").forEach(function (br) {
      if (!br.closest("textarea, [contenteditable=true]")) br.replaceWith(document.createTextNode(" · "));
    });
    function ajustar() {
      var precisaRolagem = vp.scrollWidth > vp.clientWidth + 1;
      vp.classList.toggle("tem-rolagem", precisaRolagem);
      if (precisaRolagem) {
        vp.tabIndex = 0;
        vp.setAttribute("role", "region");
        vp.setAttribute("aria-label", "Tabela com rolagem horizontal");
      } else {
        vp.removeAttribute("tabindex");
        vp.removeAttribute("role");
        vp.removeAttribute("aria-label");
      }
    }
    ajustar();
    if (window.ResizeObserver && !vp._observaLista) {
      var obs = new ResizeObserver(function () {
        if (vp.isConnected) ajustar();
        else obs.disconnect();
      });
      vp._observaLista = obs;
      obs.observe(vp);
      obs.observe(tb);
    }
  });

  // Menu do app no celular: botão "Menu" abre a gaveta com todas as seções; Esc, toque num item ou a tela larga a fecham.
  (function () {
    var bs = $$("[data-menu-burger]");
    function abrir(sim) {
      document.body.classList.toggle("o-menu-open", sim);
      bs.forEach(function (b) {
        b.setAttribute("aria-expanded", sim ? "true" : "false");
        b.setAttribute("aria-label", sim ? "Fechar o menu do app" : "Abrir o menu do app");
      });
    }
    bs.forEach(function (b) {
      b.addEventListener("click", function () {
        var conta = b.closest("details");                 // o botão dentro do menu do usuário fecha esse menu
        if (conta) conta.open = false;
        abrir(!document.body.classList.contains("o-menu-open"));
      });
    });
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") abrir(false); });
    var nav = document.getElementById("o-menu-sections");
    if (nav) nav.addEventListener("click", function (ev) { if (ev.target.closest("a")) abrir(false); });
    window.addEventListener("resize", function () { if (window.innerWidth > 900) abrir(false); });
  })();


  // Celular: os botões do cabeçalho (menos o principal) vão para um menu "Ações", como no Odoo; na tela larga voltam ao lugar.
  (function () {
    var mq = window.matchMedia ? window.matchMedia("(max-width: 700px)") : null;
    if (!mq) return;
    var grupos = [];
    $$(".o-control-panel .o-cp-right").forEach(function (cp) {
      var itens = [].filter.call(cp.children, function (c) {
        return (c.matches && (c.matches("a.o-btn, button.o-btn") || (c.tagName === "FORM" && c.querySelector(".o-btn")))) && !c.hasAttribute("data-fica");
      });
      var primario = itens.filter(function (c) { return c.matches(".o-btn-primary") || (c.tagName === "FORM" && c.querySelector(".o-btn-primary")); })[0];
      var vao = itens.filter(function (c) { return c !== primario; });
      if (vao.length) grupos.push({ cp: cp, vao: vao, ancora: vao[0].nextSibling, menu: null });
    });
    if (!grupos.length) return;
    function montar() {
      grupos.forEach(function (g) {
        if (g.menu) return;
        var d = document.createElement("details");
        d.className = "o-dropdown o-acoes-cel"; d.setAttribute("data-dropdown", "");
        var s = document.createElement("summary");
        s.className = "o-btn o-btn-secondary"; s.textContent = "Ações";
        var m = document.createElement("div");
        m.className = "o-dropdown-menu o-dropdown-end"; m.setAttribute("role", "menu");
        d.appendChild(s); d.appendChild(m);
        d.addEventListener("toggle", function () {          // o menu nunca sai da tela
          if (!d.open) return;
          m.style.left = "0px";
          var r = m.getBoundingClientRect();
          if (r.right > window.innerWidth - 8) m.style.left = (window.innerWidth - 8 - r.right) + "px";
        });
        g.cp.insertBefore(d, g.vao[0]);
        g.vao.forEach(function (c) { m.appendChild(c); });
        g.menu = d;
      });
    }
    function desmontar() {
      grupos.forEach(function (g) {
        if (!g.menu) return;
        var m = g.menu.querySelector(".o-dropdown-menu");
        g.vao.forEach(function (c) { g.cp.insertBefore(c, g.menu); });
        g.menu.remove(); g.menu = null;
      });
    }
    function ajustar() { if (mq.matches) montar(); else desmontar(); }
    ajustar();
    (mq.addEventListener ? mq.addEventListener.bind(mq, "change") : mq.addListener.bind(mq))(ajustar);
  })();

  // Dropdowns <details>: fecha ao clicar fora, ao abrir outro ou com Esc.
  var drops = $$("details[data-dropdown]");
  drops.forEach(function (d) {
    d.addEventListener("toggle", function () {
      // Não fecha ancestral/descendente: no celular a empresa fica dentro do menu do usuário.
      if (d.open) drops.forEach(function (o) { if (o !== d && !o.contains(d) && !d.contains(o)) o.open = false; });
    });
  });
  document.addEventListener("click", function (ev) {
    drops.forEach(function (d) { if (d.open && !d.contains(ev.target)) d.open = false; });
    $$("[data-searchview]").forEach(function (sv) {
      var foco = document.activeElement;
      if (!sv.contains(ev.target) && !(foco && sv.contains(foco) && /^(date|select-one)$/.test(foco.type))) togglePanel(sv, false);
    });
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    drops.forEach(function (d) { d.open = false; });
    $$("[data-searchview]").forEach(function (sv) { togglePanel(sv, false); });
  });

  // Search view: painel de filtros/agrupamentos; Enter mantém a busca anterior se o campo estiver vazio.
  function togglePanel(sv, show) {
    var panel = $("[data-search-panel]", sv), btn = $("[data-search-toggle]", sv);
    if (!panel) return;
    if (show === undefined) show = panel.hidden;
    panel.hidden = !show;
    if (btn) btn.setAttribute("aria-expanded", show ? "true" : "false");
  }
  $$("[data-searchview]").forEach(function (sv) {
    var btn = $("[data-search-toggle]", sv);
    if (btn) btn.addEventListener("click", function (ev) { ev.stopPropagation(); togglePanel(sv); });
    var form = $("form", sv), input = $("input[type=search]", sv);
    if (form && input) {
      form.addEventListener("submit", function () {
        if (!input.value.trim() && input.dataset.q) input.value = input.dataset.q;
      });
      input.addEventListener("keydown", function (ev) {
        // Backspace no campo vazio remove a última faceta (como no Odoo).
        if (ev.key === "Backspace" && !input.value) {
          var rm = $$(".o-facet-remove", sv).pop();
          if (rm) (window.mooduoIr || function (u) { window.location.href = u; })(rm.href);
        }
      });
    }
  });
  // Atalho: "/" foca a busca.
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
      var i = $(".o-search-input input[type=search]");
      if (i) { ev.preventDefault(); i.focus(); }
    }
  });

  // List view: clique na linha abre o registro; seleção com checkbox mostra a barra de ações em lote.
  $$("tr[data-href], article[data-href]").forEach(function (tr) {
    tr.addEventListener("click", function (ev) {
      if (ev.target.closest("input, a, button, label, details")) return;
      (window.mooduoIr || function (u) { window.location.href = u; })(tr.dataset.href);
    });
  });
  var bulk = $("form[data-bulk]"), cp = $("[data-control-panel]");
  if (bulk && cp) {
    var bar = $("[data-selection-bar]", cp), count = $("[data-selection-count]", cp);
    var boxes = $$("input[name=ids]", bulk), all = $("[data-select-all]", bulk);
    var refresh = function () {
      var n = boxes.filter(function (b) { return b.checked; }).length;
      boxes.forEach(function (b) { b.closest("tr").classList.toggle("is-selected", b.checked); });
      if (count) count.textContent = n;
      if (bar) bar.hidden = n === 0;
      cp.classList.toggle("has-selection", n > 0);
      if (all) { all.checked = n > 0 && n === boxes.length; all.indeterminate = n > 0 && n < boxes.length; }
      if (bulk.dataset.confirmTitle) bulk.dataset.confirmTitle = bulk.dataset.confirmTitle.replace(/^Arquivar( \d+)?/, "Arquivar " + n);
    };
    boxes.forEach(function (b) { b.addEventListener("change", refresh); });
    if (all) all.addEventListener("change", function () { boxes.forEach(function (b) { b.checked = all.checked; }); refresh(); });
    var clear = $("[data-selection-clear]", cp);
    if (clear) clear.addEventListener("click", function () { boxes.forEach(function (b) { b.checked = false; }); refresh(); });
    refresh();
  }

  // Agrupamentos: clique no cabeçalho recolhe/expande o grupo.
  $$("[data-group-toggle]").forEach(function (h) {
    h.addEventListener("click", function () { h.closest("[data-group]").classList.toggle("collapsed"); });
  });

  // Link para o registro de outro módulo mantém o módulo atual (como no Odoo): leva ?app=<módulo> na URL.
  function comApp(url) {
    var app = document.body.dataset.app;
    if (!app || /[?&]app=/.test(url)) return url;
    return url + (url.indexOf("?") < 0 ? "?" : "&") + "app=" + encodeURIComponent(app);
  }
  // Migalhas encadeadas (como no Odoo): quem abre um registro a partir de outro vê o caminho inteiro, cada parte com link.
  function lerTrilha() { try { return JSON.parse(sessionStorage.getItem("mooduoTrail") || "null"); } catch (e) { return null; } }
  function gravarTrilha(t) { try { if (t && t.length) sessionStorage.setItem("mooduoTrail", JSON.stringify(t)); else sessionStorage.removeItem("mooduoTrail"); } catch (e) { /* sem storage */ } }
  function migalhasAtuais() {
    var ol = $(".o-breadcrumb");
    return ol ? $$("li", ol).map(function (li) { var l = $("a", li); return { t: li.textContent.trim(), u: l ? l.getAttribute("href") : location.pathname + location.search }; }) : [];
  }
  document.addEventListener("click", function (ev) {
    var seta = ev.target.closest && ev.target.closest('nav.o-pager[aria-label="Registros"] a[href]');
    if (seta) {                                           // anterior/próximo: troca só o último nível da trilha
      if (/[?&]app=/.test(location.search) && lerTrilha()) gravarTrilha(migalhasAtuais().slice(0, -1));
      seta.setAttribute("href", comApp(seta.getAttribute("href")));
      return;
    }
    var a = ev.target.closest && ev.target.closest("a.o-rel-link, a.o-rel-tag-link, a.o-grid-go, .o-button-box a[href], a[data-trail]");
    if (!a) {                                             // qualquer link de registro no corpo da tela (de qualquer módulo)
      var l = ev.target.closest && ev.target.closest("main.o-action-manager a[href]");
      if (l && !l.closest(".o-breadcrumb, .o-pager, nav.o-menu-sections") && !l.target && !l.hasAttribute("download")
          && !ev.defaultPrevented && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey && ev.button === 0) {
        var u; try { u = new URL(l.getAttribute("href"), location.href); } catch (e) { u = null; }
        if (u && u.origin === location.origin && u.pathname !== location.pathname
            && /\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]+\/?$/.test(u.pathname)) a = l;
      }
    }
    if (a) { gravarTrilha(migalhasAtuais()); a.setAttribute("href", comApp(a.getAttribute("href"))); }
  }, true);
  // Linha de lista/grade com data-row-href: clicar abre o registro dela (tela cheia), como no Odoo.
  document.addEventListener("click", function (ev) {
    var tr = ev.target.closest && ev.target.closest("tr[data-row-href]");
    if (!tr || ev.defaultPrevented || ev.target.closest("a, button, input, select, textarea, label, .o-rel")) return;
    gravarTrilha(migalhasAtuais());
    var ir = document.createElement("a");                 // passa pela navegação sem recarregar (spa.js)
    ir.href = comApp(tr.dataset.rowHref); document.body.appendChild(ir); ir.click(); ir.remove();
  });
  (function montarMigalhas() {
    var ol = $(".o-breadcrumb"), tr = lerTrilha();
    if (!ol) return;
    var mesma = false;                                     // salvar recarrega a mesma tela sem ?app=: a trilha continua
    try { mesma = sessionStorage.getItem("mooduoTrailPath") === location.pathname; } catch (e) { /* sem storage */ }
    if (!tr || !(/[?&]app=/.test(location.search) || mesma)) { gravarTrilha(null); return; }
    try { sessionStorage.setItem("mooduoTrailPath", location.pathname); } catch (e) { /* sem storage */ }
    var atual = migalhasAtuais(); atual = atual[atual.length - 1];
    while (ol.firstChild) ol.removeChild(ol.firstChild);
    tr.forEach(function (m, i) {
      var li = document.createElement("li"), l = document.createElement("a");
      l.href = m.u; l.textContent = m.t;
      l.addEventListener("click", function () { gravarTrilha(tr.slice(0, i)); });
      li.appendChild(l); ol.appendChild(li);
    });
    var fim = document.createElement("li"); fim.className = "active"; fim.setAttribute("aria-current", "page");
    fim.textContent = atual ? atual.t : ""; ol.appendChild(fim);
  })();

  // Notebook (abas). Sem JS, todas as páginas ficam visíveis.
  $$("[data-tabs]").forEach(function (nb) {
    var tabs = $$("[data-tab]", nb), pages = $$("[data-tab-page]", nb);
    var show = function (key) {
      tabs.forEach(function (t) { var on = t.dataset.tab === key; t.classList.toggle("active", on); t.setAttribute("aria-selected", on); });
      pages.forEach(function (p) { p.hidden = p.dataset.tabPage !== key; });
    };
    var first = tabs.filter(function (t) { return t.classList.contains("active"); })[0] || tabs[0];
    if (first) show(first.dataset.tab);
    tabs.forEach(function (t) { t.addEventListener("click", function () { show(t.dataset.tab); }); });
  });

  // Formulários do Studio: campos e abas que dependem de outro campo (data-showif="campo=a|b") e
  // selects que recarregam o formulário ao mudar (data-reload: ex.: trocar o modelo muda os campos do filtro).
  $$("form[data-showif-form]").forEach(function (f) {
    var els = $$("[data-showif]", f);
    var value = function (name) {
      var c = f.elements[name];
      if (!c) return "";
      if (c.type === "checkbox") return c.checked ? "1" : "0";
      return c.value;
    };
    var apply = function () {
      els.forEach(function (el) {
        var p = el.dataset.showif.split("=");
        var hide = p[1].split("|").indexOf(value(p[0])) < 0;
        el.hidden = hide;
        if (!hide && el.hasAttribute("data-tab-page")) {      // página de aba: só aparece se for a aba ativa (não volta para a primeira)
          var nbk = el.closest("[data-tabs]"), atv = nbk && $("[data-tab].active", nbk);
          if (atv && atv.dataset.tab !== el.dataset.tabPage) el.hidden = true;
        }
        $$("input, select, textarea", el).forEach(function (inp) {
          inp.disabled = hide;
          if (!inp.id) return;
          if (!inp.dataset.showifId) inp.dataset.showifId = inp.id;
          inp.id = hide ? inp.dataset.showifId + "-off" : inp.dataset.showifId;
        });
        $$("label[for]", el).forEach(function (lb) {
          if (!lb.dataset.showifFor) lb.dataset.showifFor = lb.getAttribute("for");
          lb.setAttribute("for", hide ? lb.dataset.showifFor + "-off" : lb.dataset.showifFor);
        });
      });
      $$("[data-tabs]", f).forEach(function (nb) {
        var act = $("[data-tab].active", nb);
        if (act && act.hidden) {
          var first = $$("[data-tab]", nb).filter(function (t) { return !t.hidden; })[0];
          if (first) first.click();
        }
      });
    };
    f.addEventListener("change", apply);
    apply();
    $$("[data-reload]", f).forEach(function (sel) {
      sel.addEventListener("change", function () {
        var h = document.createElement("input");
        h.type = "hidden"; h.name = "__recarregar"; h.value = "1";
        f.appendChild(h);
        f.submit();
      });
    });
  });

  // Listas dentro de formulários (grades, aba Campos…): no máximo 40 linhas por vez, com "1-40 / N" e setas como no Odoo.
  // Vale para toda tabela de lista dentro de um formulário; use data-limit="N" para mudar ou data-nopaginate para desligar.
  var PAGE_LIMIT = 40;
  function paginate(table) {
    var body = table.tBodies[0];
    if (!body || table.hasAttribute("data-nopaginate") || table.querySelector("tbody.o-list-group")) return;
    var limit = parseInt(table.dataset.limit || PAGE_LIMIT, 10), page = 0, bar = null;
    var rows = function () {
      return Array.prototype.filter.call(body.rows, function (r) { return !r.classList.contains("o-grid-empty") && !r.classList.contains("o-group-header"); });
    };
    var render = function (goLast) {
      var all = rows(), pages = Math.max(1, Math.ceil(all.length / limit));
      if (all.length <= limit) {
        all.forEach(function (r) { r.hidden = false; });
        if (bar) { bar.remove(); bar = null; }
        return;
      }
      if (goLast) page = pages - 1;
      page = Math.min(page, pages - 1);
      if (!bar) {
        bar = document.createElement("nav");
        bar.className = "o-pager o-inline-pager";
        bar.setAttribute("aria-label", "Paginação da lista");
        bar.innerHTML = '<span class="o-pager-value"></span>' +
          '<button type="button" class="o-btn-icon" data-pg="-1" aria-label="Página anterior">&#8249;</button>' +
          '<button type="button" class="o-btn-icon" data-pg="1" aria-label="Próxima página">&#8250;</button>';
        var host = table.closest(".o-grid") || table;
        host.parentNode.insertBefore(bar, host);
        bar.addEventListener("click", function (e) {
          var b = e.target.closest("[data-pg]");
          if (!b) return;
          var total = Math.max(1, Math.ceil(rows().length / limit));
          page = (page + parseInt(b.dataset.pg, 10) + total) % total;   // dá a volta, como o paginador do Odoo
          render(false);
        });
      }
      all.forEach(function (r, i) { r.hidden = Math.floor(i / limit) !== page; });
      var from = page * limit + 1, to = Math.min(all.length, (page + 1) * limit);
      bar.querySelector(".o-pager-value").innerHTML = "<b>" + from + "-" + to + "</b> / " + all.length;
    };
    var count = rows().length;
    new MutationObserver(function () {
      var n = rows().length;
      var added = n > count;
      count = n;
      render(added);                    // linha nova: mostra a última página, onde ela está
    }).observe(body, { childList: true });
    table.__goToRow = function (tr) {   // campo inválido numa página escondida: mostra a página dele
      var i = rows().indexOf(tr);
      if (i >= 0) { page = Math.floor(i / limit); render(false); }
    };
    render(false);
  }
  $$(".o-form-sheet table.o-list, .o-form-sheet table.o-grid-table, .o-notebook-page table.o-list, .o-notebook-page table.o-grid-table")
    .filter(function (t) { return !t.closest("[inert]") && !t.classList.contains("o-checklist") && !t.classList.contains("o-domain"); })
    .forEach(paginate);
  document.addEventListener("invalid", function (e) {
    var tr = e.target.closest && e.target.closest("tr[hidden]");
    var t = tr && tr.closest("table");
    if (t && t.__goToRow) t.__goToRow(tr);
  }, true);

  // Aba ativa vai junto no POST (volta na mesma aba depois de salvar).
  $$("[data-tab]").forEach(function (t) {
    t.addEventListener("click", function () { var i = $("input[name='_tab']"); if (i) i.value = t.dataset.tab; });
  });

  // Grades (one2many): adicionar linha a partir do <template>, marcar para remover.
  $$("[data-grid]").forEach(function (g) {
    var add = $("[data-grid-add]", g), tpl = $("template[data-grid-template]", g), body = $("tbody", g);
    if (add && tpl) add.addEventListener("click", function () {
      var i = parseInt(g.dataset.next || "0", 10); g.dataset.next = i + 1;
      var empty = $(".o-grid-empty", g); if (empty) empty.remove();
      var holder = document.createElement("tbody");
      holder.innerHTML = tpl.innerHTML.split("__IDX__").join(String(i));
      var tr = holder.firstElementChild; body.appendChild(tr);
      var first = $("input:not([type=hidden]), select", tr); if (first) first.focus();
      var f = g.closest("form"); if (f) f.dispatchEvent(new Event("change"));
      if (g.dataset.modalAdd && g.abrirLinha) g.abrirLinha(tr, true);     // linha nova: preenche na janela, não na grade
    });
    g.addEventListener("change", function (ev) {
      if (ev.target.matches("[data-grid-del]")) ev.target.closest("tr").classList.toggle("is-deleted", ev.target.checked);
    });
  });
  // many2one, many2many e a janela do one2many: digitar filtra, etiqueta sai com ×,
  // e "Pesquisar mais" abre a busca com paginação. Vale para todo campo desses tipos.
  var menu = null, menuBox = null, menuSeq = 0, buscaDlg = null, embedDlg = null, embedOnSave = null;
  function relMenu() {
    if (menu) return menu;
    menu = document.createElement("div");
    menu.className = "o-rel-menu"; menu.setAttribute("role", "listbox"); menu.hidden = true;
    document.body.appendChild(menu);
    return menu;
  }
  function relFechar() {
    if (!menu) return;
    menu.hidden = true; menuBox = null;
    $$(".o-rel-input[aria-expanded=true]").forEach(function (i) { i.setAttribute("aria-expanded", "false"); });
  }
  function relIds(box) {
    return $$("input[type=hidden]", box).map(function (h) { return h.value; }).filter(Boolean);
  }
  function relUf(box) {
    if (!box.dataset.ufField) return null;
    var form = box.closest("form"), el = form && form.elements[box.dataset.ufField];
    return el ? (el.value || "") : "";
  }
  function relUrl(box, q, offset, limit) {
    var p = new URLSearchParams();
    p.set("model", box.dataset.model || ""); p.set("q", q || "");
    p.set("offset", String(offset || 0)); p.set("limit", String(limit || 8));
    p.set("source", box.dataset.source || ""); p.set("field", box.dataset.field || "");
    var uf = relUf(box); p.set("uf", uf == null ? "" : uf);
    return "/api/relacao?" + p.toString();
  }
  function relIbge(box, ibge) {
    if (!ibge) return;
    var form = box.closest("form"), el = form && form.elements.municipio_ibge;
    if (el && !el.disabled && !el.readOnly) el.value = ibge;
  }
  function relDefinir(box, id, label, ibge, cor) {
    var input = $(".o-rel-input", box);
    if (box.dataset.rel === "many2many") {
      if (relIds(box).indexOf(String(id)) >= 0) { if (input) input.value = ""; relFechar(); return; }
      var tag = document.createElement("span"); tag.className = "o-rel-tag";
      if (cor !== undefined && cor !== null && cor !== "") tag.classList.add("o-cor-" + cor);
      if (box.dataset.novo) {
        var a = document.createElement("a");
        a.className = "o-rel-tag-link"; a.title = "Abrir o registro";
        a.href = box.dataset.novo.replace(/\/novo$/, "") + "/" + id; a.textContent = label || "";
        tag.appendChild(a);
      } else tag.appendChild(document.createTextNode(label || ""));
      var x = document.createElement("button");
      x.type = "button"; x.className = "o-rel-x"; x.dataset.relRemove = "1"; x.textContent = "×";
      x.setAttribute("aria-label", "Remover " + (label || ""));
      var h = document.createElement("input");
      h.type = "hidden"; h.name = box.dataset.inputName || ""; h.value = id;
      tag.appendChild(x); tag.appendChild(h);
      input.parentNode.insertBefore(tag, input);
      input.value = "";
    } else {
      input.value = label || "";
      var hid = box.querySelector("input[type=hidden]");
      if (hid) hid.value = id || "";
      box.classList.toggle("has-value", !!id);
      relIbge(box, ibge);
    }
    if (box.dataset.pendingNome) input.classList.add("o-lookup-filled");
    input.setCustomValidity("");
    var f = box.closest("form"); if (f) f.dispatchEvent(new Event("change", { bubbles: true }));
    relFechar();
    setTimeout(function () { input.classList.remove("o-lookup-filled"); }, 1600);
  }
  function relLimpar(box) {
    var input = $(".o-rel-input", box), hid = box.querySelector("input[type=hidden]");
    if (input) input.value = "";
    if (hid && box.dataset.rel !== "many2many") hid.value = "";
    delete box.dataset.pendingNome;
  }
  function relEscolherNome(box, name) {
    var seq = (box._relSeq = (box._relSeq || 0) + 1);
    box.dataset.pendingNome = name;
    var input = $(".o-rel-input", box);
    if (input) input.value = name;
    if (box.dataset.rel !== "many2many") {
      var hid = box.querySelector("input[type=hidden]"); if (hid) hid.value = "";
    }
    if (box.dataset.ufField && !relUf(box)) return;
    fetch(relUrl(box, name, 0, 8), { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (box._relSeq !== seq) return;
        var want = semAcento(name);
        var hit = (d.itens || []).filter(function (it) { return semAcento(it.label) === want; })[0];
        if (hit) { relDefinir(box, hit.id, hit.label, hit.ibge); delete box.dataset.pendingNome; }
      }).catch(function () {});
  }
  function relPosicionar(box) {
    var ctrl = $(".o-rel-control", box) || box, r = ctrl.getBoundingClientRect();
    var width = Math.max(r.width, 260);
    menu.style.width = width + "px";
    menu.style.left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8)) + "px";
    menu.style.top = (r.bottom + 2) + "px";
    if (r.bottom + 8 + menu.offsetHeight > window.innerHeight && r.top > menu.offsetHeight + 8) {
      menu.style.top = (r.top - menu.offsetHeight - 2) + "px";
    }
  }
  function relMarcar(el, label, q) {
    el.textContent = "";
    var j = q ? label.toLowerCase().indexOf(q.toLowerCase()) : -1;
    if (!q || j < 0) { el.textContent = label; return; }
    el.appendChild(document.createTextNode(label.slice(0, j)));
    var b = document.createElement("b"); b.textContent = label.slice(j, j + q.length); el.appendChild(b);
    el.appendChild(document.createTextNode(label.slice(j + q.length)));
  }
  function relMover(dir) {
    var opts = $$("[data-rel-pick], [data-rel-action]", menu);
    if (!opts.length) return;
    var i = -1; opts.forEach(function (o, n) { if (o.classList.contains("is-active")) i = n; });
    if (i >= 0) opts[i].classList.remove("is-active");
    i = i < 0 ? (dir > 0 ? 0 : opts.length - 1) : (i + dir + opts.length) % opts.length;
    opts[i].classList.add("is-active");
    if (opts[i].scrollIntoView) opts[i].scrollIntoView({ block: "nearest" });
  }
  function relAcao(texto, acao) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "o-rel-action"; b.dataset.relAction = acao; b.textContent = texto;
    return b;
  }
  function relAbrir(box, q) {
    menuBox = box;
    var m = relMenu(); m.hidden = false; m.innerHTML = "";
    var input = $(".o-rel-input", box); if (input) input.setAttribute("aria-expanded", "true");
    if (box.dataset.ufField && !relUf(box)) {
      var aviso = document.createElement("div"); aviso.className = "o-rel-hint";
      aviso.textContent = "Escolha o estado primeiro."; m.appendChild(aviso); relPosicionar(box); return;
    }
    var seq = ++menuSeq;
    fetch(relUrl(box, q, 0, 8), { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (seq !== menuSeq || menuBox !== box) return;
        m.innerHTML = "";
        var ja = box.dataset.rel === "many2many" ? relIds(box) : [];
        var itens = (d.itens || []).filter(function (it) { return ja.indexOf(String(it.id)) < 0; });
        var exato = q && itens.some(function (it) { return semAcento(it.label) === semAcento(q); });
        itens.forEach(function (it) {
          var b = document.createElement("button");
          b.type = "button"; b.className = "o-rel-item"; b.dataset.relPick = it.id;
          b.dataset.label = it.label || ""; if (it.ibge) b.dataset.ibge = it.ibge;
          if (it.cor !== undefined && it.cor !== null) b.dataset.cor = it.cor;
          relMarcar(b, it.label || "", q); m.appendChild(b);
        });
        if (q && box.dataset.create && !exato) m.appendChild(relAcao("Criar \"" + q + "\"", "criar"));
        if (q && box.dataset.novo) m.appendChild(relAcao("Criar e editar...", "editar"));
        if ((d.total || 0) > 0) m.appendChild(relAcao("Pesquisar mais...", "mais"));
        if (!m.childElementCount) {
          var vazio = document.createElement("div"); vazio.className = "o-rel-hint";
          vazio.textContent = "Nada encontrado."; m.appendChild(vazio);
        }
        var primeiro = $("[data-rel-pick], [data-rel-action]", m); if (primeiro) primeiro.classList.add("is-active");
        relPosicionar(box);
      }).catch(function () {
        if (seq !== menuSeq) return;
        m.innerHTML = ""; var vazio = document.createElement("div"); vazio.className = "o-rel-hint";
        vazio.textContent = "Não foi possível buscar agora."; m.appendChild(vazio);
      });
    relPosicionar(box);
  }
  function relCriar(box, nome) {
    fetch("/api/relacao", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ model: box.dataset.model, name: nome }) })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (!res.ok || !res.d.id) { window.alert((res.d && res.d.mensagem) || "Não foi possível criar."); return; }
        relDefinir(box, res.d.id, res.d.label, res.d.ibge);
      }).catch(function () { window.alert("Não foi possível criar agora."); });
  }
  function abrirNovo(url, nome, onSave, titulo) {
    if (!url) return;
    embedOnSave = onSave || null;
    if (!embedDlg) {
      embedDlg = document.createElement("dialog");
      embedDlg.className = "o-modal o-rel-embed";
      embedDlg.innerHTML = '<header class="o-busca-head"><h2>Novo</h2><button type="button" class="o-busca-x" data-embed-x aria-label="Fechar">×</button></header><iframe data-embed-frame title="Novo cadastro"></iframe>';
      document.body.appendChild(embedDlg);
      $("[data-embed-x]", embedDlg).addEventListener("click", function () { embedDlg.close(); });
    }
    var h2 = $("h2", embedDlg); if (h2) h2.textContent = titulo || "Novo";
    embedDlg.dataset.devPath = url.split("?")[0]; embedDlg.dataset.devVtype = "form";
    var sep = url.indexOf("?") >= 0 ? "&" : "?";
    $("[data-embed-frame]", embedDlg).src = url + sep + "embed=1" + (nome ? "&nome=" + encodeURIComponent(nome) : "") + "&_=" + Date.now();
    embedDlg.showModal();
  }
  // seta ao lado do campo: abre o registro escolhido numa janela, como a seta do Odoo
  document.addEventListener("click", function (ev) {
    var go = ev.target.closest && ev.target.closest("[data-rel-go]");
    if (!go) return;
    ev.preventDefault();
    var box = go.closest(".o-rel"), hid = box && box.querySelector("input[type=hidden]");
    if (!hid || !hid.value || !box.dataset.novo) return;
    var base = box.dataset.novo.replace(/\/novo.*$/, "");
    gravarTrilha(migalhasAtuais());
    (window.mooduoIr || function (u) { window.location = u; })(comApp(base + "/" + hid.value));    // a seta abre a tela toda do registro (não uma janela)
  });
  window.addEventListener("message", function (ev) {
    if (ev.origin !== location.origin || !ev.data || typeof ev.data !== "object" || !("mooduoRel" in ev.data)) return;
    if (!embedDlg || !embedDlg.open) return;
    var rec = ev.data.mooduoRel, salvar = embedOnSave;
    embedDlg.close(); embedOnSave = null;
    if (rec && rec.id && salvar) salvar(rec);
  });
  if (document.querySelector(".o-debug-btn")) {       // modo desenvolvedor: baratinha também nas janelas
    var devModal = document.createElement("script"); devModal.src = "/static/devmodal.js"; document.head.appendChild(devModal);
  }
  var buscaJs = document.createElement("script"); buscaJs.src = "/static/busca.js"; document.head.appendChild(buscaJs);   // busca no padrão do Odoo
  function buscaDialog() {
    if (buscaDlg) return buscaDlg;
    buscaDlg = document.createElement("dialog");
    buscaDlg.className = "o-modal o-busca";
    buscaDlg.innerHTML = '<header class="o-busca-head"><h2 data-b-title>Busca</h2><button type="button" class="o-busca-x" data-b-x aria-label="Fechar">×</button></header>' +
      '<div class="o-busca-bar"><div class="o-busca-search"><svg class="o-busca-lupa" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M16 16l5 5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg><input type="search" data-b-q placeholder="Buscar..." aria-label="Buscar"></div>' +
      '<div class="o-busca-pager"><span data-b-range></span><button type="button" class="o-btn-icon" data-b-prev aria-label="Anterior"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 6l-6 6 6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></button><button type="button" class="o-btn-icon" data-b-next aria-label="Próxima"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9.5 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></button></div></div>' +
      '<div class="o-busca-ferr" data-b-ferr hidden><label>Estoque <select data-b-filtro aria-label="Filtro de estoque"><option value="">Todos</option><option value="com">Com estoque</option><option value="sem">Sem estoque</option><option value="baixo">Estoque baixo</option></select></label><div class="o-busca-colwrap"><button type="button" class="o-btn o-btn-secondary" data-b-colunas>Colunas</button><div class="o-busca-cols" data-b-cols hidden></div></div></div>' +
      '<div class="o-busca-scroll"><table class="o-busca-table"><thead><tr data-b-head></tr></thead><tbody data-b-body></tbody></table><p class="o-busca-vazio" data-b-empty hidden>Nada encontrado.</p></div>' +
      '<footer><button type="button" class="o-btn o-btn-primary" data-b-ok>Selecionar</button><button type="button" class="o-btn o-btn-secondary" data-b-novo hidden>Novo</button><button type="button" class="o-btn o-btn-secondary" data-b-fechar>Fechar</button></footer>';
    document.body.appendChild(buscaDlg);
    return buscaDlg;
  }
  function abrirBusca(cfg) {
    var dlg = buscaDialog(), q = $("[data-b-q]", dlg), body = $("[data-b-body]", dlg), head = $("[data-b-head]", dlg);
    dlg.dataset.devModel = cfg.model || ""; dlg.dataset.devVtype = "list";     // a baratinha da janela sabe o que ela mostra
    var page = 0, timer = null, picked = {}, size = cfg.pageSize || 40;
    $("[data-b-title]", dlg).textContent = "Busca: " + (cfg.titulo || "registros");
    var ferr = $("[data-b-ferr]", dlg), filtroSel = $("[data-b-filtro]", dlg), colsBtn = $("[data-b-colunas]", dlg), colsBox = $("[data-b-cols]", dlg);
    var prod = cfg.model === "core.produto";
    ferr.hidden = !prod; filtroSel.value = "";
    var chaves = null;   // colunas escolhidas pelo usuário (null = as de sempre)
    try { chaves = JSON.parse(localStorage.getItem("mooduo.busca.produto.cols") || "null"); } catch (e) { chaves = null; }
    colsBox.hidden = true;
    colsBtn.onclick = function () { colsBox.hidden = !colsBox.hidden; };
    filtroSel.onchange = function () { page = 0; carregar(); };
    function comFiltros(url) {   // a janela de produto manda o filtro de estoque e as colunas escolhidas
      if (!prod) return url;
      var sep = url.indexOf("?") >= 0 ? "&" : "?";
      return url + sep + "f=" + encodeURIComponent(filtroSel.value) + (chaves && chaves.length ? "&cols=" + encodeURIComponent(chaves.join(",")) : "");
    }
    function montarColunas(opcoes) {   // um marcador por coluna opcional; marcar/desmarcar recarrega a lista
      colsBox.innerHTML = "";
      var atuais = chaves && chaves.length ? chaves : opcoes.filter(function (o) { return o.padrao; }).map(function (o) { return o.k; });
      opcoes.forEach(function (o) {
        var lbl = document.createElement("label"), cb = document.createElement("input");
        cb.type = "checkbox"; cb.value = o.k; cb.checked = atuais.indexOf(o.k) >= 0;
        cb.addEventListener("change", function () {
          var marcados = $$("input[type=checkbox]", colsBox).filter(function (x) { return x.checked; }).map(function (x) { return x.value; });
          if (!marcados.length) { cb.checked = true; return; }          // pelo menos uma coluna
          chaves = opcoes.map(function (x) { return x.k; }).filter(function (k) { return marcados.indexOf(k) >= 0; });
          try { localStorage.setItem("mooduo.busca.produto.cols", JSON.stringify(chaves)); } catch (e) { /* sem armazenamento: vale só nesta janela */ }
          page = 0; carregar();
        });
        lbl.appendChild(cb); lbl.appendChild(document.createTextNode(" " + o.l));
        colsBox.appendChild(lbl);
      });
    }
    q.value = cfg.q || "";
    $("[data-b-novo]", dlg).hidden = !cfg.novo;
    function desenharHead(cols) {
      head.innerHTML = "";
      var th0 = document.createElement("th"); th0.className = "o-busca-check";
      if (cfg.multi) {
        var all = document.createElement("input"); all.type = "checkbox"; all.setAttribute("aria-label", "Marcar todos desta página");
        all.addEventListener("change", function () {
          $$("input[type=checkbox]", body).forEach(function (cb) {
            if (cb.disabled || cb.checked === all.checked) return;
            cb.checked = all.checked; cb.dispatchEvent(new Event("change"));
          });
        });
        th0.appendChild(all);
      }
      head.appendChild(th0);
      (cols || ["Nome"]).forEach(function (c) { var th = document.createElement("th"); th.textContent = c; head.appendChild(th); });
    }
    function carregar() {
      fetch(comFiltros(cfg.url(q.value, page * size)), { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d.novo && !cfg.novo) { cfg.novo = d.novo; $("[data-b-novo]", dlg).hidden = false; }
          var cols = d.colunas && d.colunas.length ? d.colunas : ["Nome"];
          if (prod && d.opcoes) montarColunas(d.opcoes);
          desenharHead(cols); body.innerHTML = "";
          (d.itens || []).forEach(function (it) {
            var tr = document.createElement("tr"), td0 = document.createElement("td"), cb = document.createElement("input");
            cb.type = "checkbox"; cb.value = it.id; cb._item = it;
            if (cfg.ja && cfg.ja(it.id)) { cb.checked = true; cb.disabled = true; tr.classList.add("is-off"); }
            else if (picked[it.id]) { cb.checked = true; tr.classList.add("is-picked"); }
            cb.addEventListener("change", function () {
              if (!cfg.multi && cb.checked) {
                $$("input[type=checkbox]", body).forEach(function (o) {
                  if (o !== cb && !o.disabled) { o.checked = false; o.closest("tr").classList.remove("is-picked"); }
                });
                picked = {};
              }
              if (cb.checked && !cb.disabled) { picked[it.id] = it; tr.classList.add("is-picked"); }
              else { delete picked[it.id]; tr.classList.remove("is-picked"); }
            });
            td0.className = "o-busca-check"; td0.appendChild(cb); tr.appendChild(td0);
            var td1 = document.createElement("td"); td1.className = "o-busca-nome";
            td1.textContent = (it.label || "") + (cb.disabled ? " (já está na lista)" : "");
            tr.appendChild(td1);
            var extras = it.extra || ((!it.extra && it.sub && cols.length > 1) ? [it.sub] : []);
            extras.forEach(function (x) { var td = document.createElement("td"); td.className = "o-busca-extra"; td.textContent = x || ""; tr.appendChild(td); });
            tr.addEventListener("click", function (ev) {
              if (ev.target === cb || cb.disabled) return;
              cb.checked = cfg.multi ? !cb.checked : true;
              cb.dispatchEvent(new Event("change"));
            });
            tr.addEventListener("dblclick", function () {
              if (cb.disabled) return;
              if (!picked[it.id]) { cb.checked = true; cb.dispatchEvent(new Event("change")); }
              confirmar();
            });
            body.appendChild(tr);
          });
          var tem = !!(d.itens || []).length;
          $("[data-b-empty]", dlg).hidden = tem;
          $(".o-busca-table", dlg).hidden = !tem;
          var ini = d.total ? page * size + 1 : 0, fim = page * size + (d.itens || []).length;
          $("[data-b-range]", dlg).textContent = d.total ? (ini + "-" + fim + " / " + d.total) : "0 / 0";
          $("[data-b-prev]", dlg).disabled = page <= 0;
          $("[data-b-next]", dlg).disabled = fim >= (d.total || 0);
        });
    }
    function confirmar() {
      var lista = Object.keys(picked).map(function (id) { return picked[id]; });
      if (!lista.length) return;
      cfg.onOk(lista); dlg.close();
    }
    q.oninput = function () { clearTimeout(timer); timer = setTimeout(function () { page = 0; picked = {}; carregar(); }, 250); };
    q.onkeydown = function (ev) {
      if (ev.key !== "Enter") return;
      ev.preventDefault();
      if (Object.keys(picked).length) { confirmar(); return; }
      var linhas = $$("tr", body), livre = linhas.filter(function (tr) { return !tr.classList.contains("is-off"); })[0];
      if (linhas.length === 1 && livre) { var cb = $("input[type=checkbox]", livre); if (cb && cb._item) { picked[cb._item.id] = cb._item; confirmar(); } }
    };
    $("[data-b-prev]", dlg).onclick = function () { if (page > 0) { page--; carregar(); } };
    $("[data-b-next]", dlg).onclick = function () { page++; carregar(); };
    $("[data-b-x]", dlg).onclick = $("[data-b-fechar]", dlg).onclick = function () { dlg.close(); };
    $("[data-b-ok]", dlg).onclick = confirmar;
    $("[data-b-novo]", dlg).onclick = function () {
      if (!cfg.novo) return;
      var nome = q.value.trim(); dlg.close();
      abrirNovo(cfg.novo, nome, function (rec) {
        if (cfg.onNovo) cfg.onNovo(rec); else cfg.onOk([rec]);
      });
    };
    if (dlg.open) dlg.close();
    dlg.showModal(); carregar(); q.focus();
  }
  function rotuloRelacao(box, rec) {
    if (box.dataset.model === "core.company" && box.dataset.source === "core.user" &&
        ["company_ids", "company_id"].indexOf(box.dataset.field) >= 0 && typeof rec.label_fantasia === "string") {
      return rec.label_fantasia;
    }
    return rec.label;
  }
  function relPesquisar(box, q) {
    relFechar();
    var input = $(".o-rel-input", box), hid = box.querySelector("input[type=hidden]");
    var texto = (q || "").trim();
    if (box.dataset.rel !== "many2many" && hid && hid.value && input && input.value.trim() === texto) texto = "";
    abrirBusca({
      model: box.dataset.model || "", titulo: box.dataset.title || "registros", multi: box.dataset.rel === "many2many", q: texto, novo: box.dataset.novo || "",
      url: function (texto, offset) { return relUrl(box, texto, offset, 40); },
      ja: function (id) { return box.dataset.rel === "many2many" && relIds(box).indexOf(String(id)) >= 0; },
      onOk: function (lista) {
        if (box.dataset.rel === "many2many") lista.forEach(function (it) { relDefinir(box, it.id, rotuloRelacao(box, it), it.ibge); });
        else if (lista[0]) relDefinir(box, lista[0].id, rotuloRelacao(box, lista[0]), lista[0].ibge);
      }
    });
  }
  function relValidar(box) {
    var txt = $(".o-rel-input", box);
    if (!txt) return;
    if (box.dataset.rel === "many2many") {
      // etiquetas obrigatórias (ex.: empresas do usuário): pelo menos uma escolhida
      var nenhuma = !box.querySelector("input[type=hidden]");
      txt.setCustomValidity(box.dataset.need && nenhuma ? "Escolha pelo menos uma opção da lista." : "");
      return;
    }
    var hid = box.querySelector("input[type=hidden]"), vazio = !(hid && hid.value);
    if ((txt.required || box.dataset.need) && vazio) txt.setCustomValidity("Escolha uma opção da lista.");
    else if (txt.value.trim() && vazio) txt.setCustomValidity("Escolha uma opção da lista.");
    else txt.setCustomValidity("");
  }
  document.addEventListener("focusin", function (ev) {
    if (!ev.target.classList || !ev.target.classList.contains("o-rel-input")) return;
    relAbrir(ev.target.closest(".o-rel"), (ev.target.value || "").trim());
  });
  document.addEventListener("input", function (ev) {
    if (!ev.target.classList || !ev.target.classList.contains("o-rel-input")) return;
    var box = ev.target.closest(".o-rel");
    if (box.dataset.rel !== "many2many") { var h = box.querySelector("input[type=hidden]"); if (h) h.value = ""; box.classList.remove("has-value"); }
    ev.target.setCustomValidity("");
    clearTimeout(box._relTimer);
    box._relTimer = setTimeout(function () { relAbrir(box, (ev.target.value || "").trim()); }, 180);
  });
  document.addEventListener("keydown", function (ev) {
    if (!ev.target.classList || !ev.target.classList.contains("o-rel-input")) return;
    var box = ev.target.closest(".o-rel");
    if (ev.key === "Escape") { relFechar(); return; }
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      if (!menu || menu.hidden || menuBox !== box) relAbrir(box, (ev.target.value || "").trim());
      else relMover(ev.key === "ArrowDown" ? 1 : -1);
      return;
    }
    if (ev.key === "Enter") {
      ev.preventDefault();
      var ativo = menu && !menu.hidden && $(".is-active", menu);
      if (ativo) ativo.click();
    }
    if (ev.key === "Backspace" && box.dataset.rel === "many2many" && !ev.target.value) {
      var tags = box.querySelectorAll(".o-rel-tag"); if (tags.length) tags[tags.length - 1].remove();
    }
  }, true);
  document.addEventListener("mousedown", function (ev) {
    var caret = ev.target.closest && ev.target.closest(".o-rel-caret");
    var inMenu = ev.target.closest && ev.target.closest(".o-rel-menu");
    if (caret || inMenu) ev.preventDefault();
    if (!caret && !inMenu && !(ev.target.closest && ev.target.closest(".o-rel"))) relFechar();
    if (!caret) return;
    var box = caret.closest(".o-rel"), input = $(".o-rel-input", box);
    if (menu && !menu.hidden && menuBox === box) relFechar();
    else relAbrir(box, ((input && input.value) || "").trim());
  });
  document.addEventListener("click", function (ev) {
    var rm = ev.target.closest && ev.target.closest("[data-rel-remove]");
    if (rm) {
      var box = rm.closest(".o-rel"); rm.closest(".o-rel-tag").remove();
      var f = box && box.closest("form"); if (f) f.dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }
    var hit = ev.target.closest && ev.target.closest(".o-rel-menu [data-rel-pick], .o-rel-menu [data-rel-action]");
    if (!hit || !menuBox) return;
    var alvo = menuBox, q = (($(".o-rel-input", alvo) || {}).value || "").trim();
    if (hit.dataset.relPick) relDefinir(alvo, hit.dataset.relPick, hit.dataset.label || "", hit.dataset.ibge || "", hit.dataset.cor);
    else if (hit.dataset.relAction === "criar") relCriar(alvo, q);
    else if (hit.dataset.relAction === "editar") { relFechar(); abrirNovo(alvo.dataset.novo, q, function (rec) { relDefinir(alvo, rec.id, rotuloRelacao(alvo, rec), rec.ibge); }); }
    else if (hit.dataset.relAction === "mais") relPesquisar(alvo, q);
  });
  document.addEventListener("change", function (ev) {
    var name = ev.target && ev.target.name; if (!name) return;
    $$(".o-rel[data-uf-field]").forEach(function (box) {
      if (box.dataset.ufField !== name) return;
      if (box.dataset.pendingNome) relEscolherNome(box, box.dataset.pendingNome);
      else relLimpar(box);
    });
  });
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest("button[type=submit], input[type=submit]");
    if (!btn) return;
    var form = btn.form || (btn.getAttribute("form") && document.getElementById(btn.getAttribute("form")));
    if (form) $$(".o-rel", form).forEach(relValidar);
  }, true);
  window.addEventListener("scroll", function (ev) { if (menu && !menu.hidden && ev.target !== menu) relFechar(); }, true);
  $$("[data-grid-pick]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var g = btn.closest("[data-grid]"), tpl = $("template[data-grid-template]", g), body = $("tbody", g);
      var col = btn.dataset.gridPick, model = btn.dataset.pickModel, sub = btn.dataset.pickSub || "", precoCampo = btn.dataset.pickPreco || "";
      function jaNaGrade(id) {
        var achou = false;
        $$("input[data-col='" + col + "']", g).forEach(function (i) {
          var del = i.closest("tr").querySelector("[data-grid-del]");
          if (i.value === id && !(del && del.checked)) achou = true;
        });
        return achou;
      }
      function adicionar(it) {
        if (!tpl || jaNaGrade(it.id)) return;
        var empty = $(".o-grid-empty", g); if (empty) empty.remove();
        var i = parseInt(g.dataset.next || "0", 10); g.dataset.next = String(i + 1);
        var holder = document.createElement("tbody");
        holder.innerHTML = tpl.innerHTML.split("__IDX__").join(String(i));
        var tr = holder.firstElementChild;
        var hid = $("input[data-col='" + col + "']", tr); if (hid) hid.value = it.id;
        var lab = $("[data-pick-label='" + col + "']", tr); if (lab) lab.textContent = it.label || "";
        var other = $$("[data-pick-label]", tr).filter(function (s) { return s.dataset.pickLabel !== col; })[0];
        if (other) other.textContent = it.sub || "—";
        var tp = $("select[name$='.tipo']", tr);
        if (tp && it.servico && $$("option", tp).some(function (o) { return o.value === "servico"; })) tp.value = "servico";
        var qtd = $("input[name$='.quantidade']", tr); if (qtd && !qtd.value) qtd.value = "1";
        var prc = $("input[name$='.preco_unitario']", tr); if (prc && !prc.value && it.preco) prc.value = it.preco;
        var dsc = $("input[name$='.descricao']", tr); if (dsc && !dsc.value && it.nome) dsc.value = it.nome;
        body.appendChild(tr);
      }
      abrirBusca({
        model: model, titulo: btn.dataset.pickTitle || "registros", multi: true, novo: btn.dataset.pickNovo || "",
        url: function (texto, offset) {
          return "/selecionar/" + model + "?q=" + encodeURIComponent(texto) + "&offset=" + offset + (sub ? "&sub=" + encodeURIComponent(sub) : "") + (precoCampo ? "&preco=" + encodeURIComponent(precoCampo) : "");
        },
        ja: jaNaGrade,
        onOk: function (lista) { lista.forEach(adicionar); var f = g.closest("form"); if (f) f.dispatchEvent(new Event("change", { bubbles: true })); },
        onNovo: function (rec) { adicionar(rec); var f = g.closest("form"); if (f) f.dispatchEvent(new Event("change", { bubbles: true })); }
      });
    });
  });
  // Grades com row_modal: o lápis da linha abre uma janela com todos os campos dela (editáveis se a fatura é rascunho).
  var linhaDlg = null, linhaNova = null;
  function setCampo(el, v, forcar) { if (el && v != null && v !== "" && (forcar || !el.value)) el.value = v; }
  var regrasLinha = {
    // UF escolhida: alíquota interna do estado, CST (00; 102 no Simples), origem 0 e CFOP padrão
    icms_uf: function (ctx) {
      var m = ctx.map; if (!m.uf) return;
      m.uf.addEventListener("change", function () {
        if (!m.uf.value || !window.fetch) return;
        fetch("/catalogo/api/icms-uf?uf=" + encodeURIComponent(m.uf.value) + (ctx.cest ? "&cest=1" : ""), { credentials: "same-origin" })
          .then(function (r) { return r.json(); }).then(function (d) {
            setCampo(m.icms_aliquota, d.aliquota, true); setCampo(m.icms_cst_csosn, d.cst, true); setCampo(m.origem_mercadoria, d.origem);
            setCampo(m.cfop_entrada, d.cfop_entrada); setCampo(m.cfop_saida, d.cfop_saida);
            if (ctx.cest) setCampo(m.apuracao_icms, "st");
          });
      });
    },
    // CEST: escolhe pela descrição e o código e o segmento vêm sozinhos
    cest: function (ctx) {
      if (!ctx.nova || !window.fetch) return;
      var m = ctx.map, box = ctx.box;
      var campo = document.createElement("div"); campo.className = "o-field";
      campo.innerHTML = '<label>Buscar o CEST pela descrição</label><div class="o-field-widget"><input type="text" list="o-lista-cest" placeholder="Digite a descrição ou o código" autocomplete="off"></div>';
      box.insertBefore(campo, box.firstChild);
      var inp = $("input", campo), dl = document.getElementById("o-lista-cest");
      if (!dl) { dl = document.createElement("datalist"); dl.id = "o-lista-cest"; document.body.appendChild(dl); }
      var porRotulo = {};
      var carregar = window.__cestLista ? Promise.resolve(window.__cestLista) :
        fetch("/catalogo/api/cests", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (l) { window.__cestLista = l; return l; });
      carregar.then(function (lista) {
        dl.innerHTML = "";
        lista.forEach(function (c) { var o = document.createElement("option"); var rot = c.descricao + " — " + c.codigo_fmt; o.value = rot; dl.appendChild(o); porRotulo[rot] = c; });
      });
      inp.addEventListener("change", function () {
        var c = porRotulo[inp.value]; if (!c) return;
        setCampo(m.codigo, c.codigo, true); setCampo(m.descricao, c.descricao, true); setCampo(m.segmento, c.segmento, true);
        var idIn = $("input[type=hidden][name$='.id']", ctx.tr);
        if (idIn) {
          idIn.value = c.id;
          var lk = $("input[name$='.__link']", ctx.tr) || document.createElement("input");
          lk.type = "hidden"; lk.name = idIn.name.replace(/\.id$/, ".__link"); lk.value = "1"; idIn.parentNode.appendChild(lk);
        }
      });
    }
  };
  function abrirLinha(g, tr, nova) {
    if (!linhaDlg) {
      linhaDlg = document.createElement("dialog");
      linhaDlg.className = "o-modal o-linha";
      linhaDlg.innerHTML = '<header><h2 data-l-title></h2></header><div class="o-modal-body"><div class="o-linha-campos" data-l-campos></div></div>' +
        '<footer><button type="button" class="o-btn o-btn-primary" data-l-ok>Salvar</button><button type="button" class="o-btn o-btn-secondary" data-l-fechar>Fechar</button></footer>';
      document.body.appendChild(linhaDlg);
      $("[data-l-fechar]", linhaDlg).onclick = function () { linhaDlg.close(); };
    }
    var heads = $$("thead th", g), box = $("[data-l-campos]", linhaDlg), pares = [];
    linhaNova = nova ? { tr: tr, salvo: false, form: g.closest("form") } : null;
    box.innerHTML = "";
    $("[data-l-title]", linhaDlg).textContent = (g.dataset.gridTitle || "Linha");
    linhaDlg.dataset.devModel = g.dataset.childModel || ""; linhaDlg.dataset.devVtype = "form";
    Array.prototype.forEach.call(tr.children, function (td, i) {
      if (td.classList.contains("o-grid-del") || td.classList.contains("o-grid-open")) return;
      var rotulo = (heads[i] && heads[i].textContent.trim()) || "";
      var campo = document.createElement("div"); campo.className = "o-field";
      var lb = document.createElement("label"); lb.textContent = rotulo; campo.appendChild(lb);
      var wrap = document.createElement("div"); wrap.className = "o-field-widget";
      var ctrl = td.querySelector("input:not([type=hidden]),select,textarea");
      if (ctrl) {
        var c;
        if (ctrl.tagName === "SELECT") { c = ctrl.cloneNode(true); c.removeAttribute("name"); c.value = ctrl.value; }
        else { c = document.createElement("input"); c.type = ctrl.type; c.value = ctrl.value; if (ctrl.inputMode) c.inputMode = ctrl.inputMode; if (ctrl.type === "checkbox") c.checked = ctrl.checked; }
        c.disabled = ctrl.disabled; wrap.appendChild(c); pares.push([ctrl, c]);
      } else {
        var sp = document.createElement("span"); sp.className = "o-readonly"; sp.textContent = td.textContent.trim() || "—"; wrap.appendChild(sp);
      }
      campo.appendChild(wrap); box.appendChild(campo);
    });
    $("[data-l-ok]", linhaDlg).hidden = !pares.length;
    var regra = regrasLinha[(g.dataset.linhaRegra || "").replace(/_cest$/, "")];
    if (regra) {
      var mapa = {};
      pares.forEach(function (p) { mapa[(p[0].name || "").split(".").pop()] = p[1]; });
      regra({ map: mapa, box: box, tr: tr, nova: !!nova, cest: /cest/.test(g.dataset.grid || "") || g.dataset.linhaRegra === "icms_uf_cest" });
    }
    $("[data-l-ok]", linhaDlg).onclick = function () {
      if (linhaNova) linhaNova.salvo = true;
      pares.forEach(function (p) {
        if (p[0].type === "checkbox") p[0].checked = p[1].checked; else p[0].value = p[1].value;
        p[0].dispatchEvent(new Event("input", { bubbles: true })); p[0].dispatchEvent(new Event("change", { bubbles: true }));
      });
      linhaDlg.close();
    };
    linhaDlg.onclose = function () {                       // fechou uma linha nova sem salvar: ela some
      if (linhaNova && !linhaNova.salvo && linhaNova.tr.parentNode) { linhaNova.tr.remove(); if (linhaNova.form) linhaNova.form.dispatchEvent(new Event("change")); }
      linhaNova = null;
    };
    linhaDlg.showModal();
    var f1 = $("input:not([disabled]),select:not([disabled])", box); if (f1) f1.focus();
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("[data-row-open]");
    if (!b) return;
    ev.preventDefault();
    abrirLinha(b.closest("[data-grid]"), b.closest("tr"), false);
  });
  $$("[data-grid][data-modal-add]").forEach(function (g) { g.abrirLinha = function (tr, nova) { abrirLinha(g, tr, nova); }; });
  // PIS e COFINS têm o mesmo CST (um preenche o outro) e o CST de saída sugere o de entrada
  var CST_ENTRADA = { "01": "50", "02": "50", "03": "50", "04": "70", "05": "70", "06": "70", "07": "70", "08": "70", "09": "70", "49": "98", "99": "99" };
  document.addEventListener("change", function (ev) {
    var t = ev.target, m = t && t.name && /^(.*?)(pis|cofins)_cst_(saida|entrada)$/.exec(t.name);
    if (!m || !t.form) return;
    var get = function (n) { return t.form.elements[m[1] + n]; }, outro = get((m[2] === "pis" ? "cofins" : "pis") + "_cst_" + m[3]);
    if (outro) outro.value = t.value;
    if (m[3] === "saida" && CST_ENTRADA[t.value]) ["pis", "cofins"].forEach(function (x) { var e = get(x + "_cst_entrada"); if (e) e.value = CST_ENTRADA[t.value]; });
  });
  $$("[data-dialog-open]").forEach(function (b) {
    b.addEventListener("click", function () { var d = document.getElementById(b.dataset.dialogOpen); if (d && d.showModal) d.showModal(); });
  });
  $$("[data-dialog-close]").forEach(function (b) {
    b.addEventListener("click", function () { var d = b.closest("dialog"); if (d) d.close(); });
  });

  // Técnico › Modelos: clicar num campo abre a janela "Abrir: Campos" (carregada do servidor).
  var fdlg = document.getElementById("field-modal");
  function initTabs(root) {
    $$("[data-tabs]", root).forEach(function (nb) {
      var tabs = $$("[data-tab]", nb), pages = $$("[data-tab-page]", nb);
      var show = function (key) {
        tabs.forEach(function (t) { var on = t.dataset.tab === key; t.classList.toggle("active", on); t.setAttribute("aria-selected", on); });
        pages.forEach(function (p) { p.hidden = p.dataset.tabPage !== key; });
      };
      if (tabs[0]) show(tabs[0].dataset.tab);
      tabs.forEach(function (t) { t.addEventListener("click", function () { show(t.dataset.tab); }); });
    });
  }
  function openField(url) {
    if (!fdlg || !fdlg.showModal || !window.fetch) { window.location = url; return; }
    fetch(url + (url.indexOf("?") < 0 ? "?" : "&") + "modal=1", { credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var body = $("[data-field-modal-body]", fdlg);
        body.innerHTML = html;
        initTabs(body);
        if (window.MooduoPy) window.MooduoPy.mountAll();
        $$("[data-dialog-close]", body).forEach(function (b) { b.addEventListener("click", function () { fdlg.close(); }); });
        fdlg.showModal();
        var first = $("input[name=label]", body); if (first) first.focus();
      })
      .catch(function () { window.location = url; });
  }
  $$("[data-field-modal]").forEach(function (a) {
    a.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); openField(a.getAttribute("href")); });
  });
  // Locação: sugere a tarifa do bem sem salvar o contrato. O servidor continua validando e calculando no POST.
  $$("[data-child-model='loc.contrato_item']").forEach(function (grid) {
    var form = grid.closest("form");
    if (!form || !$("template[data-grid-template]", grid)) return;
    var linhas = new WeakMap();
    var get = function (row, nome) { return $("[name$='." + nome + "']", row); };
    var numero = function (v) {
      var s = String(v || "").trim();
      return Number(s.indexOf(",") < 0 ? s : s.replace(/\./g, "").replace(",", "."));
    };
    var moeda = function (n) { return n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" }); };
    function estado(row) {
      var e = linhas.get(row);
      if (e) return e;
      var bem = get(row, "bem_id"), valor = get(row, "valor_unitario"), per = get(row, "periodicidade");
      var qtd = get(row, "quantidade");
      if (!bem || !valor || !per || !qtd) return null;
      e = { bem: bem.value, seq: 0, manualValor: !!valor.value, manualPer: !!per.value, manualQtd: !!qtd.value };
      linhas.set(row, e);
      return e;
    }
    function calcular() {
      var soma = 0;
      $$("tbody tr", grid).forEach(function (row) {
        var bem = get(row, "bem_id"), qtd = get(row, "quantidade"), valor = get(row, "valor_unitario");
        if (!bem || !qtd || !valor) return;
        var total = $("[data-grid-ro='total']", row);
        var valido = bem.value && qtd.value.trim() && valor.value.trim() && !row.classList.contains("is-deleted");
        var n = valido ? numero(qtd.value) * numero(valor.value) : NaN;
        var centavos = Math.round(n * 100);
        if (Number.isFinite(centavos)) soma += centavos;
        if (total) total.textContent = Number.isFinite(centavos) ? moeda(centavos / 100) : "";
      });
      var total = $("[data-field-name='total']", form);
      if (total) total.textContent = moeda(soma / 100);
    }
    function atualizar(row, e) {
      var bem = get(row, "bem_id"), per = get(row, "periodicidade"), valor = get(row, "valor_unitario");
      var qtd = get(row, "quantidade"), seq = ++e.seq, id = bem.value;
      if (!e.manualValor) valor.value = "";
      if (!e.manualPer) per.value = "";
      if (id && !e.manualQtd && !qtd.value) qtd.value = "1";
      if (!id && !e.manualQtd) qtd.value = "";
      calcular();
      if (!id || !window.fetch) return;
      var url = "/locacao/bens/" + encodeURIComponent(id) + "/preenchimento";
      if (per.value) url += "?periodicidade=" + encodeURIComponent(per.value);
      fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { if (!r.ok) throw new Error(); return r.json(); })
        .then(function (d) {
          if (e.seq !== seq || bem.value !== id || !row.isConnected) return;
          if (!e.manualValor && d.valor_unitario != null) valor.value = String(d.valor_unitario).replace(".", ",");
          if (!e.manualPer && d.periodicidade) per.value = d.periodicidade;
          calcular();
        }).catch(function () { /* Sem prévia, permanecem a edição manual e a validação ao salvar. */ });
    }
    $$("tbody tr", grid).forEach(estado); // dados gravados contam como valores que não devemos sobrescrever
    grid.addEventListener("input", function (ev) {
      var row = ev.target.closest("tr"), nome = ev.target.name || "", e = row && estado(row);
      if (!e) return;
      if (nome.endsWith(".valor_unitario")) e.manualValor = true;
      if (nome.endsWith(".quantidade")) e.manualQtd = true;
      calcular();
    });
    form.addEventListener("change", function (ev) {
      $$("tbody tr", grid).forEach(function (row) {
        var bem = get(row, "bem_id");
        if (!bem) return;
        var e = linhas.get(row);
        if (!e) { e = estado(row); if (!e) return; e.bem = ""; }
        var per = get(row, "periodicidade");
        var mudouPer = ev.target === per;
        if (mudouPer) e.manualPer = !!per.value;
        if (e.bem !== bem.value || mudouPer) {
          e.bem = bem.value;
          atualizar(row, e);
        }
      });
      calcular();
    });
  });
  // Pedidos: subtotal da linha e totais (subtotal, desconto, valor final) recalculados enquanto digita.
  $$("form").forEach(function (f) {
    var grid = f.querySelector("[data-grid='item_ids']:not([data-child-model='loc.contrato_item'])");
    if (!grid || !grid.querySelector("[data-grid-ro='subtotal']") && !f.querySelector("[data-field-name='total']")) return;
    var num = function (v) { var n = parseFloat(String(v || "0").replace(/\./g, "").replace(",", ".")); return isNaN(n) ? 0 : n; };
    var brl = function (n) { return n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" }); };
    var put = function (name, v) { var el = f.querySelector("[data-field-name='" + name + "']"); if (el) el.textContent = brl(v); };
    var calc = function () {
      var bruto = 0, descItens = 0;
      $$("tbody tr", grid).forEach(function (tr) {
        if (tr.classList.contains("is-deleted") || tr.classList.contains("o-grid-empty")) return;
        var q = tr.querySelector("input[name$='.quantidade']"), p = tr.querySelector("input[name$='.preco_unitario']"), d = tr.querySelector("input[name$='.desconto']");
        if (!q || !p) return;
        var b = num(q.value) * num(p.value), dd = b * num(d && d.value) / 100;
        bruto += b; descItens += dd;
        var ro = tr.querySelector("[data-grid-ro='subtotal']"); if (ro) ro.textContent = brl(b - dd);
      });
      var dp = f.querySelector("input[name='desconto_percentual']"), base = bruto - descItens, descPed = base * num(dp && dp.value) / 100;
      put("subtotal", bruto); put("desconto_valor", descItens + descPed); put("total", base - descPed);
    };
    f.addEventListener("input", calc); f.addEventListener("change", calc);
  });
  // radio que troca de tela (ex.: Pessoa física x jurídica no cadastro de cliente)
  $$("[data-radio-goto]").forEach(function (r) {
    r.addEventListener("change", function () { if (r.checked) { window.__mooduoLeaving = true; window.location = r.dataset.radioGoto + encodeURIComponent(r.value); }
    });
  });
  // Grupo de tributação: antes de gravar, mostra os produtos que vão mudar.
  var affForm = $("form[data-affect-url]"), affDlg = document.getElementById("affect-modal");
  if (affForm && affDlg && affDlg.showModal && window.fetch) {
    affForm.addEventListener("submit", function (ev) {
      if (affForm.dataset.affectOk === "1") return;
      ev.preventDefault(); ev.stopImmediatePropagation();
      fetch(affForm.dataset.affectUrl, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
        if (!d.total) { affForm.dataset.affectOk = "1"; HTMLFormElement.prototype.submit.call(affForm); return; }
        var tb = $("[data-affect-lista]", affDlg); tb.innerHTML = "";
        d.itens.forEach(function (i) {
          var tr = document.createElement("tr"), a = document.createElement("td"), b = document.createElement("td");
          a.className = "mono"; a.textContent = i.codigo || ""; b.textContent = i.nome || ""; tr.appendChild(a); tr.appendChild(b); tb.appendChild(tr);
        });
        $("[data-affect-resumo]", affDlg).textContent = d.total + (d.total === 1 ? " produto usa" : " produtos usam") +
          " este grupo e " + (d.total === 1 ? "receberá" : "receberão") + " a tributação gravada." + (d.total > d.itens.length ? " Mostrando os primeiros " + d.itens.length + "." : "");
        affDlg.showModal();
      }).catch(function () { affForm.dataset.affectOk = "1"; HTMLFormElement.prototype.submit.call(affForm); });
    }, true);
    $("[data-affect-ok]", affDlg).addEventListener("click", function () {
      var b = this; b.disabled = true; b.textContent = "Aguarde…";
      affForm.dataset.affectOk = "1"; HTMLFormElement.prototype.submit.call(affForm);
    });
  }
  // Entrada de NF-e: o item abre numa janela (modal) em cima da nota.
  var idlg = document.getElementById("item-modal");
  function openItem(url) {
    if (!idlg || !idlg.showModal || !window.fetch) { window.location = url; return; }
    fetch(url + (url.indexOf("?") < 0 ? "?" : "&") + "modal=1", { credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var body = $("[data-item-modal-body]", idlg);
        body.innerHTML = html;
        initTabs(body);
        $$("[data-dialog-close]", body).forEach(function (b) { b.addEventListener("click", function () { idlg.close(); }); });
        bindSub(body);
        if (!idlg.open) idlg.showModal();
      })
      .catch(function () { window.location = url; });
  }
  // Formação de preço: margem e preço se recalculam. O último campo editado manda.
  function bindPreco(root) {
    var form = $("[data-preco-form]", root);
    if (!form) return;
    function num(s) {
      s = (s || "").trim();
      if (!s) return null;
      if (s.indexOf(",") >= 0) s = s.replace(/\./g, "").replace(",", ".");
      var n = Number(s);
      return isFinite(n) ? n : null;
    }
    function fmt(n) { return n.toFixed(2).replace(".", ","); }
    ["varejo", "atacado"].forEach(function (lado) {
      var custo = Number(form.getAttribute("data-custo-" + lado));
      var margem = $("[data-preco-lado='" + lado + "'][data-preco-papel='margem']", form);
      var preco = $("[data-preco-lado='" + lado + "'][data-preco-papel='preco']", form);
      var ancora = $("[name='ancora_" + lado + "']", form);
      if (!margem || !preco || !ancora || !custo) return;
      function recalc(papel) {
        ancora.value = papel;
        if (papel === "margem") {
          var m = num(margem.value);
          if (m === null) return;
          preco.value = fmt(custo * (1 + m / 100));
        } else {
          var p = num(preco.value);
          if (p === null) return;
          margem.value = fmt((p / custo - 1) * 100);
        }
      }
      margem.addEventListener("input", function () { recalc("margem"); });
      preco.addEventListener("input", function () { recalc("preco"); });
    });
  }
  // janela pequena (converter, preço) por cima da nota ou da janela do item
  var sdlg = document.getElementById("sub-modal");
  function openSub(url) {
    if (!sdlg || !sdlg.showModal || !window.fetch) { window.location = url; return; }
    fetch(url + (url.indexOf("?") < 0 ? "?" : "&") + "modal=1", { credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var body = $("[data-sub-body]", sdlg);
        body.innerHTML = html;
        bindPreco(body);
        $$("[data-dialog-close]", body).forEach(function (b) { b.addEventListener("click", function () { sdlg.close(); }); });
        if (!sdlg.open) sdlg.showModal();
        var f = $("input:not([type=hidden])", body); if (f) f.focus();
      });
  }
  function bindSub(root) {
    $$("[data-sub-url]", root).forEach(function (el) {
      el.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); openSub(el.dataset.subUrl); });
    });
  }
  bindSub(document);
  $$("[data-modal-url]").forEach(function (el) {
    el.addEventListener("click", function (ev) {
      if (el.tagName === "TR" && ev.target.closest("a,button,input,select,textarea,label")) return;
      ev.preventDefault(); ev.stopPropagation(); openItem(el.dataset.modalUrl);
    });
  });
  var autoItem = $("[data-modal-autoopen]");
  if (autoItem) openItem(autoItem.dataset.modalAutoopen);
  $$("[data-toggle-class]").forEach(function (b) {
    b.addEventListener("click", function () { var t = document.getElementById(b.dataset.toggleTarget); if (t) t.classList.toggle(b.dataset.toggleClass); });
  });
  var auto = $("[data-field-autoopen]");
  if (auto) openField(auto.dataset.fieldAutoopen);

  // Consulta de CNPJ (Receita) e CEP: widget="cnpj_lookup" / widget="cep_lookup" no arch.
  // Preenche só os campos vazios do formulário; se algum já tinha outro valor, oferece
  // "Atualizar com dados da Receita". lookup_map="chave_da_api:campo_do_form,…" troca nomes.
  var LK_KEYS = {
    cnpj: ["razao_social", "nome_fantasia", "cep", "logradouro", "numero", "complemento", "bairro", "municipio", "uf",
           "municipio_ibge", "telefone", "email", "regime_tributario"],
    cep: ["logradouro", "bairro", "municipio", "uf", "municipio_ibge", "complemento"]
  };
  var LK_TEXT = {
    cnpj: { busy: "Buscando dados na Receita…", ok: "Dados da Receita preenchidos", none: "Dados da Receita conferidos: nada para preencher.", over: "Atualizar com dados da Receita" },
    cep: { busy: "Buscando endereço…", ok: "Endereço preenchido", none: "Endereço conferido: nada para preencher.", over: "Usar o endereço do CEP" }
  };
  function lkMap(input) {
    var m = {};
    (input.dataset.lookupMap || "").split(",").forEach(function (p) {
      var kv = p.split(":"); if (kv.length === 2 && kv[0].trim()) m[kv[0].trim()] = kv[1].trim();
    });
    return m;
  }
  function lkDigits(v) { return (v || "").replace(/\D/g, ""); }
  function semAcento(t) {
    return (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/gi, "").toLowerCase();
  }
  function lkSet(el, val) {
    if (el.classList && el.classList.contains("o-rel")) {
      relEscolherNome(el, String(val));
      return true;
    }
    if (el.tagName === "SELECT") {
      var opt = Array.prototype.filter.call(el.options, function (o) {
        return o.value === val || o.value.toUpperCase() === String(val).toUpperCase();
      })[0];
      if (!opt) return false;
      el.value = opt.value;
    } else {
      el.value = val;
      if (el.dataset.lookup) el.dataset.lookupSkip = lkDigits(val);  // preenchido por outra consulta: não consulta de novo
    }
    el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true }));
    el.classList.add("o-lookup-filled"); setTimeout(function () { el.classList.remove("o-lookup-filled"); }, 1600);
    return true;
  }
  function lkUntouched(el) {  // valor ainda é o que veio com a página (padrão de um cadastro novo)
    if (el.classList && el.classList.contains("o-rel")) {
      var txt = $(".o-rel-input", el), hid = el.querySelector("input[type=hidden]");
      return !!txt && txt.value === txt.defaultValue && !!hid && hid.value === hid.defaultValue;
    }
    if (el.tagName === "SELECT") {
      var d = Array.prototype.filter.call(el.options, function (o) { return o.defaultSelected; })[0];
      return el.value === (d ? d.value : (el.options[0] && el.options[0].value));
    }
    return el.value === el.defaultValue;
  }
  function lkStatus(box, kind, html) {
    box.hidden = false; box.className = "o-lookup-status o-lookup-" + kind; box.innerHTML = html;
  }
  function lkEsc(t) { var d = document.createElement("div"); d.textContent = t == null ? "" : String(t); return d.innerHTML; }
  $$("input[data-lookup]").forEach(function (input) {
    var kind = input.dataset.lookup, need = kind === "cnpj" ? 14 : 8, form = input.form;
    var field = input.closest(".o-field-widget") || input.parentNode;
    var box = $("[data-lookup-status]", field), btn = $("[data-lookup-run]", field);
    var last = lkDigits(input.value), T = LK_TEXT[kind];
    function target(key, map) {
      var name = map[key] || key; if (name === "-" || !form) return null;
      var el = form.elements[name];
      if (el && !el.tagName && el.length) el = el[0];
      if (!el || el.disabled || el.readOnly) return null;
      if (el.closest && el.closest(".o-rel")) return el.closest(".o-rel");
      return el.type !== "hidden" ? el : null;
    }
    function run(force) {
      var v = lkDigits(input.value);
      if (v.length !== need) { if (force) lkStatus(box, "warn", lkEsc(kind === "cnpj" ? "Digite os 14 números do CNPJ." : "Digite os 8 números do CEP.")); return; }
      last = v;
      lkStatus(box, "busy", '<span class="spinner" aria-hidden="true"></span>' + lkEsc(T.busy));
      fetch("/api/br/" + kind + "/" + v, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.json().catch(function () { return { ok: false, tipo: "offline", mensagem: "" }; }); })
        .then(function (res) {
          if (lkDigits(input.value) !== v) return;
          if (!res.ok) {
            var msg = res.mensagem || (kind === "cnpj" ? "Sem internet ou a Receita não respondeu. Preencha os dados manualmente." : "Sem internet ou o serviço de CEP não respondeu. Preencha o endereço manualmente.");
            lkStatus(box, res.tipo === "invalido" ? "error" : "warn", lkEsc(msg)); return;
          }
          var d = res.dados, map = lkMap(input), filled = 0, diff = [], cidades = [];
          function lkApply(el, val) {
            var rel = el.classList && el.classList.contains("o-rel");
            var cur = (rel ? (($(".o-rel-input", el) || {}).value || "") : (el.value || "")).trim();
            var shown = rel ? cur : (el.tagName === "SELECT" && el.selectedIndex > 0 ? (el.options[el.selectedIndex].textContent || "").trim() : cur);
            if (shown.toUpperCase() === String(val).toUpperCase() || cur.toUpperCase() === String(val).toUpperCase()) return;
            if (!cur || (input.dataset.lookupNew && lkUntouched(el))) { if (lkSet(el, val)) filled++; }
            else if (!(el.name === "cep" && lkDigits(cur) === lkDigits(val))) diff.push([el, val]);
          }
          LK_KEYS[kind].forEach(function (k) {
            var val = d[k]; if (val === undefined || val === null || val === "") return;
            var el = target(k, map); if (!el) return;
            if (el.classList && el.classList.contains("o-rel")) { cidades.push([el, val]); return; }
            lkApply(el, val);
          });
          cidades.forEach(function (p) { lkApply(p[0], p[1]); });
          var html = '<span class="o-lookup-ok">' + lkEsc(filled ? T.ok + " (" + filled + (filled === 1 ? " campo)." : " campos).") : T.none) + "</span>";
          if (kind === "cnpj" && d.situacao && !d.ativa) html += ' <span class="o-badge o-badge-wait">Situação na Receita: ' + lkEsc(d.situacao) + "</span>";
          if (kind === "cnpj" && d.matriz_filial) html += ' <span class="o-tag">' + lkEsc(d.matriz_filial) + "</span>";
          if (diff.length) html += ' <button type="button" class="o-btn o-btn-link o-lookup-over">' + lkEsc(T.over) + " (" + diff.length + ")</button>";
          lkStatus(box, d.situacao && !d.ativa ? "warn" : "ok", html);
          var over = $(".o-lookup-over", box);
          if (over) over.addEventListener("click", function () {
            diff.forEach(function (p) { lkSet(p[0], p[1]); });
            lkStatus(box, "ok", '<span class="o-lookup-ok">' + lkEsc(T.ok + " (" + diff.length + (diff.length === 1 ? " campo atualizado)." : " campos atualizados).")) + "</span>");
          });
          var foc = input.dataset.lookupFocus && form && form.elements[input.dataset.lookupFocus];
          if (foc && foc.focus && filled) { foc.focus(); }
        })
        .catch(function () {
          lkStatus(box, "warn", lkEsc(kind === "cnpj" ? "Sem internet ou a Receita não respondeu. Preencha os dados manualmente." : "Sem internet ou o serviço de CEP não respondeu. Preencha o endereço manualmente."));
        });
    }
    input.addEventListener("input", function () {
      var v = lkDigits(input.value);
      if (input.dataset.lookupSkip !== undefined) {
        var skip = input.dataset.lookupSkip; delete input.dataset.lookupSkip;
        if (skip === v) { last = v; if (box) box.hidden = true; return; }
      }
      if (v.length === need && v !== last) run(false);
      else if (v.length !== need && box) box.hidden = true;
    });
    input.addEventListener("blur", function () { var v = lkDigits(input.value); if (v.length === need && v !== last) run(false); });
    input.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); run(true); } });
    if (btn) btn.addEventListener("click", function () { run(true); });
  });

  // Formulário: avisa antes de sair com alterações não salvas.
  $$("form[data-dirty-track]").forEach(function (f) {
    var dirty = false, buttons = $("[data-form-buttons]");
    var mark = function (ev) {
      // Um campo pode estar dentro da ficha visualmente, mas pertencer a outro form via form=.
      if (ev.target.form && ev.target.form !== f) return;
      dirty = true; if (buttons) buttons.classList.add("is-dirty");
    };
    f.addEventListener("input", mark); f.addEventListener("change", mark);
    f.addEventListener("submit", function () { dirty = false; });
    window.addEventListener("beforeunload", function (ev) { if (dirty && !window.__mooduoLeaving) { ev.preventDefault(); ev.returnValue = ""; } });
    $$("a", buttons || document.createElement("div")).forEach(function (a) { a.addEventListener("click", function () { dirty = false; }); });
  });

  // Descartar: abandona o que não foi salvo (nada é gravado nem apagado) e volta à tela anterior.
  // Veio de outra tela do sistema: volta no histórico (mantém busca, filtro e página). Senão: segue o href (a lista).
  $$("a[data-descartar]").forEach(function (a) {
    a.addEventListener("click", function (ev) {
      if (ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
      var ref = null;
      try { ref = document.referrer ? new URL(document.referrer) : null; } catch (e) { ref = null; }
      if (ref && ref.origin === location.origin && ref.pathname !== location.pathname && history.length > 1) {
        ev.preventDefault(); window.__mooduoLeaving = true; history.back();
      }
    });
  });
  // Confirmação apenas para ações destrutivas (form[data-confirm]).
  var dlg = document.getElementById("confirm-dialog");
  $$("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (ev) {
      if (f.dataset.confirmed === "1" || !dlg || !dlg.showModal) return;
      if (ev.submitter && ev.submitter.hasAttribute("data-no-confirm")) return;
      ev.preventDefault(); ev.stopImmediatePropagation();
      var pedeJust = f.dataset.justificativa === "1";
      var caixaJust = document.getElementById("confirm-justificativa-wrap");
      var campoJust = document.getElementById("confirm-justificativa");
      document.getElementById("confirm-title").textContent = f.dataset.confirmTitle || "Tem certeza?";
      document.getElementById("confirm-text").textContent = f.dataset.confirm;
      document.getElementById("confirm-ok").textContent = f.dataset.confirmOk || "Confirmar";
      if (caixaJust) caixaJust.hidden = !pedeJust;
      if (campoJust) campoJust.value = "";
      dlg.returnValue = "";
      dlg.showModal();
      dlg.addEventListener("close", function onClose() {
        dlg.removeEventListener("close", onClose);
        if (dlg.returnValue === "ok") {
          if (pedeJust && campoJust) {
            var inp = f.querySelector("input[name=justificativa]");
            if (inp) inp.value = campoJust.value;
          }
          f.dataset.confirmed = "1"; f.requestSubmit ? f.requestSubmit() : f.submit();
        }
      });
    }, true);
  });

  // Emissão fiscal (form[data-emitindo]): tela de espera até a resposta chegar. Sem notificação depois.
  // A tela nova (navegação interna ou voltar do navegador) nunca herda a espera da anterior.
  $$(".o-emitindo").forEach(function (t) { t.remove(); });
  window.addEventListener("pageshow", function () { $$(".o-emitindo").forEach(function (t) { t.remove(); }); });
  $$("form[data-emitindo]").forEach(function (f) {
    f.addEventListener("submit", function (ev) {
      if (ev.defaultPrevented) return;                  // a confirmação ainda não foi dada
      var tela = document.createElement("div");
      tela.className = "o-emitindo";
      tela.setAttribute("role", "status");
      tela.setAttribute("aria-live", "polite");
      tela.innerHTML = '<div class="o-emitindo-card"><span class="o-emitindo-giro" aria-hidden="true"></span><p></p></div>';
      tela.querySelector("p").textContent = f.dataset.emitindo;
      document.body.appendChild(tela);
    });
  });

  var nfcePrint = $("[data-nfce-print]");
  if (nfcePrint) {
    nfcePrint.querySelector("[data-nfce-print-no]").addEventListener("click", function () { nfcePrint.close(); });
    nfcePrint.querySelector("a").addEventListener("click", function () { nfcePrint.close(); });
    nfcePrint.showModal();
  }

  // Configurações: busca instantânea e destaque da seção visível na barra lateral.
  var sSearch = $("[data-settings-search]");
  if (sSearch) {
    var norm = function (t) { return (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); };
    var boxes = $$(".o-setting-box, [data-settings-search-item]");
    var tabs = $$("[data-settings-tab]");
    var sections = $$("[data-settings-section]");
    var setActive = function (key) {
      tabs.forEach(function (t) {
        var on = !t.hidden && t.dataset.settingsTab === key;
        t.classList.toggle("active", on);
        if (on) t.setAttribute("aria-current", "location"); else t.removeAttribute("aria-current");
      });
    };
    sSearch.addEventListener("input", function () {
      var q = norm(sSearch.value.trim()), any = false;
      boxes.forEach(function (b) {
        // Never hide validation errors while the user searches.
        b.hidden = !!q && !b.classList.contains("has-error") && norm(b.dataset.search).indexOf(q) < 0;
      });
      $$("[data-settings-group]").forEach(function (g) {
        // A group can contain only actions (e.g. no users), not just setting boxes.
        g.hidden = !!q && !$$(".o-setting-box, [data-settings-search-item]", g).some(function (b) { return !b.hidden; });
      });
      sections.forEach(function (s) {
        var vis = !q || $$("[data-settings-group]", s).some(function (g) { return !g.hidden; });
        s.hidden = !vis; any = any || vis;
        var tab = $("[data-settings-tab='" + s.dataset.settingsSection + "']"); if (tab) tab.hidden = !vis;
      });
      var empty = $("[data-settings-empty]"); if (empty) empty.hidden = !q || any;
      var selected = tabs.find(function (t) { return !t.hidden && t.classList.contains("active"); });
      if (!selected) {
        var first = tabs.find(function (t) { return !t.hidden; });
        setActive(first ? first.dataset.settingsTab : null);
      }
    });
    tabs.forEach(function (t) { t.addEventListener("click", function () { setActive(t.dataset.settingsTab); }); });
    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(function (entries) {
        var visible = entries.filter(function (e) { return e.isIntersecting && !e.target.hidden; });
        if (visible.length) {
          visible.sort(function (a, b) { return a.boundingClientRect.top - b.boundingClientRect.top; });
          setActive(visible[0].target.dataset.settingsSection);
        }
      }, { rootMargin: "-120px 0px -60% 0px" });
      sections.forEach(function (s) { io.observe(s); });
    }
  }

  // Indicador de sincronização: atualiza a cada 10 s, sem recarregar a página.
  var pill = document.getElementById("sync-pill");
  if (pill) {
    setInterval(function () {
      fetch("/api/sync-status", { credentials: "same-origin", mooduoBackground: true }).then(function (r) { return r.ok ? r.json() : null; })
        .then(function (s) {
          if (!s) return;
          pill.className = "o-sync o-sync-" + s.kind;
          pill.title = s.detail;
          pill.querySelector(".sync-text").textContent = s.title;
        }).catch(function () {
          // servidor fora do ar/reiniciando: só mostra no indicador, sem alarde (o wrapper de fetch não registra erro)
          pill.className = "o-sync o-sync-local";
          pill.title = "Sem resposta do servidor local agora. Tentando de novo em instantes.";
          pill.querySelector(".sync-text").textContent = "Reconectando…";
        });
    }, 10000);
  }

  // Colunas opcionais (como no Odoo): o botão no fim do cabeçalho de toda lista e grade escolhe quais colunas aparecem.
  // A escolha fica guardada neste navegador, por tela.
  var COLPICK_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h10"/><path d="M18 7h2"/><circle cx="16" cy="7" r="2"/><path d="M4 17h2"/><path d="M10 17h10"/><circle cx="8" cy="17" r="2"/></svg>';
  var colPanel = null;
  function colStoreKey(table, i) {
    var g = table.closest("[data-grid]");
    return "mooduoCols:" + location.pathname.replace(/[0-9a-f]{8}-[0-9a-f-]{27}/g, "id") + ":" + (g ? g.dataset.grid : "lista" + i);
  }
  function colFechar() { if (colPanel) { colPanel.remove(); colPanel = null; } }
  function colAplicar(table, ocultas) {
    Array.prototype.forEach.call(table.rows, function (tr) {
      if (tr.classList.contains("o-grid-empty") || tr.classList.contains("o-group-header")) return;
      Array.prototype.forEach.call(tr.cells, function (c, i) { c.style.display = ocultas[i] ? "none" : ""; });
    });
  }
  $$("table.o-list, table.o-grid-table").forEach(function (table, ti) {
    var head = table.tHead && table.tHead.rows[0];
    if (!head || head.cells.length < 3 || head.querySelector(".o-colpick")) return;
    var cols = [];
    Array.prototype.forEach.call(head.cells, function (th, i) {
      var nome = th.textContent.trim();
      if (!nome || th.classList.contains("o-list-select") || th.classList.contains("o-grid-del") || th.classList.contains("o-grid-open")) return;
      cols.push({ i: i, nome: nome });
    });
    if (cols.length < 2) return;
    var key = colStoreKey(table, ti), ocultas = {};
    var guardado = null;
    try { guardado = localStorage.getItem(key); } catch (e) { /* sem storage */ }
    if (guardado === null) {                                // primeira vez: colunas opcionais (fiscais) começam escondidas
      cols.forEach(function (c) { if (head.cells[c.i].classList.contains("o-col-fiscal")) ocultas[c.i] = true; });
    } else {
      try { (JSON.parse(guardado) || []).forEach(function (n) { cols.forEach(function (c) { if (c.nome === n) ocultas[c.i] = true; }); }); } catch (e) { /* ignora */ }
    }
    var host = head.cells[head.cells.length - 1];
    var btn = document.createElement("button");
    btn.type = "button"; btn.className = "o-colpick"; btn.title = "Colunas opcionais"; btn.setAttribute("aria-label", "Colunas opcionais");
    btn.innerHTML = COLPICK_ICON;
    host.classList.add("o-colpick-host"); host.appendChild(btn);
    colAplicar(table, ocultas);
    var body = table.tBodies[0];
    if (body && window.MutationObserver) new MutationObserver(function () { colAplicar(table, ocultas); }).observe(body, { childList: true });
    btn.addEventListener("click", function (ev) {
      ev.preventDefault(); ev.stopPropagation();
      var abriu = colPanel && colPanel.__btn === btn;
      colFechar();
      if (abriu) return;
      colPanel = document.createElement("div");
      colPanel.className = "o-colpick-panel"; colPanel.__btn = btn;
      cols.forEach(function (c) {
        var lb = document.createElement("label"), cb = document.createElement("input");
        cb.type = "checkbox"; cb.checked = !ocultas[c.i];
        cb.addEventListener("change", function () {
          if (cb.checked) delete ocultas[c.i]; else ocultas[c.i] = true;
          colAplicar(table, ocultas);
          try { localStorage.setItem(key, JSON.stringify(cols.filter(function (x) { return ocultas[x.i]; }).map(function (x) { return x.nome; }))); } catch (e) { /* sem storage */ }
        });
        lb.appendChild(cb); lb.appendChild(document.createTextNode(" " + c.nome)); colPanel.appendChild(lb);
      });
      document.body.appendChild(colPanel);
      var r = btn.getBoundingClientRect();
      colPanel.style.top = (r.bottom + 4) + "px";
      colPanel.style.left = Math.max(8, Math.min(window.innerWidth - colPanel.offsetWidth - 8, r.right - colPanel.offsetWidth)) + "px";
    });
  });
  document.addEventListener("click", function (ev) { if (colPanel && !ev.target.closest(".o-colpick-panel")) colFechar(); });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") colFechar(); });
})();

// Foto/imagem do registro: mostra a escolhida na hora (vai para o servidor ao salvar).
document.addEventListener('change', (ev) => {
  const inp = ev.target.closest && ev.target.closest('[data-image-input]');
  if (!inp || !inp.files || !inp.files[0]) return;
  const box = inp.closest('.o-image');
  let img = box.querySelector('img');
  if (!img) { img = document.createElement('img'); img.alt = ''; box.prepend(img); }
  img.src = URL.createObjectURL(inp.files[0]);
  box.classList.add('has-image');
  const empty = box.querySelector('.o-image-empty'); if (empty) empty.remove();
});

if (window.MooduoPy) window.MooduoPy.mountAll();

// Exportar dados: campos disponíveis, campos escolhidos, modelo salvo.
(function () {
  var dadosEl = document.getElementById("io-dados");
  var form = document.querySelector("[data-io-export]");
  if (!dadosEl || !form) return;
  // Lista sem pacote de exportação (iod vazio: tela que desliga o exportar, módulo de importação ausente) deixa o
  // <script id="io-dados"> vazio: sem dados não há o que montar, e JSON.parse("") derrubaria o resto do arquivo.
  var dados;
  try { dados = JSON.parse(dadosEl.textContent || "null"); } catch (e) { dados = null; }
  if (!dados || typeof dados !== "object") return;
  var disp = form.querySelector("[data-io-disponiveis]");
  var escolhidos = form.querySelector("[data-io-escolhidos]");
  var molde = document.getElementById("io-linha");
  var aviso = form.querySelector("[data-io-aviso]");
  var sel = form.querySelector("[data-io-modelo]");
  var compat = form.querySelector("[data-io-compat]");
  var porPath = {};

  function indexar(lista) {
    (lista || []).forEach(function (c) {
      porPath[c.path] = c;
      if (c.children && c.children.length) indexar(c.children);
    });
  }
  indexar(dados.campos);

  function linhaDisp(c, filho) {
    var li = document.createElement("li");
    li.dataset.label = ((c.rotulo || c.label) + " " + c.tecnico).toLowerCase();
    var row = document.createElement("div");
    row.className = "o-export-row" + (filho ? " is-child" : "");
    var abertoBtn = document.createElement(c.children && c.children.length ? "button" : "span");
    abertoBtn.className = "o-export-open" + (c.children && c.children.length ? "" : " is-empty");
    if (c.children && c.children.length) {
      abertoBtn.type = "button";
      abertoBtn.textContent = "›";
      abertoBtn.setAttribute("aria-expanded", "false");
      abertoBtn.setAttribute("aria-label", "Abrir " + c.label);
      abertoBtn.addEventListener("click", function () {
        var ul = li.querySelector(":scope > ul");
        var abrir = ul.hidden;
        ul.hidden = !abrir;
        abertoBtn.classList.toggle("is-open", abrir);
        abertoBtn.setAttribute("aria-expanded", abrir ? "true" : "false");
      });
    }
    row.appendChild(abertoBtn);
    var nome = document.createElement("span");
    nome.className = "o-export-nome";
    nome.appendChild(document.createTextNode(c.label + " "));
    var pequeno = document.createElement("small");
    pequeno.textContent = c.tecnico;
    nome.appendChild(pequeno);
    row.appendChild(nome);
    var add = document.createElement("button");
    add.type = "button";
    add.className = "o-export-add";
    add.dataset.path = c.path;
    add.textContent = "+";
    add.setAttribute("aria-label", "Adicionar " + (c.rotulo || c.label));
    row.appendChild(add);
    li.appendChild(row);
    if (c.children && c.children.length) {
      var ul = document.createElement("ul");
      ul.hidden = true;
      c.children.forEach(function (ch) { ul.appendChild(linhaDisp(ch, true)); });
      li.appendChild(ul);
    }
    return li;
  }
  (dados.campos || []).forEach(function (c) { disp.appendChild(linhaDisp(c, false)); });

  function jaTem(path) {
    return Array.prototype.some.call(escolhidos.children, function (li) { return li.dataset.path === path; });
  }
  function adicionar(path, noInicio) {
    var c = porPath[path];
    if (!c || jaTem(path)) return;
    var li = molde.content.firstElementChild.cloneNode(true);
    li.dataset.path = path;
    li.querySelector(".o-export-rotulo").textContent = c.rotulo || c.label;
    li.querySelector("[data-io-tirar]").setAttribute("aria-label", "Tirar " + (c.rotulo || c.label));
    if (noInicio && escolhidos.firstChild) escolhidos.insertBefore(li, escolhidos.firstChild);
    else escolhidos.appendChild(li);
  }
  function preencher(paths) {
    escolhidos.innerHTML = "";
    (paths || []).forEach(function (p) { adicionar(p); });
  }
  preencher(dados.padrao);

  disp.addEventListener("click", function (ev) {
    var b = ev.target.closest("[data-path]");
    if (b && disp.contains(b)) adicionar(b.dataset.path);
  });
  escolhidos.addEventListener("click", function (ev) {
    var b = ev.target.closest("[data-io-tirar]");
    if (b) b.closest("li").remove();
  });

  form.querySelector("[data-io-busca]").addEventListener("input", function (ev) {
    var q = ev.target.value.trim().toLowerCase();
    disp.querySelectorAll(":scope > li").forEach(function (li) {
      var self = li.dataset.label.indexOf(q) >= 0;
      var filho = false;
      li.querySelectorAll(":scope > ul > li").forEach(function (ch) {
        var ok = !q || ch.dataset.label.indexOf(q) >= 0 || self;
        ch.hidden = !ok;
        if (q && ch.dataset.label.indexOf(q) >= 0) filho = true;
      });
      li.hidden = !!(q && !self && !filho);
      var ul = li.querySelector(":scope > ul");
      if (ul && (filho || (self && q))) ul.hidden = false;
    });
  });

  var arrastando = null;
  escolhidos.addEventListener("dragstart", function (ev) {
    var li = ev.target.closest("li");
    if (!li) return;
    arrastando = li;
    ev.dataTransfer.effectAllowed = "move";
  });
  escolhidos.addEventListener("dragover", function (ev) {
    if (!arrastando) return;
    ev.preventDefault();
    var li = ev.target.closest("li");
    if (!li || li === arrastando) return;
    var r = li.getBoundingClientRect();
    escolhidos.insertBefore(arrastando, ev.clientY > r.top + r.height / 2 ? li.nextSibling : li);
  });
  escolhidos.addEventListener("dragend", function () { arrastando = null; });

  function mostrar(texto, erro) {
    aviso.hidden = !texto;
    aviso.textContent = texto || "";
    aviso.classList.toggle("is-erro", !!erro);
  }
  function opcaoModelo(m) {
    var o = document.createElement("option");
    o.value = m.id;
    o.textContent = m.nome;
    o.dataset.campos = JSON.stringify(m.campos || []);
    o.dataset.compat = m.compativel ? "1" : "0";
    o.dataset.formato = m.formato || "xlsx";
    sel.appendChild(o);
    return o;
  }
  (dados.modelos || []).forEach(opcaoModelo);
  function syncApagar() { form.querySelector("[data-io-apagar]").hidden = !sel.value; }
  sel.addEventListener("change", function () {
    syncApagar();
    var o = sel.selectedOptions[0];
    if (!o || !o.dataset.campos) return;
    preencher(JSON.parse(o.dataset.campos));
    compat.checked = o.dataset.compat === "1";
    form.querySelectorAll("[data-io-fmt]").forEach(function (r) { r.checked = r.value === (o.dataset.formato || "xlsx"); });
    mostrar("");
  });
  compat.addEventListener("change", function () { if (compat.checked) adicionar("id", true); });

  function pathsEscolhidos() {
    return Array.prototype.map.call(escolhidos.querySelectorAll(":scope > li"), function (li) { return li.dataset.path; });
  }
  form.querySelector("[data-io-salvar]").addEventListener("click", function () {
    var atual = sel.selectedOptions[0];
    var nome = window.prompt("Nome do modelo", atual && atual.value ? atual.textContent : "");
    if (!nome || !nome.trim()) return;
    var paths = pathsEscolhidos();
    if (!paths.length) { mostrar("Escolha ao menos um campo antes de salvar o modelo.", true); return; }
    var fmt = form.querySelector("[data-io-fmt]:checked");
    fetch(dados.salvar, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({nome: nome.trim(), campos: paths, compativel: !!compat.checked, formato: fmt ? fmt.value : "xlsx"})
    }).then(function (r) { return r.json().then(function (j) { return {ok: r.ok, corpo: j}; }); })
      .then(function (res) {
        if (!res.ok) { mostrar(res.corpo.erro || "Não foi possível salvar o modelo.", true); return; }
        var existente = null;
        Array.prototype.forEach.call(sel.options, function (o) { if (o.textContent === res.corpo.nome) existente = o; });
        if (existente) {
          existente.value = res.corpo.id;
          existente.dataset.campos = JSON.stringify(res.corpo.campos);
          existente.dataset.compat = res.corpo.compativel ? "1" : "0";
          existente.dataset.formato = res.corpo.formato;
          sel.value = res.corpo.id;
        } else {
          sel.value = opcaoModelo(res.corpo).value;
        }
        syncApagar();
        mostrar("Modelo salvo.");
      }).catch(function () { mostrar("Não foi possível salvar o modelo.", true); });
  });
  form.querySelector("[data-io-apagar]").addEventListener("click", function () {
    if (!sel.value) return;
    var nome = sel.selectedOptions[0].textContent;
    if (!window.confirm("Apagar o modelo " + nome + "?")) return;
    fetch(dados.salvar, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({apagar: sel.value})
    }).then(function (r) { return r.json().then(function (j) { return {ok: r.ok, corpo: j}; }); })
      .then(function (res) {
        if (!res.ok) { mostrar(res.corpo.erro || "Não foi possível apagar o modelo.", true); return; }
        sel.selectedOptions[0].remove();
        sel.value = "";
        syncApagar();
        mostrar("Modelo apagado.");
      }).catch(function () { mostrar("Não foi possível apagar o modelo.", true); });
  });

  form.addEventListener("submit", function (ev) {
    form.querySelectorAll("input[name=campos], input[name=ids]").forEach(function (n) { n.remove(); });
    var paths = pathsEscolhidos();
    if (!paths.length) {
      ev.preventDefault();
      mostrar("Escolha ao menos um campo para exportar.", true);
      return;
    }
    paths.forEach(function (p) {
      var inp = document.createElement("input");
      inp.type = "hidden"; inp.name = "campos"; inp.value = p;
      form.appendChild(inp);
    });
    document.querySelectorAll("#bulk-form input[name=ids]:checked").forEach(function (c) {
      var inp = document.createElement("input");
      inp.type = "hidden"; inp.name = "ids"; inp.value = c.value;
      form.appendChild(inp);
    });
  });
})();

/* Celular: a lista vira cartões com o rótulo da coluna acima do valor (CSS .o-list td[data-label]).
   As listas montadas à mão (fiscal, extrato, serviços…) não trazem data-label: copia do cabeçalho. */
(function () {
  "use strict";
  function rotular() {
    document.querySelectorAll("table.o-list").forEach(function (t) {
      var ths = t.querySelectorAll("thead th");
      if (!ths.length) return;
      var rotulos = Array.prototype.map.call(ths, function (th) { return th.textContent.trim(); });
      t.querySelectorAll("tbody tr").forEach(function (tr) {
        if (tr.classList.contains("o-group-header")) return;
        Array.prototype.forEach.call(tr.children, function (td, i) {
          if (td.tagName === "TD" && !td.dataset.label && rotulos[i]) td.dataset.label = rotulos[i];
        });
      });
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", rotular);
  else rotular();
  document.addEventListener("mooduo:tela", rotular);
})();
