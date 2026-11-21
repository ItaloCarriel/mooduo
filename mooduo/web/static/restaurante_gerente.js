/* Gerente: H, 7 e 3 trocam o período (hoje, 7 e 30 dias); Esc volta ao painel. */
(function () {
  if (!window.RestAtalhos) return;
  function ir(d) { location.href = "/restaurante/gerente?dias=" + d; }
  RestAtalhos.registrar([
    { tecla: "h", descricao: "Hoje", curto: "hoje", dica: true, fn: function () { ir(1); } },
    { tecla: "7", descricao: "Últimos 7 dias", curto: "7 dias", dica: true, fn: function () { ir(7); } },
    { tecla: "3", descricao: "Últimos 30 dias", curto: "30 dias", dica: true, fn: function () { ir(30); } },
    { tecla: "c", descricao: "Ir para o caixa", fn: function () { location.href = "/restaurante/caixa"; } },
    { tecla: "Escape", descricao: "Voltar ao painel", curto: "voltar", dica: true, fn: function () { location.href = "/restaurante/painel"; } },
  ]);
})();
