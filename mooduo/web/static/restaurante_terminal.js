/* Terminal do garçom com fila local. Mesas e cardápio ficam guardados no aparelho; o pedido vira operações com chave
   única que esperam na fila (localStorage) e seguem em lote quando há conexão. O servidor não repete a chave já vista. */
(function () {
  var raiz = document.getElementById("tm");
  if (!raiz) return;
  var K_DADOS = "mooduoTerminalDados", K_FILA = "mooduoTerminalFila", K_CARRINHO = "mooduoTerminalCarrinho";
  var el = function (id) { return document.getElementById(id); };
  var estado = { dados: null, mesaId: null, carrinho: [], fila: [], enviando: false, online: true };

  function ler(chave, padrao) {
    try { var v = localStorage.getItem(chave); return v ? JSON.parse(v) : padrao; } catch (e) { return padrao; }
  }
  function gravar(chave, valor) {
    try { localStorage.setItem(chave, JSON.stringify(valor)); } catch (e) { /* sem espaço: segue só na memória */ }
  }
  function novaChave() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "t-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  }
  function brl(v) { return "R$ " + Number(v).toFixed(2).replace(".", ","); }
  function nó(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  // ---------------------------------------------------------------- status
  function pintarStatus() {
    var pend = estado.fila.filter(function (o) { return o.estado === "pendente"; }).length;
    var s = el("tm-status");
    var base = estado.online ? "Conectado" : "Sem conexão";
    s.textContent = base + (pend ? " · " + pend + " na fila" : "");
    s.className = "kds-conexao" + (estado.online && !pend ? " kds-ok" : "");
  }

  // ---------------------------------------------------------------- dados (mesas e cardápio)
  function carregarDados() {
    return fetch("/restaurante/terminal/dados", { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
      .then(function (d) { estado.dados = d; gravar(K_DADOS, d); estado.online = true; })
      .catch(function () { estado.online = false; if (!estado.dados) estado.dados = ler(K_DADOS, null); })
      .then(function () { pintarMesas(); pintarCardapio(); pintarStatus(); });
  }

  function pintarMesas() {
    var box = el("tm-mesas");
    box.textContent = "";
    var d = estado.dados;
    if (!d || !d.mesas.length) { box.appendChild(nó("p", "o-muted", d ? "Nenhuma mesa cadastrada." : "Sem dados guardados: conecte uma vez para carregar.")); return; }
    d.mesas.forEach(function (m) {
      var b = nó("button", "o-btn " + (estado.mesaId === m.id ? "o-btn-primary" : "o-btn-secondary"), m.nome + (m.ocupada ? " •" : ""));
      b.type = "button";
      b.setAttribute("aria-pressed", estado.mesaId === m.id ? "true" : "false");
      b.addEventListener("click", function () { estado.mesaId = m.id; pintarMesas(); pintarCarrinho(); });
      box.appendChild(b);
    });
  }

  function pintarCardapio() {
    var box = el("tm-cardapio");
    box.textContent = "";
    var d = estado.dados;
    if (!d) return;
    d.cardapio.forEach(function (c) {
      box.appendChild(nó("h4", null, c.categoria));
      c.itens.forEach(function (it) {
        var b = nó("button", "tm-item", "");
        b.type = "button";
        b.appendChild(nó("span", null, it.nome));
        b.appendChild(nó("span", "rest-preco", brl(it.preco)));
        b.addEventListener("click", function () { abrirItem(it); });
        box.appendChild(b);
      });
    });
  }

  // ---------------------------------------------------------------- item (modificadores)
  var itemAtual = null;
  function abrirItem(it) {
    if (!estado.mesaId) { window.alert("Escolha a mesa primeiro."); return; }
    itemAtual = it;
    el("tm-item-nome").textContent = it.nome + " · " + brl(it.preco);
    el("tm-item-qtd").value = "1";
    el("tm-item-obs").value = "";
    el("tm-item-erro").hidden = true;
    var g = el("tm-item-grupos");
    g.textContent = "";
    it.grupos.forEach(function (gr) {
      var f = nó("fieldset", "rest-grupo");
      var lg = nó("legend", null, gr.nome + (gr.minimo ? " (ao menos " + gr.minimo + ")" : "") + (gr.maximo ? " (até " + gr.maximo + ")" : ""));
      f.appendChild(lg);
      gr.opcoes.forEach(function (o) {
        var lb = nó("label", null, "");
        var inp = document.createElement("input");
        inp.type = gr.maximo === 1 ? "radio" : "checkbox";
        inp.name = "g-" + gr.id;
        inp.value = o.id;
        inp.dataset.nome = o.nome;
        lb.appendChild(inp);
        lb.appendChild(document.createTextNode(" " + o.nome + (Number(o.extra) > 0 ? " + " + brl(o.extra) : "")));
        f.appendChild(lb);
      });
      g.appendChild(f);
    });
    el("tm-dialogo").showModal();
  }

  function confirmarItem(ev) {
    ev.preventDefault();
    var it = itemAtual, erro = el("tm-item-erro"), ids = [], nomes = [], extra = 0;
    for (var i = 0; i < it.grupos.length; i++) {
      var gr = it.grupos[i];
      var marcados = Array.prototype.slice.call(document.querySelectorAll('#tm-item-grupos input[name="g-' + gr.id + '"]:checked'));
      if (marcados.length < (gr.minimo || 0)) { erro.textContent = 'Escolha ao menos ' + gr.minimo + ' em "' + gr.nome + '".'; erro.hidden = false; return; }
      if (gr.maximo && marcados.length > gr.maximo) { erro.textContent = 'Escolha no máximo ' + gr.maximo + ' em "' + gr.nome + '".'; erro.hidden = false; return; }
      marcados.forEach(function (m) {
        ids.push(m.value); nomes.push(m.dataset.nome);
        gr.opcoes.forEach(function (o) { if (o.id === m.value) extra += Number(o.extra); });
      });
    }
    var qtd = parseInt(el("tm-item-qtd").value, 10);
    if (!(qtd >= 1 && qtd <= 50)) { erro.textContent = "Quantidade de 1 a 50."; erro.hidden = false; return; }
    estado.carrinho.push({ mesa_id: estado.mesaId, item_id: it.id, nome: it.nome, quantidade: qtd, modificadores: ids, mods: nomes,
                           observacao: el("tm-item-obs").value.trim(), valor: (Number(it.preco) + extra) * qtd });
    gravar(K_CARRINHO, estado.carrinho);
    el("tm-dialogo").close();
    pintarCarrinho();
  }

  // ---------------------------------------------------------------- carrinho e fila
  function nomeMesa(id) {
    var m = estado.dados && estado.dados.mesas.filter(function (x) { return x.id === id; })[0];
    return m ? m.nome : "?";
  }

  function pintarCarrinho() {
    var box = el("tm-carrinho");
    box.textContent = "";
    var daMesa = estado.carrinho.filter(function (c) { return c.mesa_id === estado.mesaId; });
    el("tm-titulo-pedido").textContent = estado.mesaId ? "Pedido da mesa " + nomeMesa(estado.mesaId) : "Pedido";
    if (!daMesa.length) box.appendChild(nó("p", "o-muted", estado.mesaId ? "Toque nos pratos para montar o pedido." : "Escolha a mesa."));
    var total = 0;
    daMesa.forEach(function (c) {
      total += c.valor;
      var linha = nó("div", "rest-linha", "");
      linha.appendChild(nó("span", null, c.quantidade + "× " + c.nome + (c.mods.length ? " (" + c.mods.join(", ") + ")" : "") + (c.observacao ? " — " + c.observacao : "")));
      linha.appendChild(nó("span", "rest-sub", brl(c.valor)));
      var x = nó("button", "o-btn o-btn-link", "Tirar");
      x.type = "button";
      x.addEventListener("click", function () { estado.carrinho.splice(estado.carrinho.indexOf(c), 1); gravar(K_CARRINHO, estado.carrinho); pintarCarrinho(); });
      linha.appendChild(x);
      box.appendChild(linha);
    });
    if (daMesa.length) box.appendChild(nó("p", null, "Total estimado: " + brl(total)));
    el("tm-enviar").disabled = !daMesa.length;
  }

  function enviarPedido() {
    var daMesa = estado.carrinho.filter(function (c) { return c.mesa_id === estado.mesaId; });
    if (!daMesa.length) return;
    daMesa.forEach(function (c) {
      estado.fila.push({ estado: "pendente", rotulo: c.quantidade + "× " + c.nome + " · mesa " + nomeMesa(c.mesa_id),
                         op: { chave: novaChave(), tipo: "lancar", mesa_id: c.mesa_id, item_id: c.item_id, quantidade: c.quantidade,
                               modificadores: c.modificadores, observacao: c.observacao } });
    });
    estado.fila.push({ estado: "pendente", rotulo: "Enviar à cozinha · mesa " + nomeMesa(estado.mesaId),
                       op: { chave: novaChave(), tipo: "enviar", mesa_id: estado.mesaId } });
    estado.carrinho = estado.carrinho.filter(function (c) { return c.mesa_id !== estado.mesaId; });
    gravar(K_CARRINHO, estado.carrinho);
    gravar(K_FILA, estado.fila);
    pintarCarrinho(); pintarFila(); pintarStatus();
    enviarFila();
  }

  function pintarFila() {
    var box = el("tm-fila");
    box.textContent = "";
    el("tm-fila-vazia").hidden = estado.fila.length > 0;
    estado.fila.forEach(function (o) {
      var linha = nó("div", "rest-linha" + (o.estado === "recusada" ? " rest-cancelado" : ""), "");
      linha.appendChild(nó("span", null, o.rotulo));
      linha.appendChild(nó("span", "o-badge", o.estado === "pendente" ? "Na fila" : "Recusada"));
      if (o.estado === "recusada") {
        linha.appendChild(nó("small", "o-field-error", o.erro || "Recusada pelo servidor."));
        var d = nó("button", "o-btn o-btn-link", "Descartar");
        d.type = "button";
        d.addEventListener("click", function () { estado.fila.splice(estado.fila.indexOf(o), 1); gravar(K_FILA, estado.fila); pintarFila(); });
        linha.appendChild(d);
      }
      box.appendChild(linha);
    });
  }

  function enviarFila() {
    var pend = estado.fila.filter(function (o) { return o.estado === "pendente"; }).slice(0, 50);
    if (estado.enviando || !pend.length) return Promise.resolve();
    estado.enviando = true;
    return fetch("/restaurante/terminal/lote", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ operacoes: pend.map(function (o) { return o.op; }) }),
    }).then(function (r) { return r.json(); }).then(function (j) {
      if (!j.ok) throw new Error(j.erro || "Falha");
      var porChave = {};
      j.resultados.forEach(function (x) { porChave[x.chave] = x; });
      estado.fila = estado.fila.filter(function (o) {
        var x = porChave[o.op.chave];
        if (!x) return true;
        if (x.ok) return false;                         // aceita: sai da fila
        o.estado = "recusada"; o.erro = x.erro;         // recusada por regra: fica para o garçom ver
        return true;
      });
      estado.online = true;
      gravar(K_FILA, estado.fila);
    }).catch(function () { estado.online = false; })     // sem rede, sessão vencida ou erro: fica na fila e tenta depois
      .then(function () { estado.enviando = false; pintarFila(); pintarStatus(); carregarDados(); });
  }

  // ---------------------------------------------------------------- início
  estado.fila = ler(K_FILA, []);
  estado.carrinho = ler(K_CARRINHO, []);
  estado.dados = ler(K_DADOS, null);
  el("tm-form-item").addEventListener("submit", confirmarItem);
  el("tm-item-cancelar").addEventListener("click", function () { el("tm-dialogo").close(); });
  el("tm-enviar").addEventListener("click", enviarPedido);
  window.addEventListener("online", function () { enviarFila(); carregarDados(); });
  window.addEventListener("offline", function () { estado.online = false; pintarStatus(); });
  setInterval(function () { enviarFila(); }, 15000);
  setInterval(carregarDados, 60000);
  pintarMesas(); pintarCardapio(); pintarCarrinho(); pintarFila(); pintarStatus();
  carregarDados().then(enviarFila);
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/restaurante/terminal-sw.js", { scope: "/restaurante/" }).catch(function () { /* sem SW: só não abre offline */ });
  }
})();
