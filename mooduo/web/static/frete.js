/* Frete: ao escolher um campo, o formulário preenche sozinho o que for óbvio (só campos vazios).
   Regras no servidor (mooduo_frete.servico.sugestoes); aqui só se pergunta e se aplica a resposta. */
(function () {
  "use strict";
  var MAPA = {
    "/frete/viagens": { modelo: "frete.viagem", campos: ["cidade_carga_id", "veiculo_id", "contratado_id", "tp_emit"] },
    "/frete/conhecimentos": { modelo: "frete.conhecimento", campos: ["remetente_id", "destinatario_id"] }
  };

  function config() {
    var caminho = location.pathname;
    for (var base in MAPA) { if (caminho.indexOf(base + "/") === 0) return MAPA[base]; }
    return null;
  }

  function entrada(form, nome) {
    return form.querySelector('[name="' + nome + '"]');
  }

  function valor(form, nome) {
    var el = entrada(form, nome);
    return el ? (el.type === "checkbox" ? (el.checked ? "1" : "") : el.value) : "";
  }

  function aplicar(form, nome, item) {
    var el = entrada(form, nome);
    if (!el || (el.value || "") !== "") return;                    // nunca sobrescreve o que já está preenchido
    var box = el.closest && el.closest(".o-rel");
    if (box) {
      var texto = box.querySelector(".o-rel-input");
      if (texto) texto.value = item.label || "";
      el.value = item.valor;
      box.classList.add("has-value");
    } else if (el.tagName === "SELECT") {
      var ok = Array.prototype.some.call(el.options, function (o) { return o.value === String(item.valor); });
      if (!ok) return;
      el.value = String(item.valor);
    } else {
      el.value = item.valor;
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.classList.add("o-lookup-filled");
    setTimeout(function () { el.classList.remove("o-lookup-filled"); }, 1600);
  }

  function iniciar() {
    var cfg = config();
    var form = document.querySelector("form.o-form-renderer, form[data-form]") || document.querySelector("form");
    if (!cfg || !form || form.dataset.freteFill) return;
    form.dataset.freteFill = "1";
    var ultimo = {};
    cfg.campos.forEach(function (c) { ultimo[c] = valor(form, c); });
    var ocupado = false;
    form.addEventListener("change", function () {
      if (ocupado) return;
      cfg.campos.forEach(function (c) {
        var v = valor(form, c);
        if (v === ultimo[c]) return;
        ultimo[c] = v;
        if (!v) return;
        var atuais = {};
        cfg.campos.forEach(function (k) { atuais[k] = valor(form, k); });
        ocupado = true;
        fetch("/frete/api/preencher", {
          method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ modelo: cfg.modelo, campo: c, valor: v, atuais: atuais })
        }).then(function (r) { return r.ok ? r.json() : { preencher: {} }; }).then(function (res) {
          Object.keys(res.preencher || {}).forEach(function (n) { aplicar(form, n, res.preencher[n]); });
        }).catch(function () {}).then(function () {
          setTimeout(function () { ocupado = false; cfg.campos.forEach(function (k) { ultimo[k] = valor(form, k); }); }, 0);
        });
      });
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar); else iniciar();
  // a navegação do app troca o conteúdo sem recarregar: reaplica quando um formulário novo aparece
  var agendado = false;
  new MutationObserver(function () {
    if (agendado) return;
    agendado = true;
    setTimeout(function () { agendado = false; iniciar(); }, 50);
  }).observe(document.body || document.documentElement, { childList: true, subtree: true });
})();
