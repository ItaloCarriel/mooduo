/* Entregas: "Registrar entrega/recebimento" abre numa janela por cima do carrinho (o mesmo jeito do Pagar/Receber).
   Sem JavaScript, o botão abre a tela cheia do registro. Gravou: recarrega o conteúdo; deu erro: a janela mostra o motivo. */
(function () {
  "use strict";
  var dlg = document.getElementById("entregas-modal");

  function ligar(root) {
    Array.prototype.forEach.call(root.querySelectorAll("[data-dialog-close]"), function (b) {
      b.addEventListener("click", function () { if (dlg) dlg.close(); });
    });
    var form = root.querySelector("form[data-entregas-registrar][data-modal='1']");
    if (!form || form.dataset.bound) return;
    form.dataset.bound = "1";
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var botoes = form.querySelectorAll("button[type=submit]");
      Array.prototype.forEach.call(botoes, function (b) { b.disabled = true; });
      fetch(form.getAttribute("action"), { method: "POST", body: new FormData(form), credentials: "same-origin" })
        .then(function (r) {
          if (r.ok) {
            if (window.mooduoRecarregar) { dlg.close(); window.mooduoRecarregar(); return; }
            window.__mooduoLeaving = true; window.location.reload(); return;
          }
          return r.text().then(function (html) {
            var corpo = dlg.querySelector("[data-entregas-body]");
            corpo.innerHTML = html;
            ligar(corpo);
          });
        })
        .catch(function () { Array.prototype.forEach.call(botoes, function (b) { b.disabled = false; }); });
    });
  }

  function abrir(url) {
    if (!dlg || !dlg.showModal || !window.fetch) { window.location = url; return; }
    fetch(url + (url.indexOf("?") < 0 ? "?" : "&") + "modal=1", { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok || r.redirected) { window.location = url; return null; }   // sem acesso, fechado ou fora: tela cheia
        return r.text();
      })
      .then(function (html) {
        if (html === null) return;
        var corpo = dlg.querySelector("[data-entregas-body]");
        corpo.innerHTML = html;
        ligar(corpo);
        if (!dlg.open) dlg.showModal();
        var q = corpo.querySelector("input[name^='q_']"); if (q) q.focus();
      })
      .catch(function () { window.location = url; });
  }

  // captura: roda antes da navegação normal (e da navegação interna) dos links
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest("a[data-entregas-modal]");
    if (!a) return;
    ev.preventDefault(); ev.stopPropagation();
    abrir(a.getAttribute("href"));
  }, true);
})();
