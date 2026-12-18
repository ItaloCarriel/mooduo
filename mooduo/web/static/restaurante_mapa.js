/* Salão em PDV: grade de mesas e comandas, painel lateral (sem recarregar a página) e o modal "Fechar conta".
   As regras ficam no servidor (conta, comanda e caixa de sempre); aqui só se troca o pedaço da tela.
   Atualiza quando o servidor avisa que algo mudou (mesmo aviso da tela da cozinha) e, de reserva, a cada 30 s.
   Teclado: setas passam de mesa em mesa, Enter mostra a mesa no painel, F fecha a conta, Esc fecha o painel ou volta às comandas.
   No modal: 1–9 escolhem a forma de pagamento, Enter registra, F finaliza (quando já pode).
   "/" busca; sino = só as mesas chamando; Exibir comandas/mesas e Tirar divisão ficam lembrados no navegador.
   Filtros (Todas, Livres, Ocupadas, Pediu a conta, Chamados) ficam lembrados na aba; /restaurante/mapa?fechar=<id> já abre a conta. */
(function () {
  var raiz = document.getElementById("salao-pdv");
  if (!raiz) return;
  var corpo = document.getElementById("salao-painel-corpo");
  var modal = document.getElementById("salao-modal");
  var modalCorpo = document.getElementById("salao-modal-corpo");
  var campoBusca = document.getElementById("salao-busca");
  var btnCheia = document.getElementById("salao-tela-cheia");
  var sel = null, aba = "pedidos", mudouNoModal = false, gradePendente = false, tentativas = 0, wsAberto = false;
  var filtro = "todas", busca = "";
  try { filtro = sessionStorage.getItem("mooduo.salao.filtro") || "todas"; } catch (e) { /* sem armazenamento */ }
  // Altura do salão = a janela menos o que fica acima dele (barra, caminho) e a barra de atalhos; o CSS faz a conta com estas duas medidas.
  function medirAltura() {
    var topo = raiz.getBoundingClientRect().top + (window.pageYOffset || 0);
    var atalhos = document.getElementById("rest-atalhos");
    raiz.style.setProperty("--salao-topo", Math.max(0, Math.round(topo)) + "px");
    raiz.style.setProperty("--salao-atalhos", (atalhos && atalhos.offsetHeight ? atalhos.offsetHeight : 0) + "px");
  }
  medirAltura(); window.addEventListener("load", medirAltura); window.addEventListener("resize", medirAltura);
  setTimeout(medirAltura, 300); setTimeout(medirAltura, 1200);
  var ESQUELETO = '<div class="salao-esqueleto" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></div><p class="sr-only">Carregando…</p>';
  var ERRO_REDE = '<div class="salao-estado salao-estado-erro" role="alert"><p class="o-nocontent-title">Sem conexão com o servidor</p>' +
    '<p>Confira a internet e tente de novo. Nada foi perdido.</p><button type="button" class="o-btn o-btn-secondary" data-painel-recarregar>Tentar de novo</button></div>';

  function $$(s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); }
  function cards() { return $$(".salao-card", raiz).filter(function (b) { return b.offsetParent !== null; }); }
  function moeda(v) { return "R$ " + v.toFixed(2).replace(".", ",").replace(/\B(?=(\d{3})+(?!\d))/g, "."); }
  function num(t) {
    var s = String(t || "").replace(/R\$|\s/g, "");
    if (s.indexOf(",") >= 0) s = s.replace(/\./g, "").replace(",", ".");
    var v = parseFloat(s); return isNaN(v) ? 0 : v;
  }
  function chave() {
    return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : Date.now() + "-" + Math.random().toString(16).slice(2);
  }
  function pedir(url, opcoes) {
    opcoes = opcoes || {};
    opcoes.credentials = "same-origin";
    opcoes.headers = Object.assign({ "X-Requested-With": "fetch" }, opcoes.headers || {});
    return fetch(url, opcoes).then(function (r) {
      if (r.redirected && /\/login/.test(r.url)) { location.href = r.url; throw new Error("login"); }
      return r.text();
    });
  }

  // ------------------------------------------------------------ seleção e painel
  function marcar() {
    $$(".salao-card", raiz).forEach(function (b) {
      var ok = sel && ((sel.mesa && b.dataset.mesa === sel.mesa) || (!sel.mesa && sel.comanda && b.dataset.comanda === sel.comanda && !b.dataset.mesa));
      b.classList.toggle("is-sel", !!ok);
      b.setAttribute("aria-pressed", ok ? "true" : "false");
    });
  }

  function urlPainel() {
    if (!sel) return "/restaurante/mapa/painel";
    return "/restaurante/mapa/painel?" + (sel.mesa ? "mesa=" + sel.mesa : "comanda=" + sel.comanda);
  }

  function mostrarPainel(html) {
    corpo.innerHTML = html;
    ligarPainel();
    var cab = corpo.querySelector("[data-painel-comanda]");
    if (sel) sel.comandaAberta = cab ? cab.getAttribute("data-painel-comanda") : null;
  }

  function carregarPainel(avisarErro) {
    return pedir(urlPainel()).then(mostrarPainel).catch(function (e) {
      if (avisarErro && String(e && e.message) !== "login") { corpo.innerHTML = ERRO_REDE; ligarPainel(); }
    });
  }

  function selecionar(b) {
    sel = { mesa: b.dataset.mesa || null, comanda: b.dataset.mesa ? null : (b.dataset.comanda || null) };
    marcar();
    raiz.classList.add("salao-aberto");
    corpo.setAttribute("aria-busy", "true");
    corpo.innerHTML = ESQUELETO;                     // mostra na hora que algo está vindo (sem piscar o painel antigo)
    return carregarPainel(true).then(function () { corpo.removeAttribute("aria-busy"); });
  }

  function aplicarAba() {
    $$(".salao-aba", corpo).forEach(function (t) { t.setAttribute("aria-selected", t.dataset.aba === aba ? "true" : "false"); });
    $$("[data-painel-aba]", corpo).forEach(function (s) { s.hidden = s.getAttribute("data-painel-aba") !== aba; });
  }

  function ligarPainel() {
    aplicarAba();
    $$(".salao-aba", corpo).forEach(function (t) { t.addEventListener("click", function () { aba = t.dataset.aba; aplicarAba(); }); });
    $$("[data-salao-fechar]", corpo).forEach(function (b) {
      b.addEventListener("click", function () { abrirModal(b.getAttribute("data-salao-fechar"), 0); });
    });
    $$("[data-salao-post]", corpo).forEach(function (b) {
      b.addEventListener("click", function () {
        b.disabled = true;
        b.classList.add("is-loading");
        pedir(b.getAttribute("data-salao-post"), { method: "POST" }).then(function (html) { mostrarPainel(html); atualizarGrade(); })
          .catch(function () { b.disabled = false; b.classList.remove("is-loading"); corpo.insertAdjacentHTML("afterbegin", '<div class="salao-msg salao-msg-erro" role="alert">Não foi possível salvar. Tente de novo.</div>'); });
      });
    });
    $$("[data-salao-dividir]", corpo).forEach(function (b) {
      b.addEventListener("click", function () { abrirModal(b.getAttribute("data-salao-dividir"), 2); });
    });
    $$("[data-painel-recarregar]", corpo).forEach(function (b) {
      b.addEventListener("click", function () { corpo.innerHTML = ESQUELETO; carregarPainel(true); });
    });
  }

  // ------------------------------------------------------------ filtros do salão (a legenda com contagem)
  function limpo(t) { return String(t || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""); }
  function aplicarFiltro() {
    var mapa = document.getElementById("salao-mapa");
    $$("[data-filtro]", raiz).forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.filtro === filtro ? "true" : "false"); });
    if (!mapa) return;
    var algum = false, filtrando = filtro !== "todas" || !!busca;
    $$(".sm-card", mapa).forEach(function (c) {
      var ok = (filtro === "todas" || c.dataset.estado === filtro || (filtro === "chamado" && c.dataset.chamado === "1")) &&
               (!busca || limpo(c.dataset.busca).indexOf(busca) >= 0);
      c.hidden = !ok;
      if (ok) algum = true;
    });
    $$(".mapa-area, .salao-soltas", mapa).forEach(function (sec) {
      sec.hidden = filtrando && !sec.querySelector(".sm-card:not([hidden])");
    });
    var vazio = mapa.querySelector(".salao-filtro-vazio");
    if (vazio) vazio.hidden = algum || !filtrando;
  }
  if (campoBusca) {
    campoBusca.addEventListener("input", function () { busca = limpo(campoBusca.value.trim()); aplicarFiltro(); });
    campoBusca.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { ev.stopPropagation(); campoBusca.value = ""; busca = ""; aplicarFiltro(); campoBusca.blur(); }
      else if (ev.key === "Enter") { var c = cards()[0]; if (c) { ev.preventDefault(); selecionar(c); } }
    });
  }
  var menuCfg = raiz.querySelector(".salao-menu");
  if (menuCfg) {
    menuCfg.addEventListener("click", function (ev) { if (ev.target.closest("a, button")) menuCfg.open = false; });
    document.addEventListener("click", function (ev) { if (menuCfg.open && !menuCfg.contains(ev.target)) menuCfg.open = false; });
  }

  raiz.addEventListener("click", function (ev) {
    var fb = ev.target.closest("[data-filtro]");
    if (fb && raiz.contains(fb)) {
      filtro = fb.dataset.filtro === filtro && filtro !== "todas" ? "todas" : fb.dataset.filtro;     // clicar de novo no filtro ativo desfaz
      if (fb.hasAttribute("data-limpar") && campoBusca) { campoBusca.value = ""; busca = ""; }
      try { sessionStorage.setItem("mooduo.salao.filtro", filtro); } catch (e) { /* */ }
      aplicarFiltro();
      return;
    }
    var b = ev.target.closest(".salao-card");
    if (b && raiz.contains(b)) { ev.preventDefault(); selecionar(b); return; }
    if (ev.target.closest("[data-gaveta-fechar]")) raiz.classList.remove("salao-aberto");
  });

  raiz.addEventListener("submit", function (ev) {
    var f = ev.target.closest("form[data-atender]");
    if (!f) return;
    ev.preventDefault();
    var b = f.querySelector("button"); if (b) { b.disabled = true; b.textContent = "Atendendo…"; }
    pedir(f.action, { method: "POST", body: new FormData(f) }).then(function () { atualizarGrade(true); })
      .catch(function () { f.submit(); });            // sem fetch: o envio normal (recarrega a página)
  });

  // ------------------------------------------------------------ modal "Fechar conta"
  function abrirModal(rid, dividir) {
    if (!rid) return;
    modalCorpo.innerHTML = '<div class="o-modal-body"><p class="o-muted">Carregando a conta…</p></div>';
    if (!modal.open) modal.showModal();
    pedir("/restaurante/mapa/comanda/" + rid + "/fechar" + (dividir ? "?dividir=" + dividir : "")).then(function (html) {
      mostrarModal(html);
      if (dividir) { var s = document.getElementById("salao-dividir-sec"); if (s) { s.open = true; s.scrollIntoView({ block: "start" }); } }
    }).catch(function () {
      modalCorpo.innerHTML = '<div class="o-modal-body">' + ERRO_REDE.replace("data-painel-recarregar", "data-modal-recarregar") + '</div>';
      var r = modalCorpo.querySelector("[data-modal-recarregar]");
      if (r) r.addEventListener("click", function () { abrirModal(rid, dividir); });
    });
  }

  function mostrarModal(html) { modalCorpo.innerHTML = html; ligarModal(); }

  function ligarModal() {
    $$("[data-chave]", modalCorpo).forEach(function (i) { i.value = chave(); });
    $$("[data-modal-fechar]", modalCorpo).forEach(function (b) { b.addEventListener("click", function () { modal.close(); }); });
    $$("form[data-salao-form]", modalCorpo).forEach(function (f) {
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        if (f.hasAttribute("data-finalizar") && !f.dataset.confirmado) {
          // primeiro toque só pede a confirmação na própria tela; o segundo fecha de verdade
          f.dataset.confirmado = "1";
          var aviso = modalCorpo.querySelector("[data-confirmar-finalizar]");
          if (aviso) aviso.hidden = false;
          var botao = f.querySelector("button[type=submit]");
          if (botao) { botao.textContent = "Confirmar fechamento"; botao.focus(); }
          return;
        }
        $$("button", f).forEach(function (b) { b.disabled = true; b.classList.add("is-loading"); });
        mudouNoModal = true;
        pedir(f.action, { method: "POST", body: new FormData(f) }).then(mostrarModal).catch(function () {
          $$("button", f).forEach(function (b) { b.disabled = false; b.classList.remove("is-loading"); });
          f.insertAdjacentHTML("beforebegin", '<div class="salao-msg salao-msg-erro" role="alert">Sem conexão: nada foi registrado. Tente de novo.</div>');
        });
      });
    });
    $$("form[data-salao-get]", modalCorpo).forEach(function (f) {
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        pedir(f.action + "?" + new URLSearchParams(new FormData(f)).toString()).then(function (html) {
          mostrarModal(html);
          var s = document.getElementById("salao-dividir-sec"); if (s) { s.open = true; s.scrollIntoView({ block: "start" }); }
        });
      });
    });
    var pagar = modalCorpo.querySelector("form[data-pagar]");
    if (pagar) {
      var valor = pagar.querySelector("[data-valor]"), rec = pagar.querySelector("[data-recebido]"), troco = pagar.querySelector("[data-troco]");
      var conta = function () {
        var dinheiro = (pagar.querySelector("input[name=forma]:checked") || {}).value === "dinheiro";
        $$("[data-so-dinheiro]", pagar).forEach(function (el) { el.hidden = !dinheiro; });
        var t = rec.value ? Math.max(num(rec.value) - num(valor.value), 0) : 0;
        troco.textContent = moeda(t);
      };
      pagar.addEventListener("change", conta);
      pagar.addEventListener("input", conta);
      $$("[data-nota]", pagar).forEach(function (b) {          // notas rápidas: o recebido em um toque
        b.addEventListener("click", function () {
          var n = b.dataset.nota;
          rec.value = n === "exato" ? valor.value : (n + ",00");
          conta();
        });
      });
      conta();
      var primeiro = pagar.querySelector("input[name=forma]:checked");
      if (primeiro) primeiro.focus();
    }
  }

  function digitando(el) {
    return el && (el.tagName === "TEXTAREA" || el.tagName === "SELECT" || (el.tagName === "INPUT" && !/^(radio|checkbox|button|submit)$/.test(el.type)));
  }
  modal.addEventListener("keydown", function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey || digitando(ev.target)) return;
    if (/^[1-9]$/.test(ev.key)) {
      var r = modalCorpo.querySelector('input[name=forma][data-tecla="' + ev.key + '"]');
      if (r) { ev.preventDefault(); r.checked = true; r.focus(); r.dispatchEvent(new Event("change", { bubbles: true })); }
    } else if (ev.key === "f" || ev.key === "F") {
      var fim = modalCorpo.querySelector("form[data-finalizar] button[type=submit]");
      if (fim && !fim.disabled) { ev.preventDefault(); fim.click(); }
    }
  });

  modal.addEventListener("close", function () {
    modalCorpo.innerHTML = "";
    if (mudouNoModal || gradePendente) { mudouNoModal = false; atualizarGrade(true); }
  });

  // ------------------------------------------------------------ rodapé: exibir comandas/mesas, tirar divisão e tela cheia
  // Botões (aria-pressed mostra se estão ligados). Sempre fica uma das duas visões: ligar uma ao desligar a outra troca de visão.
  function guardado(k, padrao) { try { var v = localStorage.getItem("mooduo.salao." + k); return v === null ? padrao : v === "1"; } catch (e) { return padrao; } }
  function guardar(k, v) { try { localStorage.setItem("mooduo.salao." + k, v ? "1" : "0"); } catch (e) { /* */ } }
  function botaoVisao(id, classe, outroId) {
    var el = document.getElementById(id);
    if (!el) return null;
    var obj = { el: el, ligado: guardado(id, true) };
    obj.por = function (v) {
      obj.ligado = v;
      el.setAttribute("aria-pressed", v ? "true" : "false");
      raiz.classList.toggle(classe, !v);
      guardar(id, v);
    };
    el.addEventListener("click", function () {
      var outro = document.getElementById(outroId);
      if (obj.ligado && outro && outro.getAttribute("aria-pressed") === "false") outro.click();
      obj.por(!obj.ligado);
    });
    return obj;
  }
  var vComandas = botaoVisao("salao-ver-comandas", "sem-comandas", "salao-ver-mesas");
  var vMesas = botaoVisao("salao-ver-mesas", "sem-mesas", "salao-ver-comandas");
  if (vComandas && vMesas) {
    if (!vComandas.ligado && !vMesas.ligado) { vComandas.ligado = vMesas.ligado = true; }
    vComandas.por(vComandas.ligado); vMesas.por(vMesas.ligado);
  }
  var btnDivisao = document.getElementById("salao-sem-divisao");
  if (btnDivisao) {
    var tirar = function (v) {
      raiz.classList.toggle("sem-divisao", v);
      btnDivisao.setAttribute("aria-pressed", v ? "true" : "false");
      btnDivisao.textContent = v ? "Pôr divisão" : "Tirar divisão";
      guardar("sem-divisao", v);
    };
    btnDivisao.addEventListener("click", function () { tirar(btnDivisao.getAttribute("aria-pressed") !== "true"); });
    tirar(guardado("sem-divisao", false));
  }
  if (btnCheia) {
    if (!document.documentElement.requestFullscreen) btnCheia.hidden = true;
    btnCheia.addEventListener("click", function () {
      if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(function () {});
    });
    document.addEventListener("fullscreenchange", function () {
      btnCheia.textContent = document.fullscreenElement ? "Sair da tela cheia" : "Tela cheia";
      raiz.classList.toggle("is-tela-cheia", !!document.fullscreenElement);
    });
  }

  // ------------------------------------------------------------ atualização dos status
  var espera = null;
  function atualizarGrade(agora) {
    if (modal.open && !agora) { gradePendente = true; return; }
    clearTimeout(espera);
    espera = setTimeout(function () {
      gradePendente = false;
      pedir("/restaurante/mapa").then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        var novo = doc.getElementById("salao-mapa");
        var sinoN = doc.getElementById("salao-sino-n"), sinoA = document.getElementById("salao-sino-n");
        if (sinoN && sinoA) { sinoA.textContent = sinoN.textContent; sinoA.hidden = sinoN.hidden; }
        var atual = document.getElementById("salao-mapa");
        if (!novo || !atual) return;
        var foco = document.activeElement && document.activeElement.classList.contains("salao-card")
          ? (document.activeElement.dataset.mesa || document.activeElement.dataset.comanda) : null;
        atual.innerHTML = novo.innerHTML;
        marcar();
        aplicarFiltro();
        if (foco) { var f = raiz.querySelector('[data-mesa="' + foco + '"], [data-comanda="' + foco + '"]'); if (f) f.focus(); }
        if (!modal.open) carregarPainel();
      }).catch(function () {});
    }, agora ? 0 : 400);
  }

  function conectar() {
    var proto = location.protocol === "https:" ? "wss://" : "ws://";
    var ws = new WebSocket(proto + location.host + "/restaurante/kds/ws");
    ws.onopen = function () { tentativas = 0; wsAberto = true; };
    ws.onmessage = function (m) { if (m.data === "mudou") atualizarGrade(); };
    ws.onclose = function () { wsAberto = false; tentativas += 1; setTimeout(conectar, Math.min(1000 * tentativas, 10000)); };
  }
  conectar();
  setInterval(function () { if (!document.hidden) atualizarGrade(); }, 30000);
  aplicarFiltro();
  var pedido = new URLSearchParams(location.search).get("fechar");   // vindo do caixa: já abre a conta
  if (pedido && /^[0-9a-f-]{36}$/i.test(pedido)) {
    var cartao = raiz.querySelector('.salao-card[data-comanda="' + pedido + '"]');
    if (cartao) selecionar(cartao); else carregarPainel();
    abrirModal(pedido, 0);
    if (history.replaceState) history.replaceState(null, "", location.pathname);
  } else {
    carregarPainel();
  }

  // ------------------------------------------------------------ teclado
  function colunas() {
    var bs = cards();
    if (bs.length < 2) return 1;
    var topo = bs[0].getBoundingClientRect().top, n = 0;
    bs.forEach(function (b) { if (Math.abs(b.getBoundingClientRect().top - topo) < 4) n += 1; });
    return Math.max(1, n);
  }
  function andar(passo) {
    if (modal.open) return;
    var bs = cards();
    if (!bs.length) return;
    var i = bs.indexOf(document.activeElement);
    bs[Math.max(0, Math.min(bs.length - 1, (i < 0 ? 0 : i + passo)))].focus();
  }
  if (window.RestAtalhos) {
    RestAtalhos.registrar([
      { tecla: "ArrowRight", descricao: "Próxima mesa", curto: "mesas", dica: true, fn: function () { andar(1); } },
      { tecla: "ArrowLeft", descricao: "Mesa anterior", fn: function () { andar(-1); } },
      { tecla: "ArrowDown", descricao: "Mesa abaixo", fn: function () { andar(colunas()); } },
      { tecla: "ArrowUp", descricao: "Mesa acima", fn: function () { andar(-colunas()); } },
      { tecla: "Enter", descricao: "Mostrar a mesa no painel", curto: "abrir", dica: true, fn: function () {
          var a = document.activeElement; if (a && a.classList.contains("salao-card")) selecionar(a); } },
      { tecla: "f", descricao: "Fechar a conta da mesa escolhida", curto: "fechar conta", dica: true, fn: function () { if (!modal.open && sel && sel.comandaAberta) abrirModal(sel.comandaAberta, 0); } },
      { tecla: "/", descricao: "Buscar mesa ou comanda", curto: "buscar", dica: true, fn: function () { if (campoBusca) { campoBusca.focus(); campoBusca.select(); } } },
      { tecla: "t", descricao: "Ir para a tela da cozinha", fn: function () { location.href = "/restaurante/kds"; } },
      { tecla: "Escape", descricao: "Fechar o painel ou voltar às comandas", curto: "voltar", dica: true, fn: function () {
          if (modal.open) return;
          if (raiz.classList.contains("salao-aberto") && window.matchMedia("(max-width: 900px)").matches) { raiz.classList.remove("salao-aberto"); return; }
          location.href = "/restaurante"; } },
    ]);
  }
})();
