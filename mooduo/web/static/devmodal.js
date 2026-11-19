/* Baratinha nas janelas (modais): visões, filtros e campos do que a janela mostra. Só no modo desenvolvedor. */
(function () {
  "use strict";
  var bug = document.querySelector(".o-debug-btn");
  if (!bug) return;                                    // a baratinha da barra de cima só existe no modo desenvolvedor
  var icone = bug.innerHTML;
  var link = document.createElement("link");
  link.rel = "stylesheet"; link.href = "/static/devmodal.css";
  document.head.appendChild(link);

  function params(dlg) {
    var p = new URLSearchParams();
    if (dlg.dataset.devModel) p.set("model", dlg.dataset.devModel);
    if (dlg.dataset.devPath) p.set("path", dlg.dataset.devPath);
    p.set("vtype", dlg.dataset.devVtype || "form");
    p.set("voltar", location.pathname + location.search);
    return p.toString();
  }
  function item(i) {
    if (i.cab) { var h = document.createElement("div"); h.className = "o-dev-modal-cab"; h.textContent = i.cab; return h; }
    var a = document.createElement("a");
    a.href = i.href; a.textContent = i.rotulo;
    if (i.sub) { var s = document.createElement("small"); s.textContent = " " + i.sub; a.appendChild(s); }
    return a;
  }
  function paginaItens(dlg) {
    // a janela de uma linha desenha as colunas da grade, que moram no formulário da tela: leva junto esses atalhos
    if (!dlg.classList.contains("o-linha")) return [];
    var achados = Array.prototype.slice.call(document.querySelectorAll(".o-debug-menu a[href^='/studio/visoes/']"));
    if (!achados.length) return [];
    var out = [{ cab: "Colunas da grade (formulário da tela)" }];
    achados.forEach(function (a) { out.push({ rotulo: a.firstChild ? a.firstChild.textContent.trim() : a.textContent.trim(), href: a.getAttribute("href") }); });
    return out;
  }
  function abrir(dlg, menu) {
    menu.hidden = false;
    menu.textContent = "Carregando…";
    fetch("/dev/menu?" + params(dlg), { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        menu.textContent = "";
        var todos = (d.itens || []).concat(paginaItens(dlg));
        if (!todos.length) { menu.textContent = "Esta janela não tem visão para editar."; return; }
        todos.forEach(function (i) { menu.appendChild(item(i)); });
      })
      .catch(function () { menu.textContent = "Não foi possível carregar."; });
  }
  function instalar(dlg) {
    if (dlg.querySelector("[data-dev-modal]")) return;
    var head = dlg.querySelector("header");
    if (!head) return;
    var caixa = document.createElement("span");
    caixa.className = "o-dev-modal"; caixa.setAttribute("data-dev-modal", "");
    caixa.innerHTML = '<button type="button" class="o-dev-modal-btn" title="Modo desenvolvedor: editar as visões e os filtros desta janela" aria-label="Modo desenvolvedor">' + icone + '</button><div class="o-dev-modal-menu" hidden></div>';
    var x = head.querySelector("[data-b-x],[data-embed-x]");
    if (x) head.insertBefore(caixa, x); else head.appendChild(caixa);
    var botao = caixa.querySelector("button"), menu = caixa.querySelector(".o-dev-modal-menu");
    botao.addEventListener("click", function (ev) {
      ev.stopPropagation();
      if (!menu.hidden) { menu.hidden = true; return; }
      abrir(dlg, menu);
    });
    dlg.addEventListener("click", function (ev) { if (!caixa.contains(ev.target)) menu.hidden = true; });
    dlg.addEventListener("close", function () { menu.hidden = true; });
  }
  var ALVOS = "dialog.o-busca, dialog.o-linha, dialog.o-rel-embed";
  Array.prototype.forEach.call(document.querySelectorAll(ALVOS), instalar);
  new MutationObserver(function (muts) {
    muts.forEach(function (m) {
      Array.prototype.forEach.call(m.addedNodes, function (n) { if (n.nodeType === 1 && n.matches && n.matches(ALVOS)) instalar(n); });
    });
  }).observe(document.body, { childList: true });
})();
