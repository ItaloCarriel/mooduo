// Mooduo — proteção CSRF no navegador (mooduo/web/csrf.py). Carregar cedo, sem defer, antes dos outros scripts.
// Todo fetch/XHR que altera dado leva o cabeçalho X-CSRF-Token; todo <form method="post"> ganha o campo oculto
// csrf_token na hora do envio (inclusive form.submit()). O token vem do cookie mooduo_csrf (sempre o atual, também
// na página do PDV guardada para uso offline) ou, sem ele, do <meta name="csrf-token">.
(function () {
  "use strict";
  if (window.__mooduoCsrf) return;
  window.__mooduoCsrf = true;
  var SEGURO = /^(GET|HEAD|OPTIONS|TRACE)$/i;

  function token() {
    var m = document.cookie.match(/(?:^|;\s*)mooduo_csrf=([^;]+)/);
    if (m) { try { return decodeURIComponent(m[1]); } catch (e) { return m[1]; } }
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }
  function mesmaOrigem(url) {
    try { return new URL(url || location.href, location.href).origin === location.origin; } catch (e) { return false; }
  }
  window.mooduoCsrfToken = token;

  var origFetch = window.fetch;
  if (origFetch) {
    window.fetch = function (input, init) {
      try {
        var ehReq = typeof Request !== "undefined" && input instanceof Request;
        var url = typeof input === "string" ? input : ehReq ? input.url : String(input);
        var metodo = (init && init.method) || (ehReq && input.method) || "GET";
        var t = !SEGURO.test(metodo) && mesmaOrigem(url) ? token() : "";
        if (t) {
          init = init ? Object.assign({}, init) : {};
          var h = new Headers(init.headers || (ehReq ? input.headers : undefined));
          if (!h.has("X-CSRF-Token")) h.set("X-CSRF-Token", t);
          init.headers = h;
        }
      } catch (e) { /* nunca impede a requisição */ }
      return origFetch.call(window, input, init);
    };
  }

  if (window.XMLHttpRequest) {
    var xo = XMLHttpRequest.prototype.open, xs = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (metodo, url) {
      this.__mooduoCsrf = !SEGURO.test(String(metodo)) && mesmaOrigem(String(url));
      return xo.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function () {
      if (this.__mooduoCsrf) { var t = token(); if (t) { try { this.setRequestHeader("X-CSRF-Token", t); } catch (e) { /* ok */ } } }
      return xs.apply(this, arguments);
    };
  }

  function carimbar(form, quem) {
    if (!form || form.tagName !== "FORM") return;
    var metodo = (quem && quem.getAttribute && quem.getAttribute("formmethod")) || form.getAttribute("method") || "get";
    if (String(metodo).toLowerCase() !== "post") return;
    var acao = (quem && quem.getAttribute && quem.getAttribute("formaction")) || form.getAttribute("action") || "";
    if (!mesmaOrigem(acao)) return;
    var t = token();
    if (!t) return;
    var campo = null;
    for (var i = 0; i < form.elements.length; i++) {
      if (form.elements[i].name === "csrf_token") { campo = form.elements[i]; break; }
    }
    if (!campo) {
      campo = document.createElement("input");
      campo.type = "hidden"; campo.name = "csrf_token";
      form.insertBefore(campo, form.firstChild);   // primeiro campo: o servidor acha logo no começo do envio
    }
    campo.value = t;
  }
  document.addEventListener("submit", function (ev) { carimbar(ev.target, ev.submitter); }, true);
  var envia = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () { carimbar(this, null); return envia.apply(this, arguments); };
  window.mooduoCsrfCarimbar = carimbar;
})();
