/* Conversa da O.S. (tela própria e painel da ficha): barra de ações do chatter, troca entre "Enviar mensagem" e
 * "Notas internas", modal "Agendar atividade", busca e filtro de anexos na linha do tempo, lista de destinatários e
 * rolagem até os seguidores. Só mexe na tela: o envio continua por formulário (POST), como antes. */
(function () {
  "use strict";
  if (!document.querySelector("[data-conversa]")) return;

  function todos(sel) { return Array.prototype.slice.call(document.querySelectorAll(sel)); }

  // Enviar mensagem / Notas internas: um campo de cada vez
  function trocarCampo(chave) {
    todos("[data-cv-modo]").forEach(function (b) {
      var on = b.getAttribute("data-cv-modo") === chave;
      b.classList.toggle("cv-ativo", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    todos("[data-cv-composer]").forEach(function (f) {
      f.hidden = f.getAttribute("data-cv-composer") !== chave;
    });
  }
  todos("[data-cv-modo]").forEach(function (b) {
    b.addEventListener("click", function () { trocarCampo(b.getAttribute("data-cv-modo")); });
  });

  // Atividades: modal "Agendar atividade" (o botão da barra fica destacado enquanto ele está aberto)
  var modal = document.getElementById("cv-dlg-atividade");
  var botaoBarra = document.querySelector(".cv-acoes [data-cv-atividade]");
  var tipo = document.getElementById("cv-at-tipo");
  var prazo = document.getElementById("cv-at-prazo");

  function sugerirPrazo() {       // a data de vencimento segue o prazo do tipo escolhido (hoje + prazo do tipo)
    var opcao = tipo && tipo.options[tipo.selectedIndex];
    var sugerido = opcao && opcao.getAttribute("data-prazo");
    if (prazo && sugerido) prazo.value = sugerido;
  }
  if (tipo) tipo.addEventListener("change", sugerirPrazo);

  function abrirAtividade() {
    if (!modal) return;
    sugerirPrazo();
    if (modal.showModal) modal.showModal(); else modal.setAttribute("open", "");
    if (botaoBarra) { botaoBarra.classList.add("cv-ativo"); botaoBarra.setAttribute("aria-expanded", "true"); }
    var resumo = document.getElementById("cv-at-resumo");
    if (resumo) resumo.focus();
  }
  function fecharAtividade() {
    if (!modal) return;
    if (modal.close) modal.close(); else modal.removeAttribute("open");
  }
  if (modal) {
    modal.addEventListener("close", function () {
      if (botaoBarra) { botaoBarra.classList.remove("cv-ativo"); botaoBarra.setAttribute("aria-expanded", "false"); }
    });
  }
  todos("[data-cv-atividade]").forEach(function (b) {
    b.addEventListener("click", abrirAtividade);
  });
  todos("[data-cv-fechar]").forEach(function (b) {
    b.addEventListener("click", fecharAtividade);
  });

  // Lupa: busca no texto da linha do tempo (só o que já está na tela)
  var busca = document.getElementById("cv-busca");
  var campoBusca = busca ? busca.querySelector("[data-cv-busca-campo]") : null;
  var botaoLupa = document.querySelector("[data-cv-lupa]");
  var soAnexos = false;

  function filtrarLinhaDoTempo() {
    var termo = campoBusca && !busca.hidden ? campoBusca.value.trim().toLowerCase() : "";
    var filtrando = !!termo || soAnexos;
    todos("[data-cv-item]").forEach(function (li) {
      var casa = !termo || li.textContent.toLowerCase().indexOf(termo) !== -1;
      var temAnexo = !soAnexos || !!li.querySelector(".cv-anexos");
      li.hidden = !(casa && temAnexo);
    });
    todos(".cv-dia").forEach(function (d) { d.hidden = filtrando; });
  }

  if (botaoLupa && busca) {
    botaoLupa.addEventListener("click", function () {
      busca.hidden = !busca.hidden;
      botaoLupa.setAttribute("aria-expanded", busca.hidden ? "false" : "true");
      botaoLupa.classList.toggle("cv-ativo", !busca.hidden);
      if (busca.hidden && campoBusca) campoBusca.value = "";
      if (!busca.hidden && campoBusca) campoBusca.focus();
      filtrarLinhaDoTempo();
    });
  }
  if (campoBusca) campoBusca.addEventListener("input", filtrarLinhaDoTempo);

  // Clipe: só as mensagens com anexo
  var botaoAnexos = document.querySelector("[data-cv-anexos]");
  if (botaoAnexos) {
    botaoAnexos.addEventListener("click", function () {
      soAnexos = !soAnexos;
      botaoAnexos.setAttribute("aria-pressed", soAnexos ? "true" : "false");
      botaoAnexos.classList.toggle("cv-ativo", soAnexos);
      filtrarLinhaDoTempo();
    });
  }

  // Pessoas: vai até a lista de seguidores
  var botaoSeguidores = document.querySelector("[data-cv-seguidores]");
  var listaSeguidores = document.getElementById("cv-seguidores");
  if (botaoSeguidores && listaSeguidores) {
    botaoSeguidores.addEventListener("click", function () {
      listaSeguidores.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }

  // Seta do "Para:": mostra os nomes um a um
  todos("[data-cv-para]").forEach(function (b) {
    b.addEventListener("click", function () {
      var lista = document.getElementById(b.getAttribute("aria-controls"));
      if (!lista) return;
      lista.hidden = !lista.hidden;
      b.setAttribute("aria-expanded", lista.hidden ? "false" : "true");
    });
  });

  // Expandir: o campo de texto fica mais alto
  todos("[data-cv-expandir]").forEach(function (b) {
    b.addEventListener("click", function () {
      var campo = b.closest("form") && b.closest("form").querySelector("textarea");
      if (campo) campo.classList.toggle("cv-alto");
    });
  });
})();
