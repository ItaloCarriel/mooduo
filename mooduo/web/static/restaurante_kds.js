/* KDS: a lista vem de /restaurante/kds/dados; o WebSocket só avisa que mudou (nada de polling constante).
   Se a conexão cair, a tela tenta de novo e, enquanto isso, atualiza a cada 15 s para a cozinha não ficar cega. */
(function () {
  var quadro = document.getElementById("kds-quadro");
  if (!quadro) return;
  var estacao = quadro.dataset.estacao || "todas";
  var vazio = document.getElementById("kds-vazio");
  var status = document.getElementById("kds-conexao");
  var itens = [];
  var socket = null, reserva = null, tentativas = 0;
  var ROTULO = { salao: "Salão", retirada: "Retirada", delivery: "Delivery" };
  var ESTADO = { enviado: "Novo", preparando: "Preparando", pronto: "Pronto" };

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  function botao(texto, acao, id, cls) {
    var b = el("button", "o-btn " + cls, texto);
    b.type = "button";
    b.addEventListener("click", function () { mover(id, acao, b); });
    return b;
  }

  function cartao(i) {
    var atraso = i.espera_min >= 15 ? " kds-atrasado" : (i.espera_min >= 8 ? " kds-atencao" : "");
    var c = el("article", "kds-cartao kds-" + i.estado + atraso);
    var topo = el("header", "kds-topo");
    var onde = i.tipo === "salao" ? "Mesa " + i.mesa : (ROTULO[i.tipo] + (i.cliente ? " · " + i.cliente : ""));
    topo.appendChild(el("strong", null, onde));
    topo.appendChild(el("span", "kds-comanda", i.comanda));
    topo.appendChild(el("span", "kds-tempo", i.espera_min + " min"));
    c.appendChild(topo);
    c.appendChild(el("p", "kds-prato", i.quantidade + "× " + i.descricao));
    if (i.modificadores.length) c.appendChild(el("p", "kds-mods", i.modificadores.join(", ")));
    if (i.observacao) c.appendChild(el("p", "kds-obs", "Obs.: " + i.observacao));
    var rod = el("footer", "kds-acoes");
    rod.appendChild(el("span", "o-badge", ESTADO[i.estado] || i.estado));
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

  function desenhar() {
    quadro.textContent = "";
    itens.forEach(function (i) { quadro.appendChild(cartao(i)); });
    vazio.hidden = itens.length > 0;
  }

  function carregar() {
    return fetch("/restaurante/kds/dados?estacao=" + encodeURIComponent(estacao), { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
      .then(function (d) { itens = d.itens || []; desenhar(); })
      .catch(function () { status.textContent = "Sem conexão com o servidor"; });
  }

  function mover(id, acao, btn) {
    btn.disabled = true;
    fetch("/restaurante/kds/item/" + id + "/" + acao, { method: "POST", credentials: "same-origin" })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (x) {
        if (!x.ok) window.alert(x.j.erro || "Não foi possível.");
        return carregar();
      })
      .catch(function () { btn.disabled = false; });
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

  reserva = setInterval(function () {                 // reserva leve; também atualiza os minutos de espera
    carregar();
  }, 15000);
  carregar();
  conectar();
})();
