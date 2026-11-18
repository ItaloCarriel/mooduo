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
        if (!isLog && navigator.onLine !== false && !(err && err.name === "AbortError")) {
          report({ kind: "fetch", message: method + " " + url + " falhou: " + (err && err.message || err),
                   fetch: { url: url, method: method, status: 0 } });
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
        el.hidden = p[1].split("|").indexOf(value(p[0])) < 0;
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
    });
    g.addEventListener("change", function (ev) {
      if (ev.target.matches("[data-grid-del]")) ev.target.closest("tr").classList.toggle("is-deleted", ev.target.checked);
    });
  });
  // Grades com busca: "Adicionar linha" abre uma janela para filtrar e marcar vários registros de uma vez.
  var pickDlg = null;
  function pickerDialog() {
    if (pickDlg) return pickDlg;
    pickDlg = document.createElement("dialog");
    pickDlg.className = "o-modal o-modal-wide o-picker";
    pickDlg.innerHTML = '<header><h2 data-pk-title></h2></header><div class="o-modal-body">' +
      '<input type="search" data-pk-q placeholder="Buscar por código ou descrição" aria-label="Buscar" style="width:100%;margin-bottom:8px">' +
      '<div class="o-grid" style="max-height:48vh;overflow:auto"><table class="o-grid-table"><thead><tr><th style="width:32px"><input type="checkbox" data-pk-all aria-label="Marcar todos"></th><th>Registro</th><th data-pk-subh></th></tr></thead><tbody data-pk-body></tbody></table></div>' +
      '<div class="o-pk-more"><button type="button" class="o-btn o-btn-link" data-pk-more hidden>Carregar mais</button> <small class="o-muted" data-pk-count></small></div></div>' +
      '<footer><button type="button" class="o-btn o-btn-primary" data-pk-ok>Selecionar</button><button type="button" class="o-btn o-btn-secondary" data-pk-cancel>Cancelar</button></footer>';
    document.body.appendChild(pickDlg);
    return pickDlg;
  }
  $$("[data-grid-pick]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var g = btn.closest("[data-grid]"), tpl = $("template[data-grid-template]", g), body = $("tbody", g);
      var col = btn.dataset.gridPick, model = btn.dataset.pickModel, sub = btn.dataset.pickSub || "";
      var dlg = pickerDialog(), tb = $("[data-pk-body]", dlg), q = $("[data-pk-q]", dlg), more = $("[data-pk-more]", dlg);
      var offset = 0, picked = {}, timer = null;
      $("[data-pk-title]", dlg).textContent = "Adicionar: " + (btn.dataset.pickTitle || "registros");
      $("[data-pk-subh]", dlg).textContent = sub ? "NCM" : "";
      q.value = ""; tb.innerHTML = ""; $("[data-pk-all]", dlg).checked = false;
      function jaNaGrade() {
        var s = {}; $$("input[data-col=" + col + "]", g).forEach(function (i) {
          var del = i.closest("tr").querySelector("[data-grid-del]"); if (i.value && !(del && del.checked)) s[i.value] = 1; });
        return s;
      }
      function carregar(zerar) {
        if (zerar) { offset = 0; tb.innerHTML = ""; }
        var url = "/selecionar/" + model + "?q=" + encodeURIComponent(q.value) + "&offset=" + offset + (sub ? "&sub=" + sub : "");
        fetch(url, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
          var ja = jaNaGrade();
          d.itens.forEach(function (it) {
            var tr = document.createElement("tr"), c1 = document.createElement("td"), c2 = document.createElement("td"), c3 = document.createElement("td");
            var cb = document.createElement("input"); cb.type = "checkbox"; cb.value = it.id;
            if (ja[it.id]) { cb.checked = true; cb.disabled = true; } else if (picked[it.id]) cb.checked = true;
            cb.addEventListener("change", function () { if (cb.checked) picked[it.id] = it; else delete picked[it.id]; });
            c1.appendChild(cb); c2.textContent = it.label + (ja[it.id] ? "  (já está na lista)" : ""); c3.textContent = it.sub || "";
            tr.appendChild(c1); tr.appendChild(c2); tr.appendChild(c3); tr.style.cursor = "pointer";
            tr.addEventListener("click", function (ev) { if (ev.target !== cb && !cb.disabled) { cb.checked = !cb.checked; cb.dispatchEvent(new Event("change")); } });
            tb.appendChild(tr);
          });
          offset += d.itens.length; more.hidden = offset >= d.total;
          $("[data-pk-count]", dlg).textContent = d.total ? (Math.min(offset, d.total) + " de " + d.total) : "Nada encontrado.";
        });
      }
      q.oninput = function () { clearTimeout(timer); timer = setTimeout(function () { carregar(true); }, 250); };
      more.onclick = function () { carregar(false); };
      $("[data-pk-all]", dlg).onchange = function () {
        var on = this.checked; $$("input[type=checkbox]", tb).forEach(function (cb) { if (!cb.disabled && cb.checked !== on) { cb.checked = on; cb.dispatchEvent(new Event("change")); } });
      };
      $("[data-pk-cancel]", dlg).onclick = function () { dlg.close(); };
      $("[data-pk-ok]", dlg).onclick = function () {
        var ids = Object.keys(picked); var empty = $(".o-grid-empty", g); if (empty && ids.length) empty.remove();
        ids.forEach(function (id) {
          var i = parseInt(g.dataset.next || "0", 10); g.dataset.next = i + 1;
          var holder = document.createElement("tbody"); holder.innerHTML = tpl.innerHTML.split("__IDX__").join(String(i));
          var tr = holder.firstElementChild;
          $("input[data-col=" + col + "]", tr).value = id;
          $("[data-pick-label=" + col + "]", tr).textContent = picked[id].label;
          var other = $$("[data-pick-label]", tr).filter(function (s) { return s.dataset.pickLabel !== col; })[0];
          if (other) other.textContent = picked[id].sub || "—";
          body.appendChild(tr);
        });
        var f = g.closest("form"); if (f) f.dispatchEvent(new Event("change"));
        dlg.close();
      };
      dlg.showModal(); carregar(true); q.focus();
    });
  });
  // Grades com row_modal: o lápis da linha abre uma janela com todos os campos dela (editáveis se a fatura é rascunho).
  var linhaDlg = null;
  function abrirLinha(g, tr) {
    if (!linhaDlg) {
      linhaDlg = document.createElement("dialog");
      linhaDlg.className = "o-modal o-linha";
      linhaDlg.innerHTML = '<header><h2 data-l-title></h2></header><div class="o-modal-body"><div class="o-linha-campos" data-l-campos></div></div>' +
        '<footer><button type="button" class="o-btn o-btn-primary" data-l-ok>Salvar</button><button type="button" class="o-btn o-btn-secondary" data-l-fechar>Fechar</button></footer>';
      document.body.appendChild(linhaDlg);
      $("[data-l-fechar]", linhaDlg).onclick = function () { linhaDlg.close(); };
    }
    var heads = $$("thead th", g), box = $("[data-l-campos]", linhaDlg), pares = [];
    box.innerHTML = "";
    $("[data-l-title]", linhaDlg).textContent = (g.dataset.gridTitle || "Linha");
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
    $("[data-l-ok]", linhaDlg).onclick = function () {
      pares.forEach(function (p) {
        if (p[0].type === "checkbox") p[0].checked = p[1].checked; else p[0].value = p[1].value;
        p[0].dispatchEvent(new Event("input", { bubbles: true })); p[0].dispatchEvent(new Event("change", { bubbles: true }));
      });
      linhaDlg.close();
    };
    linhaDlg.showModal();
    var f1 = $("input:not([disabled]),select:not([disabled])", box); if (f1) f1.focus();
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("[data-row-open]");
    if (!b) return;
    ev.preventDefault();
    abrirLinha(b.closest("[data-grid]"), b.closest("tr"));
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
  // Pedidos: subtotal da linha e totais (subtotal, desconto, valor final) recalculados enquanto digita.
  $$("form").forEach(function (f) {
    var grid = f.querySelector("[data-grid='item_ids']");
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
  // janela pequena (converter, preço) por cima da nota ou da janela do item
  var sdlg = document.getElementById("sub-modal");
  function openSub(url) {
    if (!sdlg || !sdlg.showModal || !window.fetch) { window.location = url; return; }
    fetch(url + (url.indexOf("?") < 0 ? "?" : "&") + "modal=1", { credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var body = $("[data-sub-body]", sdlg);
        body.innerHTML = html;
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
  function lkSet(el, val) {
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
      return el && el.tagName && !el.disabled && !el.readOnly && el.type !== "hidden" ? el : null;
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
          var d = res.dados, map = lkMap(input), filled = 0, diff = [];
          LK_KEYS[kind].forEach(function (k) {
            var val = d[k]; if (val === undefined || val === null || val === "") return;
            var el = target(k, map); if (!el) return;
            var cur = (el.value || "").trim();
            if (!cur || (input.dataset.lookupNew && lkUntouched(el))) { if (cur.toUpperCase() !== String(val).toUpperCase() && lkSet(el, val)) filled++; }
            else if (cur.toUpperCase() !== String(val).toUpperCase() && !(k === "cep" && lkDigits(cur) === lkDigits(val))) diff.push([el, val]);
          });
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
    var mark = function () { dirty = true; if (buttons) buttons.classList.add("is-dirty"); };
    f.addEventListener("input", mark); f.addEventListener("change", mark);
    f.addEventListener("submit", function () { dirty = false; });
    window.addEventListener("beforeunload", function (ev) { if (dirty && !window.__mooduoLeaving) { ev.preventDefault(); ev.returnValue = ""; } });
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
