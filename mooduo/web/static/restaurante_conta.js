/* Conta: o foco já começa no valor; D, C, B e P escolhem a forma de pagamento; Enter registra; Esc volta à comanda. */
(function () {
  var form = document.getElementById("conta-pagar");
  var alvo = document.querySelector("[data-voltar]");
  var voltar = alvo ? alvo.dataset.voltar : null;
  if (!window.RestAtalhos) return;
  var forma = document.getElementById("forma"), valor = document.getElementById("valor");

  function escolher(v) {
    var a = document.activeElement;
    if (a && (a.tagName === "SELECT" || (a.tagName === "INPUT" && a.id !== "valor"))) return false;   // aí a letra é do campo
    if (!forma) return false;
    var op = Array.prototype.slice.call(forma.options).filter(function (o) { return o.value === v; })[0];
    if (!op) return false;                            // Pix some da lista quando o gateway está desligado
    forma.value = v;
    if (valor) { valor.focus(); valor.select(); }
  }

  var atalhos = [
    { tecla: "Escape", descricao: "Voltar à comanda", curto: "voltar", dica: true, digitando: true, fn: function () {
        var a = document.activeElement;
        if (a && a.blur && a.tagName === "SELECT") { a.blur(); return; }
        if (voltar) location.href = voltar; } },
  ];
  if (form) {
    atalhos = atalhos.concat([
      { tecla: "d", descricao: "Pagar em dinheiro", curto: "dinheiro", dica: true, digitando: true, fn: function () { return escolher("dinheiro"); } },
      { tecla: "c", descricao: "Pagar no cartão de crédito", curto: "crédito", dica: true, digitando: true, fn: function () { return escolher("cartao_credito"); } },
      { tecla: "b", descricao: "Pagar no cartão de débito", curto: "débito", dica: true, digitando: true, fn: function () { return escolher("cartao_debito"); } },
      { tecla: "p", descricao: "Pagar no Pix", curto: "Pix", dica: true, digitando: true, fn: function () { return escolher("pix"); } },
      { tecla: "v", descricao: "Ir para o valor", fn: function () { if (valor) { valor.focus(); valor.select(); } } },
      { tecla: "t", descricao: "Ir para a taxa de serviço", fn: function () { var t = document.getElementById("taxa"); if (t) { t.focus(); t.select(); } } },
      { tecla: "Enter", ctrl: true, descricao: "Registrar o pagamento", curto: "registrar", dica: true, digitando: true, fn: function () {
          if (form.reportValidity()) form.submit(); } },
    ]);
  }
  atalhos.push({ tecla: "i", descricao: "Imprimir a conferência para o cliente", curto: "imprimir", dica: true, fn: function () {
      var l = document.querySelector('a[href*="/conferencia"]'); if (l) window.open(l.href, "_blank", "noopener"); } });
  RestAtalhos.registrar(atalhos);
  if (valor) { valor.focus(); valor.select(); }
})();
