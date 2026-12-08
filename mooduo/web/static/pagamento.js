/* Pagar / Receber: abre numa janela por cima da lista, mostra o residual e pede a conta quando há diferença. */
(function () {
  "use strict";
  var dlg = document.getElementById("pay-modal");

  function num(s) {
    s = String(s || "").replace("R$", "").replace(/\s/g, "");
    if (!s) return null;
    if (s.indexOf(",") >= 0) s = s.replace(/\./g, "").replace(",", ".");
    var n = Number(s);
    return isFinite(n) ? n : null;
  }
  function brl(n) { return n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" }); }
  function q(root, sel) { return root.querySelector(sel); }

  function ligarComum(form, root) {
    var copiar = q(form, "[data-copy-barcode]");
    if (copiar) copiar.addEventListener("click", function () {
      var cod = q(form, "[name=boleto_codigo]");
      if (!cod || !cod.value) return;
      var feito = function () { var t = copiar.textContent; copiar.textContent = "Copiado"; setTimeout(function () { copiar.textContent = t; }, 1200); };
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(cod.value).then(feito);
      else { cod.select(); try { document.execCommand("copy"); feito(); } catch (e) { /* sem área de transferência */ } }
    });
    Array.prototype.forEach.call(root.querySelectorAll("[data-dialog-close]"), function (b) {
      b.addEventListener("click", function () { if (dlg) dlg.close(); });
    });
    if (form.dataset.modal === "1") {
      form.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var fd = new FormData(form);
        if (ev.submitter && ev.submitter.name) fd.set(ev.submitter.name, ev.submitter.value);
        var botoes = form.querySelectorAll("button[type=submit]");
        Array.prototype.forEach.call(botoes, function (b) { b.disabled = true; });
        fetch(form.getAttribute("action"), { method: "POST", body: fd, credentials: "same-origin" })
          .then(function (r) {
            if (r.ok) {
              if (window.mooduoRecarregar) { dlg.close(); window.mooduoRecarregar(); return; }   // recarrega só o conteúdo
              window.__mooduoLeaving = true; window.location.reload(); return;
            }
            return r.text().then(function (html) {
              var corpo = dlg.querySelector("[data-pay-body]");
              corpo.innerHTML = html;
              bind(corpo);
            });
          })
          .catch(function () { Array.prototype.forEach.call(botoes, function (b) { b.disabled = false; }); });
      });
    }
  }

  function bind(root) {
    var boleto = q(root, "[data-boleto-form]");
    if (boleto && !boleto.dataset.bound) { boleto.dataset.bound = "1"; ligarComum(boleto, root); return; }
    var form = q(root, "[data-pay-form]");
    if (!form || form.dataset.bound) return;
    form.dataset.bound = "1";
    var receber = form.dataset.receber === "1";
    var residual = Number(form.dataset.residual) || 0;
    var valor = q(form, "[name=valor]");
    var opcao = q(form, "[data-pay-opcao]"), conta = q(form, "[data-pay-conta]");
    var sel = q(form, "[name=conta_diferenca_id]");
    var rotulo = q(form, "[data-pay-conta-rotulo]"), ajuda = q(form, "[data-pay-conta-ajuda]");
    var resta = q(form, "[data-pay-resta]");

    function atualizar() {
      var v = num(valor.value), dif = v === null ? 0 : Math.round((v - residual) * 100) / 100;
      var baixar = (q(form, "[name=diferenca]:checked") || {}).value === "baixar";
      var mais = dif > 0, menos = dif < 0;
      opcao.hidden = !menos;
      if (menos && resta) resta.textContent = brl(-dif);
      var precisa = mais || (menos && baixar);
      conta.hidden = !precisa;
      sel.required = precisa;
      if (precisa) {
        // a conta padrão das Configurações, enquanto a pessoa não escolheu outra
        var padrao = mais ? form.dataset.contaMais : form.dataset.contaMenos;
        if (padrao && (!sel.value || sel.dataset.auto === "1")) { sel.value = padrao; sel.dataset.auto = "1"; }
        if (mais) {
          rotulo.textContent = receber ? "Conta de receita (juros recebidos)" : "Conta de despesa (juros, multa)";
          ajuda.textContent = brl(dif) + " a mais que o residual: " + (receber
            ? "lançada como receita." : "lançada como despesa, por exemplo juros ou multa.");
        } else {
          rotulo.textContent = receber ? "Conta de despesa (desconto concedido)" : "Conta de receita (desconto obtido)";
          ajuda.textContent = brl(-dif) + " de desconto: a parcela é baixada por inteiro e a diferença vai para esta conta.";
        }
      }
    }
    sel.addEventListener("change", function () { sel.dataset.auto = "0"; });
    valor.addEventListener("input", atualizar);
    form.addEventListener("change", atualizar);
    atualizar();

    ligarComum(form, root);
  }

  function abrir(url) {
    if (!dlg || !dlg.showModal || !window.fetch) { window.location = url; return; }
    fetch(url + (url.indexOf("?") < 0 ? "?" : "&") + "modal=1", { credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var corpo = dlg.querySelector("[data-pay-body]");
        corpo.innerHTML = html;
        bind(corpo);
        if (!dlg.open) dlg.showModal();
        var v = corpo.querySelector("[name=valor]"); if (v) { v.focus(); v.select(); }
      })
      .catch(function () { window.location = url; });
  }

  // captura: roda antes da navegação normal dos links
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest("a[data-pay-modal]");
    if (!a) return;
    ev.preventDefault(); ev.stopPropagation();
    abrir(a.getAttribute("href"));
  }, true);

  bind(document);   // tela cheia (sem janela)
})();
