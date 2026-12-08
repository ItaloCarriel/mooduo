/* Relatórios contábeis: opções que aplicam sozinhas, linhas que abrem e fecham (bloco, grupo e conta) e busca na folha. */
(function () {
  "use strict";

  // ---------------------------------------------------------------- opções (botões com menu)
  var opts = Array.prototype.slice.call(document.querySelectorAll("[data-fin-opt]"));
  function posicionar(d) {
    d.classList.remove("fin-opt-direita");
    var m = d.querySelector(".fin-opt-menu");
    if (m && m.getBoundingClientRect().right > window.innerWidth - 8) d.classList.add("fin-opt-direita");
  }
  var emFolha = false;                                            // celular: folha de filtros aberta (todas as opções à mostra)
  opts.forEach(function (d) {
    d.addEventListener("toggle", function () {
      if (!d.open || emFolha) return;
      opts.forEach(function (o) { if (o !== d) o.open = false; });
      posicionar(d);
    });
  });
  document.addEventListener("click", function (ev) {
    if (emFolha) { if (ev.target === opcoes) fecharFolha(); return; }   // toque na cortina fecha sem aplicar
    opts.forEach(function (d) { if (d.open && !d.contains(ev.target)) d.open = false; });
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    if (emFolha) { fecharFolha(); return; }
    opts.forEach(function (d) { d.open = false; });
  });

  // ---------------------------------------------------------------- celular: botão de filtro e folha de filtros
  // O botão (só no celular) abre a folha com todas as opções; nela as escolhas só valem ao tocar em Aplicar.
  var cp = document.querySelector(".fin-cp");
  var opcoes = document.querySelector(".fin-cp-opcoes");
  var botaoFiltro = document.querySelector("[data-fin-filtro]");
  function abrirFolha() {
    emFolha = true;
    cp.classList.add("fin-filtro-aberto");
    opts.forEach(function (d) { d.open = true; });
    botaoFiltro.setAttribute("aria-expanded", "true");
    document.documentElement.classList.add("fin-sem-rolagem");
    var primeiro = opcoes.querySelector(".fin-opt-item"); if (primeiro) primeiro.focus({ preventScroll: true });
  }
  function fecharFolha() {
    emFolha = false;
    cp.classList.remove("fin-filtro-aberto");
    opts.forEach(function (d) { d.open = false; });
    botaoFiltro.setAttribute("aria-expanded", "false");
    document.documentElement.classList.remove("fin-sem-rolagem");
    var f = document.querySelector("[data-fin-filtros]"); if (f) f.reset();   // fechou sem aplicar: volta ao que está valendo
    botaoFiltro.focus({ preventScroll: true });
  }
  if (botaoFiltro && cp && opcoes) {
    botaoFiltro.addEventListener("click", function () { if (emFolha) fecharFolha(); else abrirFolha(); });
  }
  function fecharMenus() { if (emFolha) fecharFolha(); else opts.forEach(function (d) { d.open = false; }); }

  // ---------------------------------------------------------------- filtros que aplicam sozinhos
  var form = document.querySelector("[data-fin-filtros]");
  function enviar() { if (form.requestSubmit) form.requestSubmit(); else form.submit(); }
  if (form) {
    form.addEventListener("change", function (ev) {
      var t = ev.target;
      if (t.classList && t.classList.contains("o-rel-input")) return;   // digitando a conta: só vale ao escolher na lista
      if (t.matches && t.matches("[data-fin-data]")) {            // mexeu numa data: o período vira personalizado
        var pers = form.querySelector("[data-fin-periodo][value=personalizado]");
        if (pers) pers.checked = true;
      } else if (t.matches && t.matches("[data-fin-periodo]") && t.value === "personalizado") {
        var de = form.querySelector("[name=de]"); if (de) de.focus();   // espera as datas
        return;
      }
      if (emFolha) return;                                          // na folha de filtros, só ao tocar em Aplicar
      enviar();
    });
  }

  // ---------------------------------------------------------------- linhas que abrem e fecham
  var tabela = document.querySelector("[data-fin-folha]");
  if (!tabela) return;
  var linhas = Array.prototype.slice.call(tabela.querySelectorAll("tbody tr"));
  var porId = {};
  linhas.forEach(function (r) { if (r.dataset.id) porId[r.dataset.id] = r; });
  function filhos(id) { return id ? linhas.filter(function (r) { return r.dataset.pai === id; }) : []; }
  function fechar(tr) {
    delete tr.dataset.aberto;
    filhos(tr.dataset.id).forEach(function (f) { f.hidden = true; fechar(f); });
  }
  function abrir(tr) {
    tr.dataset.aberto = "1";
    filhos(tr.dataset.id).forEach(function (f) { f.hidden = false; });
  }
  var buscando = false;

  // Celular (até 700 px): balancete e balanço abrem só até o nível 2 (--n 0 e 1); os níveis mais fundos ficam fechados.
  var cel = window.matchMedia ? window.matchMedia("(max-width: 700px)") : { matches: false };
  function nivel(tr) { var n = parseInt(tr.cells[0] && tr.cells[0].style.getPropertyValue("--n"), 10); return isNaN(n) ? 0 : n; }
  var arvore = tabela.classList.contains("fin-tab-balancete") || tabela.classList.contains("fin-tab-balanco");
  if (cel.matches && arvore) linhas.forEach(function (r) { if (r.dataset.pai && nivel(r) >= 2) r.hidden = true; });

  // Celular: no balancete (e na DRE com comparação) tocar na linha abre ou fecha o detalhe (Anterior, Débito, Crédito);
  // a seta continua abrindo e fechando os filhos. Fora do celular nada muda.
  var detalhavel = tabela.classList.contains("fin-tab-balancete") || tabela.classList.contains("fin-multi");
  linhas.forEach(function (tr) {
    var abre = tr.hasAttribute("data-abre");
    var detalha = detalhavel && tr.matches(tabela.classList.contains("fin-multi") ? ".fin-bloco, .fin-grupo, .fin-conta, .fin-subtotal, .fin-final" : ".fin-bloco, .fin-grupo, .fin-conta");
    if (!abre && !detalha) return;
    if (abre) {
      var fs = filhos(tr.dataset.id);
      if (fs.length && !fs[0].hidden) tr.dataset.aberto = "1"; else delete tr.dataset.aberto;
    }
    tr.addEventListener("click", function (ev) {
      if (ev.target.closest("a")) return;
      if (detalha && cel.matches && !(abre && ev.target.closest(".fin-caret"))) {
        tr.setAttribute("aria-expanded", tr.classList.toggle("fin-det") ? "true" : "false");
        return;
      }
      if (buscando || !abre) return;
      if (tr.dataset.aberto) fechar(tr); else abrir(tr);
    });
  });
  Array.prototype.forEach.call(document.querySelectorAll("[data-fin-expandir]"), function (b) {
    b.addEventListener("click", function () {
      linhas.forEach(function (r) { r.hidden = false; if (r.hasAttribute("data-abre")) r.dataset.aberto = "1"; });
      fecharMenus();
    });
  });
  Array.prototype.forEach.call(document.querySelectorAll("[data-fin-recolher]"), function (b) {
    b.addEventListener("click", function () {
      linhas.forEach(function (r) { if (r.dataset.pai) r.hidden = true; delete r.dataset.aberto; r.classList.remove("fin-det"); });
      fecharMenus();
    });
  });

  // ---------------------------------------------------------------- busca na folha (no navegador)
  var busca = document.querySelector("[data-fin-busca]");
  var vazio = document.querySelector("[data-fin-sem-resultado]");
  if (!busca) return;
  var antes = null;                                               // estado das linhas antes da busca
  function norm(t) { return (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
  function ancestrais(tr, acc) {
    var p = tr.dataset.pai && porId[tr.dataset.pai];
    while (p) { acc.add(p); p = p.dataset.pai && porId[p.dataset.pai]; }
  }
  function descendentes(tr, acc) {
    filhos(tr.dataset.id).forEach(function (f) { acc.add(f); descendentes(f, acc); });
  }
  function filtrar() {
    var q = norm(busca.value.trim());
    if (!q) {
      if (antes) {
        linhas.forEach(function (r, i) {
          r.hidden = antes[i].hidden;
          if (antes[i].aberto) r.dataset.aberto = "1"; else delete r.dataset.aberto;
        });
      }
      antes = null; buscando = false;
      if (vazio) vazio.hidden = true;
      return;
    }
    if (!antes) antes = linhas.map(function (r) { return { hidden: r.hidden, aberto: !!r.dataset.aberto }; });
    buscando = true;
    var mostrar = new Set();
    linhas.forEach(function (r) {
      if (norm(r.textContent).indexOf(q) < 0) return;
      mostrar.add(r); ancestrais(r, mostrar);
      if (r.hasAttribute("data-abre") && norm((r.cells[0] || r).textContent).indexOf(q) >= 0) descendentes(r, mostrar);
    });
    linhas.forEach(function (r) {
      r.hidden = !mostrar.has(r);
      if (r.hasAttribute("data-abre")) {
        var aberto = filhos(r.dataset.id).some(function (f) { return mostrar.has(f); });
        if (aberto) r.dataset.aberto = "1"; else delete r.dataset.aberto;
      }
    });
    if (vazio) vazio.hidden = mostrar.size > 0;
  }
  busca.addEventListener("input", filtrar);
  busca.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && busca.value) { busca.value = ""; filtrar(); ev.stopPropagation(); }
  });
})();
