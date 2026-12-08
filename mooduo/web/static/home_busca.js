// Busca de apps e menus, como a paleta de comandos do Odoo, em todas as telas do sistema: com o foco na tela (nenhum
// campo de texto ativo, nenhum modal aberto), começar a digitar abre a caixa com o texto já digitado. Procura nos apps
// e menus que a pessoa vê na barra (lista pronta do servidor em #o-home-busca-dados, montada por
// busca_menus.itens_busca: já respeita módulo, ramo, grupos, perfil e personalização). A home traz a caixa embutida;
// nas outras telas ela vem de /busca/menus na primeira letra (as letras digitadas enquanto ela chega não se perdem).
// Sem diferenciar maiúsculas e acentos; cada palavra digitada precisa aparecer no nome do app ou no caminho do menu.
// Setas navegam, Enter abre, Ctrl+Enter abre em nova aba, Esc fecha. Ctrl+K não abre: o atalho é de outra função.
// Carregado no <head> do base.html e rodado de novo a cada troca de tela da navegação interna (spa.js, REINICIAR).
// O ouvinte fica na window, depois dos ouvintes do document: uma tela que já trata a tecla no document (ex.: "/" foca a
// busca da lista no mooduo.js) vence. Ouvintes da tela na window rodam depois deste após a navegação interna.
(function () {
  "use strict";

  // telas com teclado próprio (PDV, restaurante, editor do site): letras são atalhos delas, a busca não abre
  var TELA_PROPRIA = 'script[src*="/static/pdv_"], script[src*="/static/restaurante_"], script[src*="/static/site-editor"]';

  function normalizar(s) {
    return String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
  }

  // Liga uma caixa (a da home ou a que chegou de /busca/menus) uma vez só e devolve as funções dela.
  function preparar(dlg) {
    if (dlg.__moBusca) return dlg.__moBusca;
    var dados = document.getElementById("o-home-busca-dados");
    var q = dlg.querySelector("[data-cmd-q]"), lista = dlg.querySelector("[data-cmd-lista]");
    if (!dados || !q || !lista) return null;

    var itens;
    try { itens = JSON.parse(dados.textContent || "[]"); } catch (e) { itens = []; }
    if (!Array.isArray(itens)) itens = [];
    // só endereços internos (o servidor já manda assim; a trava evita "javascript:" se a lista vier errada)
    itens = itens.filter(function (it) { return it && typeof it.href === "string" && /^\/(?![\/\\])/.test(it.href); });
    itens.forEach(function (it) {
      it.rotulo = it.tipo === "app" ? String(it.nome) : (it.caminho || [it.nome]).join(" / ");
      it._nome = normalizar(it.nome);
      it._texto = normalizar(it.rotulo);
    });

    // apps primeiro, depois menus; dentro de cada grupo, nome que começa com o texto > nome que contém > só o caminho
    function filtrar(texto) {
      var t = normalizar(texto).replace(/^\/\s*/, "");          // "/" no começo é o atalho do Odoo para menus
      var palavras = t ? t.split(" ") : [];
      var achados = itens.filter(function (it) {
        return palavras.every(function (p) { return it._texto.indexOf(p) >= 0; });
      });
      function nota(it) { return !t ? 0 : it._nome.indexOf(t) === 0 ? 0 : it._nome.indexOf(t) >= 0 ? 1 : 2; }
      function ordenar(grupo) {
        return grupo.map(function (it, i) { return [nota(it), i, it]; })
          .sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; })
          .map(function (x) { return x[2]; });
      }
      return {
        apps: ordenar(achados.filter(function (it) { return it.tipo === "app"; })),
        menus: ordenar(achados.filter(function (it) { return it.tipo !== "app"; }))
      };
    }

    var vistos = [], ativo = -1;

    function icone(key) {
      var tpl = dlg.querySelector('template[data-cmd-icone="' + String(key).replace(/[^\w-]/g, "") + '"]');
      return tpl && tpl.content ? tpl.content.cloneNode(true) : null;
    }

    function linha(it, n) {
      var a = document.createElement("a");
      a.className = "o-cmd-item" + (it.tipo === "app" ? " o-cmd-app" : "");
      a.setAttribute("href", it.href);
      a.setAttribute("role", "option");
      a.id = "o-cmd-i-" + n;
      a.dataset.n = String(n);
      if (it.tipo === "app") { var ic = icone(it.key); if (ic) a.appendChild(ic); }
      var txt = document.createElement("span");
      txt.className = "o-cmd-txt";
      txt.textContent = it.rotulo;
      a.appendChild(txt);
      var dica = document.createElement("span");
      dica.className = "o-cmd-dica";
      dica.textContent = "Ctrl + Enter: nova aba";
      a.appendChild(dica);
      return a;
    }

    function grupo(titulo, lista_, base) {
      if (!lista_.length) return;
      var h = document.createElement("div");
      h.className = "o-cmd-grupo";
      h.setAttribute("role", "presentation");
      h.textContent = titulo;
      lista.appendChild(h);
      lista_.forEach(function (it, i) { lista.appendChild(linha(it, base + i)); });
    }

    function marcar(rolar) {
      Array.prototype.forEach.call(lista.querySelectorAll(".o-cmd-item"), function (el) {
        var sim = Number(el.dataset.n) === ativo;
        el.classList.toggle("is-active", sim);
        el.setAttribute("aria-selected", sim ? "true" : "false");
        if (sim && rolar && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
      });
      if (ativo >= 0) q.setAttribute("aria-activedescendant", "o-cmd-i-" + ativo);
      else q.removeAttribute("aria-activedescendant");
    }

    function desenhar() {
      var r = filtrar(q.value);
      vistos = r.apps.concat(r.menus);
      lista.textContent = "";
      if (!vistos.length) {
        var vazio = document.createElement("p");
        vazio.className = "o-cmd-vazio";
        vazio.textContent = "Nenhum app ou menu encontrado.";
        lista.appendChild(vazio);
      }
      grupo("Aplicativos", r.apps, 0);
      grupo("Menus", r.menus, r.apps.length);
      ativo = vistos.length ? 0 : -1;
      marcar(false);
      lista.scrollTop = 0;
    }

    function abrir(texto) {
      q.value = texto || "";
      desenhar();
      if (!dlg.open) dlg.showModal();
      q.focus();
      if (q.setSelectionRange) q.setSelectionRange(q.value.length, q.value.length);
    }

    function fechar() {
      if (dlg.open) dlg.close();
      q.value = "";
    }

    function ir(it, novaAba) {
      if (!it) return;
      if (novaAba) { window.open(it.href, "_blank", "noopener"); return; }
      fechar();
      (window.mooduoIr || function (u) { window.location.href = u; })(it.href);
    }

    q.addEventListener("input", desenhar);
    q.addEventListener("keydown", function (ev) {
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        if (!vistos.length) return;
        ativo = (ativo + (ev.key === "ArrowDown" ? 1 : -1) + vistos.length) % vistos.length;
        marcar(true);
      } else if (ev.key === "Enter") {
        ev.preventDefault();
        ir(vistos[ativo], ev.ctrlKey || ev.metaKey);
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        fechar();
      }
    });
    dlg.addEventListener("cancel", function (ev) { ev.preventDefault(); fechar(); });
    // fundo escuro: só fecha se o botão desceu e subiu nele (arrastar a seleção do campo para fora não fecha)
    var desceuNoFundo = false;
    dlg.addEventListener("mousedown", function (ev) { desceuNoFundo = ev.target === dlg; });
    dlg.addEventListener("click", function (ev) {
      if (ev.target === dlg) { if (desceuNoFundo) fechar(); return; }
      var a = ev.target.closest && ev.target.closest(".o-cmd-item");
      if (!a || ev.button !== 0 || ev.shiftKey || ev.altKey) return;
      ev.preventDefault();
      ir(vistos[Number(a.dataset.n)], ev.ctrlKey || ev.metaKey);
    });
    // o mouse só escolhe a linha quando se mexe de verdade (rolar com as setas gera mousemove sem sair do lugar)
    var ultimoXY = "";
    lista.addEventListener("mousemove", function (ev) {
      var xy = ev.clientX + "," + ev.clientY;
      if (xy === ultimoXY) return;
      ultimoXY = xy;
      var a = ev.target.closest && ev.target.closest(".o-cmd-item");
      if (a && Number(a.dataset.n) !== ativo) { ativo = Number(a.dataset.n); marcar(false); }
    });

    dlg.__moBusca = { filtrar: filtrar, abrir: abrir, fechar: fechar };
    return dlg.__moBusca;
  }

  // campo de texto, select, editor ou menu suspenso (empresa, usuário) com o foco: a letra é de quem está ali
  var NAO_TEXTO = /^(checkbox|radio|button|submit|reset|range|color|file|image)$/;
  function emCampo(el) {
    if (!el || el === document.body) return false;
    if (el.tagName === "INPUT") return !NAO_TEXTO.test(String(el.getAttribute("type") || "text").toLowerCase());
    if (el.isContentEditable || /^(TEXTAREA|SELECT)$/.test(el.tagName || "")) return true;
    return !!(el.closest && el.closest("details[open]"));
  }

  function outroModal() {
    return !!(document.querySelector("dialog[open]") || document.querySelector('[aria-modal="true"]:not([hidden])'));
  }

  // Nas telas sem a caixa embutida, ela vem do servidor (o mesmo trecho da home) e entra no fim do <body>; a
  // navegação interna troca o <body> e a leva junto, então cada tela pede de novo (a lista fica sempre atual).
  // falhou: a resposta não trouxe a caixa (sessão expirada, erro do servidor); as letras deixam de ser interceptadas
  // nesta tela. Prazo estourado ou rede fora não marcam: a próxima letra tenta de novo.
  // geracao: cada execução do script (uma por tela, spa.js) tem a sua; resposta de execução antiga não abre nada.
  // cancelado: Esc ou clique enquanto a caixa chega desiste de abrir.
  var pedido = null, digitado = "", falhou = false, cancelado = false;
  var geracao = window.__moBuscaGeracao = (window.__moBuscaGeracao || 0) + 1;
  function semAncora(u) { return String(u).split("#")[0]; }
  function carregar() {
    var tela = semAncora(location.href);
    cancelado = false;
    var ctl = window.AbortController ? new AbortController() : null;
    var prazo = setTimeout(function () { if (ctl) ctl.abort(); }, 5000);   // servidor lento: desiste e solta o teclado
    pedido = fetch("/busca/menus", { credentials: "same-origin", headers: { "Accept": "text/html" }, signal: ctl ? ctl.signal : undefined })
      .then(function (r) { return r.ok && !r.redirected ? r.text() : null; })
      .then(function (html) {
        if (!html) { falhou = true; return null; }
        // trocou de tela (ou a mesma tela veio de novo) enquanto esperava: não abre
        if (geracao !== window.__moBuscaGeracao || semAncora(location.href) !== tela) return null;
        var doc = new DOMParser().parseFromString(html, "text/html");
        var bloco = doc.getElementById("o-busca-menus");
        if (!bloco || !doc.getElementById("o-home-busca")) { falhou = true; return null; }
        if (document.getElementById("o-home-busca")) return null;
        document.body.appendChild(document.importNode(bloco, true));
        return document.getElementById("o-home-busca");
      })
      .catch(function () { return null; })
      .then(function (dlg) {
        clearTimeout(prazo);
        var texto = digitado;
        pedido = null; digitado = "";
        if (!dlg || cancelado || outroModal() || emCampo(document.activeElement)) return;
        var c = preparar(dlg);
        if (c) c.abrir(texto);
      });
  }

  function aoTeclar(ev) {
    if (ev.defaultPrevented || ev.isComposing) return;
    var k = ev.key || "";
    if (ev.ctrlKey || ev.metaKey || ev.altKey || k.length !== 1 || !k.trim()) return;
    var dlg = document.getElementById("o-home-busca");
    if (dlg && dlg.open) return;
    if (emCampo(document.activeElement) || outroModal()) return;     // a letra é do campo (mesmo com a caixa chegando)
    if (pedido) { ev.preventDefault(); digitado += k; return; }      // a caixa está chegando: guarda as letras
    if (dlg) {
      var c = preparar(dlg);
      if (!c) return;
      ev.preventDefault();
      c.abrir(k);
      return;
    }
    // só nas telas do sistema (barra do topo) e fora das que usam as letras como atalho
    if (falhou || !document.querySelector(".o-navbar") || document.querySelector(TELA_PROPRIA) || !window.fetch || !window.DOMParser) return;
    ev.preventDefault();
    digitado = k;
    carregar();
  }

  window.addEventListener("keydown", aoTeclar);
  function desistir(ev) { if (pedido && (ev.type !== "keydown" || ev.key === "Escape")) cancelado = true; }
  window.addEventListener("keydown", desistir, true);
  window.addEventListener("mousedown", desistir, true);

  window.mooduoHomeBusca = {
    normalizar: normalizar,
    abrir: function (texto) { var d = document.getElementById("o-home-busca"), c = d && preparar(d); if (c) c.abrir(texto); },
    fechar: function () { var d = document.getElementById("o-home-busca"), c = d && preparar(d); if (c) c.fechar(); }
  };
})();
