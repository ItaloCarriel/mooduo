/* Terminal do garçom com fila local. Mesas e cardápio ficam guardados no aparelho; o pedido vira operações com chave
   única que esperam na fila (localStorage) e seguem em lote quando há conexão. O servidor não repete a chave já vista. */
(function () {
  var raiz = document.getElementById("tm");
  if (!raiz) return;
  // a cópia no aparelho é por empresa: quem troca de empresa não vê as mesas e os pratos da outra (nem pede as fotos dela)
  var EMPRESA = raiz.getAttribute("data-empresa") || "";
  var K_DADOS = "mooduoTerminalDados:" + EMPRESA, K_FILA = "mooduoTerminalFila:" + EMPRESA, K_CARRINHO = "mooduoTerminalCarrinho:" + EMPRESA;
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
    return fetch("/restaurante/terminal/dados?empresa=" + encodeURIComponent(EMPRESA), { credentials: "same-origin" })   // o SW guarda uma cópia por empresa
      .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
      .then(function (d) { estado.dados = d; gravar(K_DADOS, d); estado.online = true; })
      .catch(function () { estado.online = false; if (!estado.dados) estado.dados = ler(K_DADOS, null); })
      .then(function () { pintarMesas(); pintarCardapio(); pintarStatus(); });
  }

  function filtroMesa() { return (el("tm-mesa-busca").value || "").trim().toLowerCase(); }
  function filtroPrato() { return (el("tm-busca").value || "").trim().toLowerCase(); }
  function mesasVisiveis() {
    var f = filtroMesa();
    return ((estado.dados && estado.dados.mesas) || []).filter(function (m) { return !f || m.nome.toLowerCase().indexOf(f) >= 0; });
  }
  function escolherMesa(id) {
    estado.mesaId = id;
    pintarMesas(); pintarCarrinho();
    el("tm-busca").focus();
  }

  // kanban das mesas: uma coluna por situação (a busca de mesa filtra as colunas)
  var COLUNAS_MESA = [["livre", "Livre"], ["consumindo", "Consumindo"], ["cliente", "Pedido do cliente"], ["chamado", "Chamando"]];
  function situacaoDaMesa(m) {
    return m.chamado ? "chamado" : m.esperando ? "cliente" : m.ocupada ? "consumindo" : "livre";
  }
  function textoDaMesa(m, situacao) {
    if (situacao === "chamado") return "Chamando o garçom";
    if (situacao === "cliente") return m.esperando + (m.esperando === 1 ? " pedido do cliente" : " pedidos do cliente");
    if (situacao === "consumindo") return brl(m.total || 0);
    return "Livre";
  }
  function pintarMesas() {
    var box = el("tm-mesas");
    box.textContent = "";
    var d = estado.dados;
    if (!d || !d.mesas.length) { box.appendChild(nó("p", "o-muted", d ? "Nenhuma mesa cadastrada." : "Sem dados guardados: conecte uma vez para carregar.")); return; }
    var vis = mesasVisiveis();
    COLUNAS_MESA.forEach(function (c) {
      var da = vis.filter(function (m) { return situacaoDaMesa(m) === c[0]; });
      var col = nó("section", "tm-coluna tm-coluna-" + c[0]);
      var titulo = nó("h4", "tm-coluna-titulo", c[1]);
      titulo.appendChild(nó("span", "tm-coluna-n", String(da.length)));
      col.appendChild(titulo);
      da.forEach(function (m) {
        var b = nó("button", "tm-mesa tm-mesa-" + c[0] + (estado.mesaId === m.id ? " tm-mesa-escolhida" : ""), "");
        b.type = "button";
        b.setAttribute("aria-pressed", estado.mesaId === m.id ? "true" : "false");
        b.appendChild(nó("span", "tm-mesa-nome", m.nome));
        b.appendChild(nó("span", "tm-mesa-valor", textoDaMesa(m, c[0])));
        b.addEventListener("click", function () { escolherMesa(m.id); });
        col.appendChild(b);
      });
      if (!da.length) col.appendChild(nó("p", "tm-vazia", "—"));
      box.appendChild(col);
    });
    if (!vis.length) box.appendChild(nó("p", "o-muted", "Nenhuma mesa com esse nome."));
  }

  function pintarCardapio() {
    var box = el("tm-cardapio");
    box.textContent = "";
    var d = estado.dados;
    if (!d) return;
    var f = filtroPrato(), achou = 0;
    d.cardapio.forEach(function (c) {
      var itens = c.itens.filter(function (it) { return !f || it.nome.toLowerCase().indexOf(f) >= 0 || (it.descricao || "").toLowerCase().indexOf(f) >= 0; });
      if (!itens.length) return;
      var h4 = nó("h4", "tm-cat", "");
      if (c.foto) {
        var fc = document.createElement("img");
        fc.className = "tm-cat-foto"; fc.alt = ""; fc.loading = "lazy";
        fc.src = "/restaurante/categoria-foto/" + c.foto;
        h4.appendChild(fc);
      }
      h4.appendChild(document.createTextNode(c.categoria));
      box.appendChild(h4);
      itens.forEach(function (it) {
        achou += 1;
        var b = nó("button", "tm-item", "");
        b.type = "button";
        if (it.foto) {
          var im = document.createElement("img");
          im.className = "tm-foto"; im.alt = ""; im.loading = "lazy";
          im.src = "/restaurante/foto/" + it.id + "/imagem?t=1&v=" + encodeURIComponent(it.v || "");
          b.appendChild(im);
        }
        var tx = nó("span", "tm-item-texto", "");
        tx.appendChild(nó("b", null, it.nome));
        var info = [it.tempo ? it.tempo + " min" : "", it.contem && it.contem.length ? "contém " + it.contem.join(", ") : ""].filter(Boolean).join(" · ");
        if (info) tx.appendChild(nó("small", "o-muted", info));
        b.appendChild(tx);
        b.appendChild(nó("span", "rest-preco", brl(it.preco)));
        b.addEventListener("click", function () { abrirItem(it); });
        box.appendChild(b);
      });
    });
    if (!achou) box.appendChild(nó("p", "o-muted", f ? "Nenhum prato com esse nome." : "Cardápio vazio."));
  }

  function itensDaTela() { return Array.prototype.slice.call(document.querySelectorAll("#tm-cardapio .tm-item")); }
  function mover(lista, atual, passo) {
    if (!lista.length) return;
    var i = lista.indexOf(atual);
    lista[Math.max(0, Math.min(lista.length - 1, i + passo))].focus();
  }

  // ---------------------------------------------------------------- item (modificadores)
  var itemAtual = null;
  function abrirItem(it) {
    if (!estado.mesaId) { window.alert("Escolha a mesa primeiro."); return; }
    itemAtual = it;
    el("tm-item-nome").textContent = it.nome + " · " + brl(it.preco);
    var f = el("tm-item-foto");
    f.hidden = !it.foto;
    if (it.foto) f.src = "/restaurante/foto/" + it.id + "/imagem?v=" + encodeURIComponent(it.v || "");
    var det = [it.descricao, it.contem && it.contem.length ? "Contém: " + it.contem.join(", ") + "." : "",
               it.dieta && it.dieta.length ? it.dieta.join(", ") + "." : "", it.alcool ? "Contém álcool (+18)." : ""].filter(Boolean).join(" ");
    el("tm-item-info").textContent = det;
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
    var primeiro = g.querySelector("input") || el("tm-item-qtd");
    primeiro.focus();
  }

  function passo(n) {
    var q = el("tm-item-qtd"), v = parseInt(q.value, 10) || 1;
    q.value = String(Math.max(1, Math.min(50, v + n)));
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
    el("tm-busca").value = "";
    pintarCardapio();
    el("tm-busca").focus();
  }

  // ---------------------------------------------------------------- carrinho e fila
  function nomeMesa(id) {
    var m = estado.dados && estado.dados.mesas.filter(function (x) { return x.id === id; })[0];
    return m ? (/^mesa/i.test(m.nome) ? m.nome : "Mesa " + m.nome) : "?";
  }

  function pintarCarrinho() {
    var box = el("tm-carrinho");
    box.textContent = "";
    var daMesa = estado.carrinho.filter(function (c) { return c.mesa_id === estado.mesaId; });
    el("tm-titulo-pedido").textContent = estado.mesaId ? "Pedido · " + nomeMesa(estado.mesaId) : "Pedido";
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
      estado.fila.push({ estado: "pendente", rotulo: c.quantidade + "× " + c.nome + " · " + nomeMesa(c.mesa_id),
                         op: { chave: novaChave(), tipo: "lancar", mesa_id: c.mesa_id, item_id: c.item_id, quantidade: c.quantidade,
                               modificadores: c.modificadores, observacao: c.observacao } });
    });
    estado.fila.push({ estado: "pendente", rotulo: "Enviar à cozinha · " + nomeMesa(estado.mesaId),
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
  // cópia antiga, sem empresa: o cardápio sai (volta do servidor já da empresa certa); fila e carrinho passam para a empresa atual
  [["mooduoTerminalFila", K_FILA], ["mooduoTerminalCarrinho", K_CARRINHO], ["mooduoTerminalDados", null]].forEach(function (par) {
    try {
      var antigo = localStorage.getItem(par[0]);
      if (antigo == null) return;
      if (par[1] && localStorage.getItem(par[1]) == null) localStorage.setItem(par[1], antigo);
      localStorage.removeItem(par[0]);
    } catch (e) { /* sem localStorage: segue só na memória */ }
  });
  estado.fila = ler(K_FILA, []);
  estado.carrinho = ler(K_CARRINHO, []);
  estado.dados = ler(K_DADOS, null);
  el("tm-form-item").addEventListener("submit", confirmarItem);
  el("tm-item-cancelar").addEventListener("click", function () { el("tm-dialogo").close(); });
  el("tm-enviar").addEventListener("click", enviarPedido);
  el("tm-menos").addEventListener("click", function () { passo(-1); });
  el("tm-mais").addEventListener("click", function () { passo(1); });
  el("tm-busca").addEventListener("input", pintarCardapio);
  el("tm-busca").addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.ctrlKey) { e.preventDefault(); var l = itensDaTela(); if (l.length) l[0].click(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); var l2 = itensDaTela(); if (l2.length) l2[0].focus(); }
  });
  el("tm-mesa-busca").addEventListener("input", pintarMesas);
  el("tm-mesa-busca").addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); var v = mesasVisiveis(); if (v.length) { el("tm-mesa-busca").value = ""; escolherMesa(v[0].id); } }
    else if (e.key === "ArrowDown") { e.preventDefault(); var b = el("tm-mesas").querySelector("button"); if (b) b.focus(); }
  });
  el("tm-cardapio").addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown") { e.preventDefault(); mover(itensDaTela(), document.activeElement, 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); var l = itensDaTela(); if (l.indexOf(document.activeElement) <= 0) el("tm-busca").focus(); else mover(l, document.activeElement, -1); }
  });
  el("tm-mesas").addEventListener("keydown", function (e) {
    var bs = Array.prototype.slice.call(el("tm-mesas").querySelectorAll("button"));
    if (e.key === "ArrowRight" || e.key === "ArrowDown") { e.preventDefault(); mover(bs, document.activeElement, 1); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") { e.preventDefault(); mover(bs, document.activeElement, -1); }
  });
  RestAtalhos.registrar([
    { tecla: "/", descricao: "Buscar prato", curto: "prato", dica: true, fn: function () { el("tm-busca").focus(); el("tm-busca").select(); } },
    { tecla: "m", descricao: "Escolher a mesa (digite o número e Enter)", curto: "mesa", dica: true, fn: function () { el("tm-mesa-busca").focus(); el("tm-mesa-busca").select(); } },
    { tecla: "Enter", descricao: "No prato: abrir. Na janela do prato: adicionar ao pedido", curto: "abrir", dica: true, fn: function () {
        var a = document.activeElement; if (a && a.classList && a.classList.contains("tm-item")) a.click(); } },
    { tecla: "Enter", ctrl: true, descricao: "Enviar o pedido à cozinha", curto: "enviar", dica: true, digitando: true, fn: function () { enviarPedido(); } },
    { tecla: "Escape", descricao: "Limpar a busca ou sair do campo", curto: "voltar", dica: true, digitando: true, fn: function () {
        var b = el("tm-busca"); if (b.value) { b.value = ""; pintarCardapio(); } else { b.blur(); } } },
  ]);
  window.addEventListener("online", function () { enviarFila(); carregarDados(); });
  window.addEventListener("offline", function () { estado.online = false; pintarStatus(); });
  setInterval(function () { enviarFila(); }, 15000);
  setInterval(carregarDados, 60000);
  pintarMesas(); pintarCardapio(); pintarCarrinho(); pintarFila(); pintarStatus();
  carregarDados().then(enviarFila);
  el("tm-mesa-busca").focus();
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/restaurante/terminal-sw.js", { scope: "/restaurante/" }).catch(function () { /* sem SW: só não abre offline */ });
  }
})();
