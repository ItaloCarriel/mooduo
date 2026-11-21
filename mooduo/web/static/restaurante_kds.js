/* KDS: a lista vem de /restaurante/kds/dados; o WebSocket só avisa que mudou (nada de polling constante).
   Se a conexão cair, a tela tenta de novo e, enquanto isso, atualiza a cada 15 s para a cozinha não ficar cega.
   Teclado: setas escolhem o pedido, Enter avança (iniciar → pronto → entregue), P marca pronto, V volta, 1-4 trocam a estação. */
(function () {
  var quadro = document.getElementById("kds-quadro");
  if (!quadro) return;
  var estacao = quadro.dataset.estacao || "todas";
  var vazio = document.getElementById("kds-vazio");
  var status = document.getElementById("kds-conexao");
  var itens = [];
  var selecionado = null;                       // id do pedido escolhido no teclado; sobrevive às atualizações da tela
  var socket = null, tentativas = 0;
  var ROTULO = { salao: "Salão", retirada: "Retirada", delivery: "Delivery" };
  var ESTADO = { enviado: "Novo", preparando: "Preparando", pronto: "Pronto" };
  var PROXIMA = { enviado: "iniciar", preparando: "pronto", pronto: "entregar" };
  var ESTACOES = ["todas", "cozinha", "bar", "sobremesa"];

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  function rotuloMesa(n) { return /^mesa/i.test(n) ? n : "Mesa " + n; }

  function botao(texto, acao, id, cls) {
    var b = el("button", "o-btn " + cls, texto);
    b.type = "button";
    b.addEventListener("click", function (ev) { ev.stopPropagation(); mover(id, acao, b); });
    return b;
  }

  function cartao(i) {
    var atraso = i.espera_min >= 15 ? " kds-atrasado" : (i.espera_min >= 8 ? " kds-atencao" : "");
    var c = el("article", "kds-cartao kds-" + i.estado + atraso + (i.id === selecionado ? " kds-sel" : ""));
    c.tabIndex = 0;
    c.dataset.id = i.id;
    c.setAttribute("aria-label", rotuloMesa(i.mesa || "") + " " + i.quantidade + " " + i.descricao + ", " + (ESTADO[i.estado] || i.estado));
    c.addEventListener("click", function () { escolher(i.id); });
    c.addEventListener("focus", function () { selecionado = i.id; marcar(); });
    var topo = el("header", "kds-topo");
    var onde = i.tipo === "salao" ? rotuloMesa(i.mesa) : (ROTULO[i.tipo] + (i.cliente ? " · " + i.cliente : ""));
    topo.appendChild(el("strong", null, onde));
    topo.appendChild(el("span", "kds-comanda", i.comanda));
    topo.appendChild(el("span", "kds-tempo", i.espera_min + " min"));
    c.appendChild(topo);
    c.appendChild(el("p", "kds-prato", i.quantidade + "× " + i.descricao));
    if (i.modificadores.length) c.appendChild(el("p", "kds-mods", i.modificadores.join(", ")));
    if (i.observacao) c.appendChild(el("p", "kds-obs", "Obs.: " + i.observacao));
    if (i.alergenos && i.alergenos.length) c.appendChild(el("p", "kds-alerg", "Contém: " + i.alergenos.join(", ")));
    var rod = el("footer", "kds-acoes");
    rod.appendChild(el("span", "o-badge", ESTADO[i.estado] || i.estado));
    if (i.receita) {
      var rb = el("button", "o-btn o-btn-link", "Receita");
      rb.type = "button";
      rb.addEventListener("click", function (ev) { ev.stopPropagation(); receita(i); });
      rod.appendChild(rb);
    }
    if (i.estado === "enviado") {
      rod.appendChild(botao("Iniciar", "iniciar", i.id, "o-btn-secondary"));
      rod.appendChild(botao("Pronto", "pronto", i.id, "o-btn-primary"));
    } else if (i.estado === "preparando") {
      rod.appendChild(botao("Pronto", "pronto", i.id, "o-btn-primary"));
    } else if (i.estado === "pronto") {
      rod.appendChild(botao("Entregue", "entregar", i.id, "o-btn-primary"));
      rod.appendChild(botao("Voltar", "voltar", i.id, "o-btn-link"));
    }
    c.appendChild(rod);
    return c;
  }

  function receita(i) {
    var r = i.receita, d = document.getElementById("kds-receita");
    if (!r || !d) return;
    document.getElementById("kds-r-titulo").textContent = i.descricao;
    document.getElementById("kds-r-tempo").textContent = r.tempo ? "Tempo de preparo: " + r.tempo + " min" : "";
    [["kds-r-pre", r.pre], ["kds-r-preparo", r.preparo], ["kds-r-montagem", r.montagem]].forEach(function (par) {
      var bloco = document.getElementById(par[0]);
      bloco.hidden = !par[1];
      bloco.querySelector("p").textContent = par[1] || "";
    });
    var foto = document.getElementById("kds-r-foto");
    foto.hidden = !r.foto;
    if (r.foto) foto.src = "/restaurante/foto/" + r.item_id + "/preparo?v=" + encodeURIComponent(r.v || "");
    d.showModal();
  }

  function cartoes() { return Array.prototype.slice.call(quadro.querySelectorAll(".kds-cartao")); }

  function marcar() {
    cartoes().forEach(function (c) { c.classList.toggle("kds-sel", c.dataset.id === selecionado); });
  }

  function escolher(id) {
    selecionado = id;
    marcar();
    var c = quadro.querySelector('.kds-cartao[data-id="' + id + '"]');
    if (c && document.activeElement !== c) c.focus({ preventScroll: false });
  }

  function desenhar() {
    var tinhaFoco = quadro.contains(document.activeElement);
    quadro.textContent = "";
    itens.forEach(function (i) { quadro.appendChild(cartao(i)); });
    vazio.hidden = itens.length > 0;
    if (selecionado && !itens.some(function (i) { return i.id === selecionado; })) selecionado = null;
    if (tinhaFoco && selecionado) {
      var c = quadro.querySelector('.kds-cartao[data-id="' + selecionado + '"]');
      if (c) c.focus({ preventScroll: true });
    }
  }

  function carregar() {
    return fetch("/restaurante/kds/dados?estacao=" + encodeURIComponent(estacao), { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
      .then(function (d) { itens = d.itens || []; desenhar(); })
      .catch(function () { status.textContent = "Sem conexão com o servidor"; });
  }

  function mover(id, acao, btn) {
    if (btn) btn.disabled = true;
    var antes = itens.map(function (i) { return i.id; });
    fetch("/restaurante/kds/item/" + id + "/" + acao, { method: "POST", credentials: "same-origin" })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (x) {
        if (!x.ok) window.alert(x.j.erro || "Não foi possível.");
        else if (acao === "entregar") {                       // o pedido sai da tela: o foco vai para o vizinho
          var k = antes.indexOf(id);
          selecionado = antes[k + 1] || antes[k - 1] || null;
        }
        return carregar();
      })
      .catch(function () { if (btn) btn.disabled = false; });
  }

  function andar(passo) {
    var cs = cartoes();
    if (!cs.length) return;
    var i = cs.findIndex(function (c) { return c.dataset.id === selecionado; });
    var novo = i < 0 ? (passo > 0 ? 0 : cs.length - 1) : Math.max(0, Math.min(cs.length - 1, i + passo));
    escolher(cs[novo].dataset.id);
  }

  function atual() { return itens.filter(function (i) { return i.id === selecionado; })[0]; }

  function colunas() {
    var cs = cartoes();
    if (cs.length < 2) return 1;
    var topo = cs[0].getBoundingClientRect().top, n = 0;
    cs.forEach(function (c) { if (Math.abs(c.getBoundingClientRect().top - topo) < 4) n += 1; });
    return Math.max(1, n);
  }

  function conectar() {
    var proto = location.protocol === "https:" ? "wss://" : "ws://";
    socket = new WebSocket(proto + location.host + "/restaurante/kds/ws");
    socket.onopen = function () { tentativas = 0; status.textContent = "Ao vivo"; status.className = "kds-conexao kds-ok"; carregar(); };
    socket.onmessage = function (m) { if (m.data === "mudou") carregar(); };
    socket.onclose = function () {
      status.textContent = "Reconectando…"; status.className = "kds-conexao";
      tentativas += 1;
      setTimeout(conectar, Math.min(1000 * tentativas, 10000));
    };
  }

  function irParaEstacao(n) { location.href = "/restaurante/kds?estacao=" + ESTACOES[n]; }

  if (window.RestAtalhos) {
    RestAtalhos.registrar([
      { tecla: "ArrowRight", descricao: "Próximo pedido", curto: "escolher", dica: true, fn: function () { andar(1); } },
      { tecla: "ArrowLeft", descricao: "Pedido anterior", fn: function () { andar(-1); } },
      { tecla: "ArrowDown", descricao: "Pedido abaixo", fn: function () { andar(colunas()); } },
      { tecla: "ArrowUp", descricao: "Pedido acima", fn: function () { andar(-colunas()); } },
      { tecla: "Enter", descricao: "Avançar o pedido escolhido: iniciar, pronto, entregue", curto: "avançar", dica: true, fn: function () {
          var i = atual(); if (i) mover(i.id, PROXIMA[i.estado]); } },
      { tecla: " ", descricao: "Avançar o pedido escolhido (igual ao Enter)", fn: function () {
          var i = atual(); if (i) mover(i.id, PROXIMA[i.estado]); } },
      { tecla: "p", descricao: "Marcar o pedido escolhido como pronto", curto: "pronto", dica: true, fn: function () {
          var i = atual(); if (i && i.estado !== "pronto") mover(i.id, "pronto"); } },
      { tecla: "v", descricao: "Voltar o pedido pronto para preparo", fn: function () {
          var i = atual(); if (i && i.estado === "pronto") mover(i.id, "voltar"); } },
      { tecla: "1", descricao: "Estação: todas", fn: function () { irParaEstacao(0); } },
      { tecla: "2", descricao: "Estação: cozinha", fn: function () { irParaEstacao(1); } },
      { tecla: "3", descricao: "Estação: bar", fn: function () { irParaEstacao(2); } },
      { tecla: "4", descricao: "Estação: sobremesa", fn: function () { irParaEstacao(3); } },
      { tecla: "r", descricao: "Ver a receita do pedido escolhido (preparo, montagem e foto)", curto: "receita", dica: true, fn: function () {
          var i = atual(); if (i && i.receita) receita(i); } },
      { tecla: "Escape", descricao: "Tirar a escolha do pedido", curto: "limpar", dica: true, fn: function () {
          selecionado = null; marcar(); if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); } },
    ]);
  }

  setInterval(carregar, 15000);                       // reserva leve; também atualiza os minutos de espera
  carregar();
  conectar();
})();
