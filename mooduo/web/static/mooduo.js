// Mooduo — comportamentos do cliente web (sem framework)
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

  // Dropdowns <details>: fecha ao clicar fora, ao abrir outro ou com Esc.
  var drops = $$("details[data-dropdown]");
  drops.forEach(function (d) {
    d.addEventListener("toggle", function () {
      if (d.open) drops.forEach(function (o) { if (o !== d) o.open = false; });
    });
  });
  document.addEventListener("click", function (ev) {
    drops.forEach(function (d) { if (d.open && !d.contains(ev.target)) d.open = false; });
    $$("[data-searchview]").forEach(function (sv) {
      if (!sv.contains(ev.target)) togglePanel(sv, false);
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
          if (rm) window.location.href = rm.href;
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
      window.location.href = tr.dataset.href;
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
      bulk.dataset.confirmTitle = bulk.dataset.confirmTitle.replace(/^Arquivar( \d+)?/, "Arquivar " + n);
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
    });
    g.addEventListener("change", function (ev) {
      if (ev.target.matches("[data-grid-del]")) ev.target.closest("tr").classList.toggle("is-deleted", ev.target.checked);
    });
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
        $$("[data-dialog-close]", body).forEach(function (b) { b.addEventListener("click", function () { fdlg.close(); }); });
        fdlg.showModal();
        var first = $("input[name=label]", body); if (first) first.focus();
      })
      .catch(function () { window.location = url; });
  }
  $$("[data-field-modal]").forEach(function (a) {
    a.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); openField(a.getAttribute("href")); });
  });
  $$("[data-toggle-class]").forEach(function (b) {
    b.addEventListener("click", function () { var t = document.getElementById(b.dataset.toggleTarget); if (t) t.classList.toggle(b.dataset.toggleClass); });
  });
  var auto = $("[data-field-autoopen]");
  if (auto) openField(auto.dataset.fieldAutoopen);

  // Formulário: avisa antes de sair com alterações não salvas.
  $$("form[data-dirty-track]").forEach(function (f) {
    var dirty = false, buttons = $("[data-form-buttons]");
    var mark = function () { dirty = true; if (buttons) buttons.classList.add("is-dirty"); };
    f.addEventListener("input", mark); f.addEventListener("change", mark);
    f.addEventListener("submit", function () { dirty = false; });
    window.addEventListener("beforeunload", function (ev) { if (dirty) { ev.preventDefault(); ev.returnValue = ""; } });
    $$("a", buttons || document.createElement("div")).forEach(function (a) { a.addEventListener("click", function () { dirty = false; }); });
  });

  // Confirmação apenas para ações destrutivas (form[data-confirm]).
  var dlg = document.getElementById("confirm-dialog");
  $$("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (ev) {
      if (f.dataset.confirmed === "1" || !dlg || !dlg.showModal) return;
      if (ev.submitter && ev.submitter.hasAttribute("data-no-confirm")) return;
      ev.preventDefault(); ev.stopImmediatePropagation();
      document.getElementById("confirm-title").textContent = f.dataset.confirmTitle || "Tem certeza?";
      document.getElementById("confirm-text").textContent = f.dataset.confirm;
      document.getElementById("confirm-ok").textContent = f.dataset.confirmOk || "Confirmar";
      dlg.returnValue = "";
      dlg.showModal();
      dlg.addEventListener("close", function onClose() {
        dlg.removeEventListener("close", onClose);
        if (dlg.returnValue === "ok") { f.dataset.confirmed = "1"; f.requestSubmit ? f.requestSubmit() : f.submit(); }
      });
    }, true);
  });

  // Configurações: busca instantânea e destaque da seção visível na barra lateral.
  var sSearch = $("[data-settings-search]");
  if (sSearch) {
    var norm = function (t) { return (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); };
    var boxes = $$(".o-setting-box");
    sSearch.addEventListener("input", function () {
      var q = norm(sSearch.value.trim()), any = false;
      boxes.forEach(function (b) { b.hidden = !!q && norm(b.dataset.search).indexOf(q) < 0; });
      $$("[data-settings-group]").forEach(function (g) { g.hidden = !$$(".o-setting-box", g).some(function (b) { return !b.hidden; }); });
      $$("[data-settings-section]").forEach(function (s) {
        var vis = $$("[data-settings-group]", s).some(function (g) { return !g.hidden; });
        s.hidden = !vis; any = any || vis;
        var tab = $("[data-settings-tab='" + s.dataset.settingsSection + "']"); if (tab) tab.hidden = !vis;
      });
      var empty = $("[data-settings-empty]"); if (empty) empty.hidden = any;
    });
    var tabs = $$("[data-settings-tab]");
    var setActive = function (key) { tabs.forEach(function (t) { t.classList.toggle("active", t.dataset.settingsTab === key); }); };
    tabs.forEach(function (t) { t.addEventListener("click", function () { setActive(t.dataset.settingsTab); }); });
    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) { if (e.isIntersecting) setActive(e.target.dataset.settingsSection); });
      }, { rootMargin: "-120px 0px -60% 0px" });
      $$("[data-settings-section]").forEach(function (s) { io.observe(s); });
    }
  }

  // Indicador de sincronização: atualiza a cada 10 s, sem recarregar a página.
  var pill = document.getElementById("sync-pill");
  var ICON = { ok: "cloud-check", syncing: "refresh-cw", local: "cloud-off", error: "alert" };
  if (pill) {
    setInterval(function () {
      fetch("/api/sync-status", { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; })
        .then(function (s) {
          if (!s) return;
          pill.className = "o-sync o-sync-" + s.kind;
          pill.title = s.detail;
          pill.querySelector(".sync-text").textContent = s.title;
          pill.dataset.icon = ICON[s.kind] || "alert";
        }).catch(function () {});
    }, 10000);
  }
})();
