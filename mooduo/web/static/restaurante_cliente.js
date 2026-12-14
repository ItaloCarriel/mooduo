/* Tablet da mesa (cliente): busca e filtros, lista de pratos por categoria, form do prato em janela, carrinho e kanban de
   pedidos. Sem login. O carrinho fica só neste aparelho (sessionStorage) e é enviado ao garçom de uma vez. */
(function () {
  var raiz = document.getElementById("cl-raiz");
  if (!raiz) return;
  var aceita = raiz.dataset.aceita === "1";
  var CHAVE = "mooduo.cliente." + raiz.dataset.cid + "." + raiz.dataset.codigo;
  var busca = document.getElementById("cl-busca"), vazio = document.getElementById("cl-vazio");
  var lista = document.getElementById("cl-carrinho-lista"), vazioCarrinho = document.getElementById("cl-carrinho-vazio");
  var erroBox = document.getElementById("cl-carrinho-erro"), totalBox = document.getElementById("cl-total");
  var enviarBtn = document.getElementById("cl-enviar"), contador = document.getElementById("cl-contador");
  var aviso = document.getElementById("cl-aviso");
  var dietas = {}, evitar = {}, ativa = "cat-1", carrinho = [];

  function no(tag, cls, txt) { var n = document.createElement(tag); if (cls) n.className = cls; if (txt != null) n.textContent = txt; return n; }
  function brl(v) { return "R$ " + Number(v).toFixed(2).replace(".", ","); }
  function partes(v) { return v ? v.split("|") : []; }
  function lerCarrinho() { try { return JSON.parse(sessionStorage.getItem(CHAVE)) || []; } catch (e) { return []; } }
  function gravar() { try { sessionStorage.setItem(CHAVE, JSON.stringify(carrinho)); } catch (e) { /* sem armazenamento: o carrinho vale só nesta tela */ } }
  function avisar(texto) { aviso.textContent = texto; aviso.hidden = false; }
  function botao(op, i, txt, rotulo) {
    var b = no("button", "", txt); b.type = "button"; b.dataset.op = op; b.dataset.linha = String(i); b.setAttribute("aria-label", rotulo); return b;
  }

  function mostrar(nome) {
    ["cardapio", "carrinho", "pedidos"].forEach(function (n) { document.getElementById("cl-sec-" + n).hidden = n !== nome; });
    raiz.querySelectorAll("[data-nav]").forEach(function (b) {
      var on = b.dataset.nav === nome;
      b.classList.toggle("cl-ativo", on);
      if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    });
    if (nome === "carrinho") pintarCarrinho();
    window.scrollTo(0, 0);
  }

  function filtrando() { return !!(busca.value || "").trim() || Object.keys(dietas).length > 0 || Object.keys(evitar).length > 0; }

  function filtrar() {
    var f = (busca.value || "").trim().toLowerCase(), visiveis = 0, filtro = filtrando();
    raiz.querySelectorAll(".cl-item").forEach(function (it) {
      var ds = partes(it.dataset.dieta), cs = partes(it.dataset.contem);
      var ok = (!f || it.dataset.busca.indexOf(f) >= 0)
        && Object.keys(dietas).every(function (d) { return ds.indexOf(d) >= 0 || (d === "Vegetariano" && ds.indexOf("Vegano") >= 0); })
        && Object.keys(evitar).every(function (a) { return cs.indexOf(a) < 0; });
      it.hidden = !ok;
      if (ok) visiveis += 1;
    });
    // busca ou filtro ativo mostra as categorias com resultado; sem filtro, só a aba escolhida
    raiz.querySelectorAll(".cl-cat").forEach(function (c) {
      c.hidden = filtro ? !c.querySelector(".cl-item:not([hidden])") : c.id !== ativa;
    });
    raiz.querySelectorAll(".cl-tab").forEach(function (t) {
      var on = t.dataset.cat === ativa;
      t.classList.toggle("cl-ativo", on);
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.hidden = filtro;
    });
    vazio.hidden = !filtro || visiveis > 0;
  }

  function atualizarContador() {
    var n = carrinho.reduce(function (s, c) { return s + c.quantidade; }, 0);
    contador.textContent = String(n);
    contador.hidden = n === 0;
    enviarBtn.disabled = !carrinho.length || !aceita;
  }

  function pintarCarrinho() {
    lista.textContent = "";
    vazioCarrinho.hidden = carrinho.length > 0;
    var total = 0;
    carrinho.forEach(function (c, i) {
      total += c.preco * c.quantidade;
      var linha = no("div", "cl-carrinho-linha");
      if (c.foto) { var img = no("img"); img.src = c.foto; img.alt = ""; linha.appendChild(img); }
      else linha.appendChild(no("span", "cl-foto cl-sem-foto"));
      var texto = no("div", "cl-texto");
      texto.appendChild(no("b", "", c.nome));
      if (c.mods.length) texto.appendChild(no("span", "cl-desc", c.mods.join(", ")));
      if (c.observacao) texto.appendChild(no("span", "cl-desc", "Obs.: " + c.observacao));
      texto.appendChild(no("span", "cl-preco", brl(c.preco * c.quantidade)));
      linha.appendChild(texto);
      var q = no("div", "cl-qtd");
      q.appendChild(botao("menos", i, "−", "Diminuir " + c.nome));
      q.appendChild(no("span", "", String(c.quantidade)));
      q.appendChild(botao("mais", i, "+", "Aumentar " + c.nome));
      q.appendChild(botao("remover", i, "Remover", "Remover " + c.nome));
      linha.appendChild(q);
      lista.appendChild(linha);
    });
    totalBox.textContent = brl(total);
    atualizarContador();
  }

  // clique: menu, abas, janela do prato, miniaturas e ajustes do carrinho
  raiz.addEventListener("click", function (e) {
    var op = e.target.closest("[data-op]");
    if (op && lista.contains(op)) {
      var i = Number(op.dataset.linha), c = carrinho[i];
      if (!c) return;
      if (op.dataset.op === "mais") c.quantidade = Math.min(10, c.quantidade + 1);
      else if (op.dataset.op === "menos") c.quantidade = Math.max(1, c.quantidade - 1);
      else carrinho.splice(i, 1);
      gravar(); pintarCarrinho();
      return;
    }
    var nav = e.target.closest("[data-nav]");
    if (nav) { mostrar(nav.dataset.nav); return; }
    var tab = e.target.closest(".cl-tab");
    if (tab) { ativa = tab.dataset.cat; filtrar(); return; }
    var abrir = e.target.closest("[data-abrir]");
    if (abrir) { var d = document.getElementById(abrir.dataset.abrir); if (d && d.showModal) d.showModal(); return; }
    var fechar = e.target.closest("[data-fechar], [data-dialog-close]");
    if (fechar) { fechar.closest("dialog").close(); return; }
    var mini = e.target.closest(".cl-mini");
    if (mini) {
      var dlg = mini.closest("dialog"), img = dlg.querySelector(".cl-grande");
      img.setAttribute("src", img.getAttribute("src").replace(/\/foto\/([0-9a-f-]+)\/[a-z0-9]+/, "/foto/$1/" + mini.dataset.slot));
    }
  });

  // form do prato: valida as opções e põe no carrinho (sem JavaScript o form posta direto, como antes)
  raiz.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.classList.contains("cl-form")) return;
    e.preventDefault();
    if (!aceita) return;
    var dlg = form.closest("dialog"), erro = form.querySelector(".cl-erro");
    var mods = [], nomes = [], extra = 0, faltou = "";
    form.querySelectorAll("fieldset.rest-grupo").forEach(function (g) {
      var marc = Array.prototype.slice.call(g.querySelectorAll("input[name=mod]:checked"));
      var min = Number(g.dataset.minimo || 0), max = Number(g.dataset.maximo || 0);
      if (marc.length < min || (max && marc.length > max)) faltou = faltou || g.dataset.nome;
      marc.forEach(function (m) { mods.push(m.value); nomes.push(m.dataset.nome); extra += Number(m.dataset.extra || 0); });
    });
    if (faltou) { erro.textContent = "Confira as opções de " + faltou + "."; erro.hidden = false; return; }
    var qtd = Math.min(10, Math.max(1, parseInt(form.querySelector("input[name=quantidade]").value, 10) || 1));
    carrinho.push({
      item_id: dlg.dataset.id, nome: dlg.dataset.nome, preco: Number(dlg.dataset.preco) + extra, foto: dlg.dataset.foto || "",
      mod: mods, mods: nomes, quantidade: qtd,
      observacao: (form.querySelector("input[name=observacao]").value || "").trim().slice(0, 120)
    });
    gravar();
    form.reset();
    erro.hidden = true;
    dlg.close();
    atualizarContador();
    avisar(dlg.dataset.nome + " adicionado ao carrinho.");
  });

  document.addEventListener("click", function (e) {          // toque fora da janela fecha
    if (e.target.tagName === "DIALOG" && e.target.classList.contains("cl-detalhe")) e.target.close();
  });

  // envio do carrinho: vai em ordem; o que o servidor já aceitou sai do carrinho, o resto fica para tentar de novo
  enviarBtn.addEventListener("click", function () {
    if (!carrinho.length || !aceita) return;
    enviarBtn.disabled = true;
    enviarBtn.textContent = "Enviando…";
    erroBox.hidden = true;
    var itens = carrinho.map(function (c) {
      return { item_id: c.item_id, quantidade: c.quantidade, mod: c.mod, observacao: c.observacao };
    });
    fetch(raiz.dataset.urlLote, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify({ itens: itens })
    }).then(function (r) {
      return r.json().catch(function () { return { ok: false, enviados: 0, erro: "Resposta inesperada do servidor." }; });
    }).then(function (d) {
      carrinho = carrinho.slice(Number(d.enviados) || 0);
      gravar();
      if (d.ok) { window.location.href = raiz.dataset.urlPagina + "?ok=1"; return; }
      erroBox.textContent = d.erro || "Não consegui enviar o pedido.";
      erroBox.hidden = false;
      pintarCarrinho();
    }).catch(function () {
      erroBox.textContent = "Sem conexão. Confira em Meus pedidos se o pedido chegou antes de enviar de novo.";
      erroBox.hidden = false;
    }).then(function () {
      enviarBtn.textContent = "Enviar pedido ao garçom";
      atualizarContador();
    });
  });

  busca.addEventListener("input", filtrar);
  raiz.querySelectorAll(".cl-chip").forEach(function (b) {
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", function () {
      var alvo = b.dataset.nao ? evitar : dietas, chave = b.dataset.nao || b.dataset.dieta;
      if (alvo[chave]) { delete alvo[chave]; b.classList.remove("cl-ativo"); b.setAttribute("aria-pressed", "false"); }
      else { alvo[chave] = true; b.classList.add("cl-ativo"); b.setAttribute("aria-pressed", "true"); }
      filtrar();
    });
  });

  carrinho = lerCarrinho();
  atualizarContador();
  filtrar();
})();
