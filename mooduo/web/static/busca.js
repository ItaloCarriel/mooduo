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
          window.location.reload();
        });
    }
    $("[data-fav-salvar]", box).addEventListener("click", salvar);
    nome.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); salvar(); } });
    $$("[data-fav-del]", box).forEach(function (b) {
      b.addEventListener("click", function (ev) {
        ev.preventDefault(); ev.stopPropagation();
        if (!window.confirm("Excluir esta busca favorita?")) return;
        fetch("/busca/favoritos/" + b.dataset.favDel + "/excluir", { method: "POST", credentials: "same-origin" })
          .then(function () { window.location.reload(); });
      });
    });
  });

  // ---------------------------------------------------------------- janela de busca (modal de produto, cliente…)
  // A resposta das buscas traz "campos"; a escolha de um deles vai junto nas próximas buscas (?campo=).
  var fetchOriginal = window.fetch;
  window.fetch = function (url, opts) {
    var u = typeof url === "string" ? url : (url && url.url) || "";
    var janela = document.querySelector("dialog.o-busca[open]");
    if (janela && /\/selecionar\/|\/api\/relacao\?/.test(u)) {
      var campo = janela.dataset.buscaCampo;
      if (campo && u.indexOf("campo=") < 0) u += (u.indexOf("?") < 0 ? "?" : "&") + "campo=" + encodeURIComponent(campo);
      return fetchOriginal.call(this, u, opts).then(function (r) {
        r.clone().json().then(function (d) { if (d && d.campos) janela._campos = d.campos; }).catch(function () { /* sem corpo JSON */ });
        return r;
      });
    }
    return fetchOriginal.apply(this, arguments);
  };

  function prepararJanela(dlg) {
    if (dlg.dataset.buscaPronta) return;
    var input = $("[data-b-q]", dlg), caixa = $(".o-busca-search", dlg), barra = $(".o-busca-bar", dlg);
    if (!input || !caixa || !barra) return;
    dlg.dataset.buscaPronta = "1";
    var ul = document.createElement("ul");
    ul.className = "o-search-sug"; ul.hidden = true; ul.setAttribute("role", "listbox");
    caixa.appendChild(ul);
    var aviso = document.createElement("div");
    aviso.className = "o-busca-campo"; aviso.hidden = true;
    aviso.innerHTML = 'Buscando só em <b></b> <button type="button" aria-label="Buscar em todos os campos">×</button>';
    barra.insertAdjacentElement("afterend", aviso);
    var ativo = 0, suprimir = false;
    function fechar() { ul.hidden = true; ul.innerHTML = ""; }
    function marcar(i) { $$("li", ul).forEach(function (li, k) { li.classList.toggle("on", k === i); }); ativo = i; }
    function recarregar() { suprimir = true; input.dispatchEvent(new Event("input")); suprimir = false; }
    function definirCampo(c) {
      dlg.dataset.buscaCampo = c ? c.n : "";
      aviso.hidden = !c;
      if (c) $("b", aviso).textContent = c.l;
      fechar();
      recarregar();
    }
    $("button", aviso).addEventListener("click", function () { definirCampo(null); });
    function desenhar() {
      var texto = input.value.trim(), campos = dlg._campos || [];
      ul.innerHTML = "";
      if (suprimir || !texto || !campos.length) { ul.hidden = true; return; }
      [{ l: "Busca geral" }].concat(campos).forEach(function (c, i) {
        var li = document.createElement("li");
        li.innerHTML = "Buscar <b></b> para: <i></i>";
        li.querySelector("b").textContent = c.l;
        li.querySelector("i").textContent = texto;
        li.addEventListener("mousedown", function (ev) { ev.preventDefault(); definirCampo(i ? campos[i - 1] : null); });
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
      if (ev.key === "ArrowDown") { ev.preventDefault(); ev.stopImmediatePropagation(); marcar((ativo + 1) % n); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); ev.stopImmediatePropagation(); marcar((ativo - 1 + n) % n); }
      else if (ev.key === "Enter" && ativo > 0) {
        ev.preventDefault(); ev.stopImmediatePropagation();
        definirCampo((dlg._campos || [])[ativo - 1]);
      } else if (ev.key === "Enter") { fechar(); }
    }, true);
    input.addEventListener("blur", function () { setTimeout(fechar, 120); });
    new MutationObserver(function () {                    // cada vez que a janela abre, volta a buscar em todos os campos
      if (dlg.open) { dlg.dataset.buscaCampo = ""; aviso.hidden = true; fechar(); }
    }).observe(dlg, { attributes: true, attributeFilter: ["open"] });
  }
  $$("dialog.o-busca").forEach(prepararJanela);
  new MutationObserver(function (muts) {
    muts.forEach(function (m) {
      Array.prototype.forEach.call(m.addedNodes, function (n) { if (n.nodeType === 1 && n.matches && n.matches("dialog.o-busca")) prepararJanela(n); });
    });
  }).observe(document.body, { childList: true });
})();
