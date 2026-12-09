/* Painel lateral da ficha (record_form.html) com a aba "Conversa e atividades" e a aba "Histórico".
 * - As abas trocam o painel sem recarregar a página (não perde o que foi digitado no formulário).
 * - O botão inteligente "Conversa e atividades" (link para /servicos/{id}/conversa) abre a aba no próprio formulário
 *   e rola até o painel; sem o JS, o link segue para a tela separada, como antes. */
(function () {
  "use strict";
  var painel = document.querySelector("[data-chatter-abas]");
  if (!painel) return;

  function ativar(chave) {
    painel.querySelectorAll("[data-chatter-tab]").forEach(function (aba) {
      var on = aba.getAttribute("data-chatter-tab") === chave;
      aba.setAttribute("aria-selected", on ? "true" : "false");
      aba.setAttribute("tabindex", on ? "0" : "-1");
      aba.classList.toggle("cv-ativo", on);
    });
    painel.querySelectorAll("[data-chatter-panel]").forEach(function (p) {
      p.hidden = p.getAttribute("data-chatter-panel") !== chave;
    });
  }

  painel.addEventListener("click", function (ev) {
    var aba = ev.target.closest("[data-chatter-tab]");
    if (aba) ativar(aba.getAttribute("data-chatter-tab"));
  });

  document.querySelectorAll('a.o-smart[href$="/conversa"]').forEach(function (botao) {
    botao.addEventListener("click", function (ev) {
      if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button !== 0) return;   // abrir em nova aba segue o link
      ev.preventDefault();
      ativar("conversa");
      painel.scrollIntoView({ behavior: "smooth", block: "start" });
      var campo = painel.querySelector("#cv-corpo");
      if (campo) campo.focus({ preventScroll: true });
    });
  });
})();
