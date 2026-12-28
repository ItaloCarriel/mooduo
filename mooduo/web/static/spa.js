// Mooduo — navegação sem recarregar a página, como no Odoo.
// Clicar num link interno, filtrar, paginar, abrir ou salvar um registro busca a nova tela e troca só o conteúdo:
// a barra do topo, as fontes e o CSS ficam, e uma barra fina de "Carregando…" aparece enquanto espera.
// Formulários (GET e POST) também vão por dentro; erro de validação volta na mesma tela, download baixa o arquivo.
// Tudo o que não for uma tela comum (PDV, login, páginas públicas, telas com script próprio de tempo real)
// segue o caminho normal, e se a navegação interna falhar a página carrega do jeito normal.
(function () {
  "use strict";
  if (window.__mooduoSpa || !window.fetch || !window.DOMParser || !history.pushState || !window.FormData) return;
  window.__mooduoSpa = true;

  var nativeAdd = EventTarget.prototype.addEventListener;
  var nativeInterval = window.setInterval;
  var nativeSubmit = HTMLFormElement.prototype.submit;
  var registry = [], intervals = [], scriptText = {}, busy = 0, indicator = null, timer = null, enviando = false;

  // fora da navegação interna: arquivos, login, API, PDV (PWA com service worker) e páginas públicas
  var FORA = /^\/(static|design|login|logout|api|imagem|sync|pdv|t)(\/|$)/;
  var ARQUIVO = /\/(pdf|download|xml|csv|xlsx|zip)$|\.(pdf|xml|csv|xlsx|zip|txt|png|jpe?g)$/i;
  // telas com script próprio de tempo real (PDV, restaurante, editor do site): carregamento normal
  var SCRIPT_PROPRIO = /\/static\/(pdv_|restaurante_|site-editor)/;
  // scripts da barra do app que rodam de novo a cada troca de tela (o spa.js e o csrf.js ficam como estão);
  // home_busca.js é a busca de apps e menus ao digitar, em todas as telas; chat_janelas.js remonta as janelas do chat
  var REINICIAR = /\/static\/(python-editor|mooduo|context-help|menu_topo|home_busca|chat_janelas)\.js/;

  // O mooduo.js e os scripts das telas ligam ouvintes no document/window e criam timers.
  // Anotamos cada um para soltar antes de rodá-los de novo.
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
    var area = document.querySelector(".o-action-manager");
    if (sim) {
      if (!indicator.isConnected) document.body.appendChild(indicator);
      indicator.classList.add("on");
      if (area) area.classList.add("o-spa-busy");
    } else {
      indicator.classList.remove("on");
      if (area) area.classList.remove("o-spa-busy");
    }
  }

  function chave(u) { try { var x = new URL(u, location.href); return x.origin + x.pathname; } catch (e) { return String(u); } }
  function ehJs(s) { var t = (s.getAttribute("type") || "").toLowerCase(); return !t || t === "text/javascript" || t === "application/javascript"; }

  function urlInterna(href) {
    var u;
    try { u = new URL(href, location.href); } catch (e) { return null; }
    if (u.origin !== location.origin || !/^https?:$/.test(u.protocol)) return null;
    if (FORA.test(u.pathname) || ARQUIVO.test(u.pathname)) return null;
    return u;
  }

  function interno(a) {
    if (!a || !a.href || a.target && a.target !== "_self" || a.hasAttribute("download") || a.dataset.spa === "off") return false;
    var u = urlInterna(a.href);
    if (!u) return false;
    if (u.pathname === location.pathname && u.search === location.search && u.hash) return false;   // só âncora
    return true;
  }

  // A tela nova pode entrar por dentro? Só se for do layout do app e não tiver script de tempo real nem script novo no <head>.
  function telaComum(doc) {
    if (!doc.body || !doc.body.classList.contains("o-webclient") || doc.body.classList.contains("o-login-page")) return false;
    var corpo = Array.prototype.some.call(doc.body.querySelectorAll("script"), function (s) {
      if (!ehJs(s)) return (s.getAttribute("type") || "").toLowerCase() === "module";
      return s.src && SCRIPT_PROPRIO.test(s.src);
    });
    if (corpo) return false;
    var atuais = {}, inline = {};
    Array.prototype.forEach.call(document.head.querySelectorAll("script"), function (s) {
      if (s.src) atuais[chave(s.src)] = 1; else inline[s.textContent.trim()] = 1;
    });
    return !Array.prototype.some.call(doc.head.querySelectorAll("script"), function (s) {
      if (!ehJs(s)) return false;
      return s.src ? !atuais[chave(s.src)] : !inline[s.textContent.trim()];
    });
  }

  // CSS e <style> do <head> próprios de cada tela (ex.: relatório): entra o que falta, sai o que a tela nova não usa.
  function sincronizarHead(doc) {
    var novos = {}, esperar = [];
    Array.prototype.forEach.call(doc.head.querySelectorAll("link[rel=stylesheet],style"), function (e) {
      novos[e.tagName === "STYLE" ? "s:" + e.textContent : chave(e.href)] = e;
    });
    var atuais = {};
    Array.prototype.forEach.call(document.head.querySelectorAll("link[rel=stylesheet],style"), function (e) {
      var k = e.tagName === "STYLE" ? "s:" + e.textContent : chave(e.href);
      if (!novos[k]) e.remove(); else atuais[k] = 1;
    });
    Object.keys(novos).forEach(function (k) {
      if (atuais[k]) return;
      var e = document.importNode(novos[k], true);
      if (e.tagName === "LINK") {
        esperar.push(new Promise(function (ok) { e.onload = e.onerror = ok; setTimeout(ok, 3000); }));
      }
      document.head.appendChild(e);
    });
    return Promise.all(esperar);
  }

  function rodarTexto(txt) {
    var s = document.createElement("script");
    s.textContent = txt;
    document.body.appendChild(s);
    s.remove();
  }

  // Roda de novo os scripts do app (mooduo.js, editor Python) na ordem em que estão no <head>.
  function rodarScriptsDoApp() {
    window.__mooduoErrors = false;                     // o registro de erros do navegador liga de novo
    var srcs = Array.prototype.map.call(document.head.querySelectorAll("script[src]"), function (s) { return s.src; })
      .filter(function (u) { return REINICIAR.test(u); });
    return Promise.all(srcs.map(function (u) {
      if (scriptText[u] != null) return scriptText[u];
      return fetch(u, { credentials: "same-origin" }).then(function (r) { if (!r.ok) throw new Error("script"); return r.text(); })
        .then(function (t) { scriptText[u] = t; return t; });
    })).then(function (textos) { textos.forEach(rodarTexto); });
  }

  // Os <script> da tela nova (ex.: pagamento.js na lista, editor XML no Studio) chegam inertes: recria cada um para rodar.
  function rodarScriptsDaTela() {
    Array.prototype.forEach.call(document.body.querySelectorAll("script"), function (velho) {
      if (!ehJs(velho)) return;
      var s = document.createElement("script");
      Array.prototype.forEach.call(velho.attributes, function (a) { s.setAttribute(a.name, a.value); });
      if (s.src) s.async = false; else s.textContent = velho.textContent;
      velho.replaceWith(s);
    });
  }

  function trocarTela(doc, urlFinal, modo) {
    // O CSS da tela (sincronizarHead) entra e sai DENTRO da troca: o View Transition tira o instantâneo da tela
    // antiga antes do callback, então ela ainda aparece com o seu CSS. Antes, o CSS saía antes e o instantâneo
    // saía sem estilo (o painel aparecia como texto cru ao sair).
    var trocar = function () {
      return sincronizarHead(doc).then(function () {
        teardown();
        telaPropria = false;
        document.title = doc.title;
        var tema = doc.documentElement.getAttribute("data-theme");     // o tema do usuário pode mudar ao salvar o cadastro
        if (tema) document.documentElement.setAttribute("data-theme", tema); else document.documentElement.removeAttribute("data-theme");
        // o mesmo <body> fica (quem observa o body continua funcionando); trocam só os atributos e o conteúdo
        var corpo = document.body;
        Array.prototype.slice.call(corpo.attributes).forEach(function (a) { corpo.removeAttribute(a.name); });
        Array.prototype.forEach.call(doc.body.attributes, function (a) { corpo.setAttribute(a.name, a.value); });
        var frag = document.createDocumentFragment();
        Array.prototype.forEach.call(doc.body.childNodes, function (n) { frag.appendChild(document.importNode(n, true)); });
        corpo.replaceChildren(frag);
        if (modo === "push") history.pushState({ y: 0 }, "", urlFinal);
        else if (urlFinal && urlFinal !== location.href) history.replaceState(history.state, "", urlFinal);
        paginaAtual = semAncora(location.href);
        return rodarScriptsDoApp().then(function () {
          rodarScriptsDaTela();
          var y = modo === "pop" && history.state && history.state.y || 0;
          var alvo = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1)));
          if (alvo && modo !== "pop") alvo.scrollIntoView(); else window.scrollTo(0, y);
          window.__mooduoNavs = (window.__mooduoNavs || 0) + 1;     // telas trocadas por dentro (usado nos testes)
          document.dispatchEvent(new CustomEvent("mooduo:tela"));
        });
      });
    };
    // View Transitions: a tela nova entra com fade. Sem suporte ou com "reduzir movimento", troca direto.
    if (document.startViewTransition && !(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches)) {
      return document.startViewTransition(trocar).updateCallbackDone;
    }
    return trocar();
  }

  function nomeDoArquivo(r) {
    var d = r.headers.get("content-disposition") || "", m = d.match(/filename\*=UTF-8''([^;]+)/i) || d.match(/filename="?([^";]+)"?/i);
    try { return m ? decodeURIComponent(m[1]) : "arquivo"; } catch (e) { return m[1]; }
  }

  function baixar(r) {
    return r.blob().then(function (b) {
      var a = document.createElement("a"), u = URL.createObjectURL(b);
      a.href = u; a.download = nomeDoArquivo(r); a.dataset.spa = "off";
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(u); }, 60000);
    });
  }

  function carregarNormal(url) { window.__mooduoLeaving = true; location.href = url; }

  // modo: "push" (clique), "pop" (voltar/avançar) ou "replace" (recarregar a tela atual)
  // envio: { method: "POST", body, fallback } para formulários POST
  function navegar(url, modo, envio) {
    if (telaPropria) {
      if (envio) envio.fallback(); else carregarNormal(url);
      return;
    }
    if (!envio && modo === "push" && document.querySelector(".is-dirty") && !window.confirm("Há alterações não salvas. Sair mesmo assim?")) return;
    var mine = ++busy;
    if (envio) enviando = true;
    clearTimeout(timer);
    timer = setTimeout(function () { if (mine === busy) mostrar(true); }, 120);
    try { history.replaceState(Object.assign({}, history.state, { y: window.scrollY }), ""); } catch (e) { /* ignora */ }
    var init = { credentials: "same-origin", headers: { "X-Mooduo-Spa": "1", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8" } };
    if (envio) { init.method = "POST"; init.body = envio.body; }
    var respondeu = false;
    var falhar = function () {
      if (!envio) carregarNormal(url);
      else if (respondeu) carregarNormal(location.href);   // a tela nova chegou mas não montou: recarrega, sem repetir o POST
      else {
        // Fetch pode falhar depois de o servidor gravar (queda da conexão,
        // redirect, resposta perdida). Repetir o POST não é seguro.
        window.alert("Não foi possível confirmar o resultado. A tela será recarregada; confira antes de repetir a operação.");
        carregarNormal(location.href);
      }
    };
    fetch(url, init).then(function (r) {
      if (envio) respondeu = true;
      if (mine !== busy && !envio) return null;
      var tipo = r.headers.get("content-type") || "", disp = r.headers.get("content-disposition") || "";
      if (tipo.indexOf("text/html") < 0 || /attachment/i.test(disp)) {
        // download ou outro conteúdo: GET vai pelo navegador (a tela atual fica); POST baixa o que já veio
        if (envio) {
          respondeu = true;                                // o servidor já recebeu o POST: nunca enviar de novo
          if (r.ok) return baixar(r);
          if (r.redirected) { carregarNormal(r.url); return null; }
          return r.text().then(function (t) { window.__mooduoLeaving = true; document.open(); document.write(t); document.close(); });
        }
        try { r.body && r.body.cancel(); } catch (e) { /* ignora */ }
        carregarNormal(r.redirected ? r.url : url);
        return null;
      }
      return r.text().then(function (html) {
        if (mine !== busy && !envio) return null;
        var doc = new DOMParser().parseFromString(html, "text/html");
        if (!telaComum(doc)) {
          // login (sessão expirou), PDV, página pública…: carregamento normal, sem repetir o POST
          if (!envio || r.redirected) { carregarNormal(r.redirected ? r.url : url); return null; }
          window.__mooduoLeaving = true;
          document.open(); document.write(html); document.close();
          return null;
        }
        // POST sem redirecionar (erro de validação): a tela volta com a mensagem e o endereço fica o mesmo
        var final = envio && !r.redirected ? null : r.url + (r.redirected || !new URL(url, location.href).hash ? "" : new URL(url, location.href).hash);
        return trocarTela(doc, final, final ? modo : "replace");
      });
    }).catch(function (e) {
      if (window.__mooduoReport) window.__mooduoReport({ kind: "spa", message: "navegação interna falhou: " + (e && e.message || e) });
      if (mine === busy || envio) falhar();
    }).then(function () {
      if (envio) enviando = false;
      if (mine === busy) { clearTimeout(timer); mostrar(false); }
    });
  }

  // Tela com script próprio (PDV, restaurante…) chega por carregamento normal; sair dela também é normal,
  // para não deixar timers dela rodando sobre elementos que não existem mais.
  var telaPropria = !telaComum(document);

  // endereço da tela que está montada agora, sem a âncora: âncora diferente na mesma tela não é troca de tela
  function semAncora(u) { return String(u).split("#")[0]; }
  var paginaAtual = semAncora(location.href);

  // para os scripts do app: abrir uma tela ou recarregar a atual por dentro
  window.mooduoIr = function (url) { if (urlInterna(url)) navegar(String(url), "push"); else carregarNormal(url); };
  window.mooduoRecarregar = function () { navegar(location.href, "replace"); };

  // clique: roda por último (window, fase de borbulhar) para respeitar quem já tratou o clique
  nativeAdd.call(window, "click", function (ev) {
    if (ev.defaultPrevented || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
    var a = ev.target.closest && ev.target.closest("a[href]");
    if (!interno(a)) return;
    ev.preventDefault();
    navegar(a.href, "push");
  });

  // envio de formulário (busca, filtros, salvar): também por dentro; o csrf.js já carimbou o token na fase de captura
  nativeAdd.call(window, "submit", function (ev) {
    if (ev.defaultPrevented || telaPropria) return;
    var f = ev.target, quem = ev.submitter || null;
    if (!f || f.tagName !== "FORM" || f.dataset.spa === "off" || quem && quem.dataset && quem.dataset.spa === "off") return;
    var attr = function (n, fn) { return quem && quem.hasAttribute(fn) ? quem.getAttribute(fn) : f.getAttribute(n); };
    var metodo = (attr("method", "formmethod") || "get").toLowerCase();
    var alvo = attr("target", "formtarget");
    if (metodo !== "get" && metodo !== "post" || alvo && alvo !== "_self") return;
    var u = urlInterna(attr("action", "formaction") || location.href);
    if (!u) return;
    ev.preventDefault();
    if (enviando) return;                                  // evita gravar duas vezes com clique duplo
    var dados;
    try { dados = new FormData(f, quem); } catch (e) {
      dados = new FormData(f);
      if (quem && quem.name) dados.append(quem.name, quem.value || "");
    }
    if (metodo === "get") {
      var q = new URLSearchParams();
      dados.forEach(function (v, k) { if (typeof v === "string") q.append(k, v); });
      u.search = q.toString();
      navegar(u.href, "push");
      return;
    }
    var multipart = (attr("enctype", "formenctype") || "").toLowerCase() === "multipart/form-data";
    var corpo = dados;
    if (!multipart) {
      corpo = new URLSearchParams();
      dados.forEach(function (v, k) { corpo.append(k, typeof v === "string" ? v : v.name); });
    }
    navegar(u.href, "push", {
      body: corpo,
      fallback: function () {
        // envio normal do navegador, com o botão clicado (nome e valor) num campo oculto
        if (quem && quem.name) {
          var h = document.createElement("input"); h.type = "hidden"; h.name = quem.name; h.value = quem.value || ""; f.appendChild(h);
        }
        window.__mooduoLeaving = true;
        nativeSubmit.call(f);
      }
    });
  });

  // Clicar numa âncora da mesma tela (ex.: menu lateral de Configurações) também dispara "popstate" no navegador.
  // Aí a tela é a mesma: só rola até a seção, sem buscar a tela de novo. Buscar de novo jogava a rolagem para o
  // topo no meio do salto e apagava o que estava digitado e ainda não salvo.
  nativeAdd.call(window, "popstate", function () {
    if (semAncora(location.href) === paginaAtual) {
      var alvo = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1)));
      if (alvo) alvo.scrollIntoView(); else window.scrollTo(0, history.state && history.state.y || 0);
      return;
    }
    navegar(location.href, "pop");
  });
  try { history.scrollRestoration = "manual"; } catch (e) { /* ignora */ }
})();
