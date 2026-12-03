/* Busca no padrão do Odoo: "Buscar <campo> para: x", filtro personalizado e favoritos. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var css = document.createElement("link");
  css.rel = "stylesheet"; css.href = "/static/busca.css";
  document.head.appendChild(css);
  var SEM_VALOR = { definido: 1, nao_definido: 1, verdadeiro: 1, falso: 1 };

  // ---------------------------------------------------------------- sugestões na busca da lista
  $$("[data-searchview]").forEach(function (sv) {
    var form = $("form.o-search-input", sv);
    if (!form || !form.dataset.campos) return;
    var campos = JSON.parse(form.dataset.campos), input = $("input[type=search]", form), ul = $("[data-sug]", form);
    if (!campos.length || !input || !ul) return;
    var ativo = 0;
    function fechar() { ul.hidden = true; ul.innerHTML = ""; }
    function marcar(i) {
      $$("li", ul).forEach(function (li, k) { li.classList.toggle("on", k === i); });
      ativo = i;
    }
    function escolher(i) {
      var texto = input.value.trim();
      if (!texto) return;
      if (i > 0) {
        var h = document.createElement("input");
        h.type = "hidden"; h.name = "s"; h.value = campos[i - 1].n + ":" + texto;
        form.appendChild(h);
        input.value = "";
      }
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }
    function desenhar() {
      var texto = input.value.trim();
      ul.innerHTML = "";
      if (!texto) { ul.hidden = true; return; }
      [{ l: "Busca geral" }].concat(campos).forEach(function (c, i) {
        var li = document.createElement("li");
        li.setAttribute("role", "option");
        li.innerHTML = "Buscar <b></b> para: <i></i>";
        li.querySelector("b").textContent = c.l;
        li.querySelector("i").textContent = texto;
        li.addEventListener("mousedown", function (ev) { ev.preventDefault(); escolher(i); });
        li.addEventListener("mouseenter", function () { marcar(i); });
        ul.appendChild(li);
      });
      ul.hidden = false;
      marcar(0);
    }
    input.addEventListener("input", desenhar);
    input.addEventListener("keydown", function (ev) {
      if (ul.hidden) return;
      var n = ul.children.length;
      if (ev.key === "ArrowDown") { ev.preventDefault(); marcar((ativo + 1) % n); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); marcar((ativo - 1 + n) % n); }
      else if (ev.key === "Enter" && ativo > 0) { ev.preventDefault(); escolher(ativo); }
      else if (ev.key === "Escape") { fechar(); }
    });
    input.addEventListener("blur", function () { setTimeout(fechar, 120); });
  });

  // ---------------------------------------------------------------- filtro personalizado
  var dlg = null;
  function ctlValor(campo, op, caixa) {
    caixa.innerHTML = "";
    if (SEM_VALOR[op]) return;
    var c;
    if (campo.t === "selecao") {
      c = document.createElement("select");
      (campo.o || []).forEach(function (o) { var x = document.createElement("option"); x.value = o[0]; x.textContent = o[1]; c.appendChild(x); });
    } else {
      c = document.createElement("input");
      c.type = campo.t === "data" ? "date" : "text";
      if (campo.t === "numero") c.setAttribute("inputmode", "decimal");
      c.placeholder = "Valor";
    }
    c.setAttribute("data-f-valor", "");
    caixa.appendChild(c);
  }
  function novaRegra(dados, box) {
    var linha = document.createElement("div"); linha.className = "o-filtro-regra";
    var sCampo = document.createElement("select"), sOp = document.createElement("select");
    var caixa = document.createElement("span"); caixa.className = "o-filtro-valor";
    var x = document.createElement("button"); x.type = "button"; x.className = "o-filtro-x"; x.setAttribute("aria-label", "Remover regra"); x.textContent = "×";
    dados.campos.forEach(function (c, i) { var o = document.createElement("option"); o.value = i; o.textContent = c.l; sCampo.appendChild(o); });
    function ops() {
      var c = dados.campos[sCampo.value];
      sOp.innerHTML = "";
      dados.ops[c.t].forEach(function (o) { var e = document.createElement("option"); e.value = o[0]; e.textContent = o[1]; sOp.appendChild(e); });
      valor();
    }
    function valor() { ctlValor(dados.campos[sCampo.value], sOp.value, caixa); }
    sCampo.addEventListener("change", ops);
    sOp.addEventListener("change", valor);
    x.addEventListener("click", function () { if ($$(".o-filtro-regra", box).length > 1) linha.remove(); });
    linha.appendChild(sCampo); linha.appendChild(sOp); linha.appendChild(caixa); linha.appendChild(x);
    box.appendChild(linha);
    ops();
    linha._ler = function () {
      var c = dados.campos[sCampo.value], op = sOp.value, v = $("[data-f-valor]", caixa);
      if (!SEM_VALOR[op] && (!v || !v.value.trim())) return null;
      return c.n + "|" + op + "|" + (SEM_VALOR[op] ? "" : v.value.trim());
    };
  }
  function abrirFiltro(link) {
    var dados = JSON.parse(link.dataset.filtro), form = $("form.o-search-input", link.closest("[data-searchview]"));
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.className = "o-modal o-filtro";
      dlg.innerHTML = '<header class="o-busca-head"><h2>Adicionar filtro personalizado</h2><button type="button" class="o-busca-x" data-f-x aria-label="Fechar">×</button></header>' +
        '<div class="o-filtro-corpo"><p class="o-muted">Mostra os registros que atendem a todas as regras:</p><div data-f-regras></div>' +
        '<button type="button" class="o-btn o-btn-link" data-f-mais>+ Nova regra</button></div>' +
        '<footer><button type="button" class="o-btn o-btn-primary" data-f-ok>Aplicar</button><button type="button" class="o-btn o-btn-secondary" data-f-fechar>Descartar</button></footer>';
      document.body.appendChild(dlg);
      $("[data-f-x]", dlg).onclick = $("[data-f-fechar]", dlg).onclick = function () { dlg.close(); };
    }
    var box = $("[data-f-regras]", dlg);
    box.innerHTML = "";
    novaRegra(dados, box);
    $("[data-f-mais]", dlg).onclick = function () { novaRegra(dados, box); };
    $("[data-f-ok]", dlg).onclick = function () {
      var vals = $$(".o-filtro-regra", box).map(function (l) { return l._ler(); }).filter(Boolean);
      if (!vals.length) return;
      vals.forEach(function (v) {
        var h = document.createElement("input");
        h.type = "hidden"; h.name = "c"; h.value = v;
        form.appendChild(h);
      });
      dlg.close();
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    };
    dlg.showModal();
  }
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest("[data-filtro-abrir]");
    if (!a) return;
    ev.preventDefault(); ev.stopPropagation();
    abrirFiltro(a);
  }, true);

  // ---------------------------------------------------------------- agrupamento personalizado
  $$("[data-grupo-sel]").forEach(function (sel) {
    sel.addEventListener("change", function () { if (sel.value) (window.mooduoIr || function (u) { window.location.href = u; })(sel.value); });
  });

  // ---------------------------------------------------------------- favoritos
  $$("[data-fav]").forEach(function (box) {
    var form = $("[data-fav-form]", box), erro = $("[data-fav-erro]", box), nome = $("[data-fav-nome]", box);
    $("[data-fav-abrir]", box).addEventListener("click", function () {
      form.hidden = !form.hidden;
      if (!form.hidden) nome.focus();
    });
    function salvar() {
      var corpo = { model: box.dataset.model, nome: nome.value.trim(), consulta: location.search.replace(/^\?/, ""),
                    padrao: $("[data-fav-padrao]", box).checked, compartilhada: $("[data-fav-comp]", box).checked };
      fetch("/busca/favoritos", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
                                  body: JSON.stringify(corpo) })
        .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
        .then(function (res) {
          if (!res.ok || !res.d.ok) { erro.textContent = (res.d && res.d.mensagem) || "Não foi possível salvar."; erro.hidden = false; return; }
          (window.mooduoRecarregar || function () { window.location.reload(); })();
        });
    }
    $("[data-fav-salvar]", box).addEventListener("click", salvar);
    nome.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); salvar(); } });
    $$("[data-fav-del]", box).forEach(function (b) {
      b.addEventListener("click", function (ev) {
        ev.preventDefault(); ev.stopPropagation();
        if (!window.confirm("Excluir esta busca favorita?")) return;
        fetch("/busca/favoritos/" + b.dataset.favDel + "/excluir", { method: "POST", credentials: "same-origin" })
          .then(function () { (window.mooduoRecarregar || function () { window.location.reload(); })(); });
      });
    });
  });

  // ---------------------------------------------------------------- janela de busca (modal de produto, cliente…)
  // Como na lista: Enter ou a escolha de uma opção vira uma faceta dentro do campo ("Nome: azeite ×"). As facetas vão junto
  // nas buscas da janela (s=campo:texto para um campo, g=texto para a busca geral) e a resposta traz os "campos" das opções.
  var fetchOriginal = window.fetch;
  window.fetch = function (url, opts) {
    var u = typeof url === "string" ? url : (url && url.url) || "";
    var janela = document.querySelector("dialog.o-busca[open]");
    if (janela && /\/selecionar\/|\/api\/relacao\?/.test(u)) {
      (janela._chips || []).forEach(function (c) {
        u += (u.indexOf("?") < 0 ? "?" : "&") + (c.n ? "s=" + encodeURIComponent(c.n + ":" + c.t) : "g=" + encodeURIComponent(c.t));
      });
      return fetchOriginal.call(this, u, opts).then(function (r) {
        r.clone().json().then(function (d) { if (d && d.campos) janela._campos = d.campos; }).catch(function () { /* sem corpo JSON */ });
        return r;
      });
    }
    return fetchOriginal.apply(this, arguments);
  };

  var LUPA = '<svg class="o-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l5 5"/></svg>';
  var XIS = '<svg class="o-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>';

  function prepararJanela(dlg) {
    if (dlg.dataset.buscaPronta) return;
    var input = $("[data-b-q]", dlg), caixa = $(".o-busca-search", dlg);
    if (!input || !caixa) return;
    dlg.dataset.buscaPronta = "1";
    dlg._chips = [];
    var facetas = document.createElement("span");
    facetas.className = "o-busca-facets";
    caixa.insertBefore(facetas, input);
    var ul = document.createElement("ul");
    ul.className = "o-search-sug"; ul.hidden = true; ul.setAttribute("role", "listbox");
    caixa.appendChild(ul);
    var ativo = 0, suprimir = false;
    function fechar() { ul.hidden = true; ul.innerHTML = ""; }
    function marcar(i) { $$("li", ul).forEach(function (li, k) { li.classList.toggle("on", k === i); }); ativo = i; }
    function recarregar() { suprimir = true; input.dispatchEvent(new Event("input")); suprimir = false; }
    function desenharFacetas() {
      facetas.innerHTML = "";
      dlg._chips.forEach(function (c, i) {
        var f = document.createElement("span");
        f.className = "o-facet o-facet-text";
        f.innerHTML = '<span class="o-facet-kind" aria-hidden="true">' + LUPA + '</span><span class="o-facet-label"></span>' +
          '<a class="o-facet-remove" href="#" aria-label="Remover">' + XIS + '</a>';
        $(".o-facet-label", f).textContent = (c.n ? c.l + ": " : "") + c.t;
        $(".o-facet-remove", f).addEventListener("click", function (ev) {
          ev.preventDefault();
          dlg._chips.splice(i, 1);
          desenharFacetas(); recarregar(); input.focus();
        });
        facetas.appendChild(f);
      });
    }
    function adicionar(c) {
      var texto = input.value.trim();
      if (!texto) return;
      dlg._chips.push({ n: c ? c.n : "", l: c ? c.l : "Busca geral", t: texto });
      input.value = "";
      fechar(); desenharFacetas(); recarregar();
    }
    function desenhar() {
      var texto = input.value.trim(), campos = dlg._campos || [];
      ul.innerHTML = "";
      if (suprimir || !texto || !campos.length) { ul.hidden = true; return; }
      [{ l: "Busca geral" }].concat(campos).forEach(function (c, i) {
        var li = document.createElement("li");
        li.innerHTML = "Buscar <b></b> para: <i></i>";
        li.querySelector("b").textContent = c.l;
        li.querySelector("i").textContent = texto;
        li.addEventListener("mousedown", function (ev) { ev.preventDefault(); adicionar(i ? campos[i - 1] : null); });
        li.addEventListener("mouseenter", function () { marcar(i); });
        ul.appendChild(li);
      });
      ul.hidden = false;
      marcar(0);
    }
    input.addEventListener("input", desenhar);
    input.addEventListener("keydown", function (ev) {
      if (ev.key === "Backspace" && !input.value && dlg._chips.length) {          // Backspace no campo vazio tira a última faceta
        ev.preventDefault(); ev.stopImmediatePropagation();
        dlg._chips.pop(); desenharFacetas(); recarregar();
        return;
      }
      if (ul.hidden) return;
      var n = ul.children.length;
      if (ev.key === "ArrowDown") { ev.preventDefault(); ev.stopImmediatePropagation(); marcar((ativo + 1) % n); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); ev.stopImmediatePropagation(); marcar((ativo - 1 + n) % n); }
      else if (ev.key === "Enter") {
        ev.preventDefault(); ev.stopImmediatePropagation();
        adicionar(ativo > 0 ? (dlg._campos || [])[ativo - 1] : null);
      }
    }, true);
    input.addEventListener("blur", function () { setTimeout(fechar, 120); });
    new MutationObserver(function () {                    // cada vez que a janela abre, começa sem facetas
      if (dlg.open) { dlg._chips = []; desenharFacetas(); fechar(); }
    }).observe(dlg, { attributes: true, attributeFilter: ["open"] });
  }
  $$("dialog.o-busca").forEach(prepararJanela);
  new MutationObserver(function (muts) {
    muts.forEach(function (m) {
      Array.prototype.forEach.call(m.addedNodes, function (n) { if (n.nodeType === 1 && n.matches && n.matches("dialog.o-busca")) prepararJanela(n); });
    });
  }).observe(document.body, { childList: true });
})();
