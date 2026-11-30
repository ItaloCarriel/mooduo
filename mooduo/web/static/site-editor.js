/* Editor do site: arrasta um bloco da biblioteca, reordena e ajusta o que a lista permite. */
(function () {
  var raiz = document.getElementById("site-editor");
  var fonte = document.getElementById("site-arvore");
  if (!raiz || !fonte) return;
  var arvore = JSON.parse(fonte.textContent || "[]");
  var canvas = document.getElementById("site-canvas");
  var props = document.getElementById("site-props");
  var selecionado = null;
  var nomes = {secao: "Seção", grade: "Grade", texto: "Texto", imagem: "Imagem", botao: "Botão",
    divisor: "Divisor", formulario: "Formulário", video: "Vídeo", banner: "Banner", vitrine: "Vitrine",
    destaques: "Destaques", servicos: "Serviços e preços", depoimentos: "Depoimentos", galeria: "Galeria",
    contato: "Contato", whatsapp: "WhatsApp"};
  // listas editadas como texto: uma linha por item, campos separados por " | "
  var LISTAS = {
    destaques: {chaves: ["titulo", "texto"], ajuda: "Uma linha por item: Título | Texto"},
    servicos: {chaves: ["nome", "descricao", "preco", "duracao"], ajuda: "Uma linha por serviço: Nome | Descrição | Preço | Duração"},
    depoimentos: {chaves: ["texto", "autor", "detalhe"], ajuda: "Uma linha por depoimento: Texto | Autor | Detalhe"}
  };

  function id() {
    // randomUUID só existe em contexto seguro (https ou localhost). Pelo IP da rede (http://192.168...) ele falta,
    // e o servidor recusa id que não é UUID: gera um UUID v4 com getRandomValues, que existe em qualquer contexto.
    var c = window.crypto || {};
    if (c.randomUUID) return c.randomUUID();
    var b = new Uint8Array(16);
    if (c.getRandomValues) c.getRandomValues(b);
    else for (var k = 0; k < 16; k++) b[k] = Math.floor(Math.random() * 256);
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    var h = Array.prototype.map.call(b, function (x) { return (x + 0x100).toString(16).slice(1); }).join("");
    return h.slice(0, 8) + "-" + h.slice(8, 12) + "-" + h.slice(12, 16) + "-" + h.slice(16, 20) + "-" + h.slice(20);
  }
  function novo(tipo) {
    var base = {id: id(), tipo: tipo, props: {}, filhos: []};
    if (tipo === "secao") base.props = {fundo: "fundo", espaco: "m", borda: "nenhuma"};
    if (tipo === "grade") base.props = {colunas: 2};
    if (tipo === "texto") base.props = {texto: "Escreva aqui", estilo: "corpo"};
    if (tipo === "destaques") base.props = {titulo: "", estilo: "lista", itens: [{titulo: "Destaque", texto: "Explique em uma frase."}]};
    if (tipo === "servicos") base.props = {titulo: "Serviços", botao: "", url: "", itens: [{nome: "Serviço", descricao: "", preco: "", duracao: ""}]};
    if (tipo === "depoimentos") base.props = {titulo: "O que dizem os clientes", itens: [{texto: "Depoimento do cliente.", autor: "Nome", detalhe: ""}]};
    if (tipo === "galeria") base.props = {titulo: "", colunas: 3, itens: []};
    if (tipo === "contato") base.props = {titulo: "Onde estamos", horario: "Segunda a sexta, 8h às 18h"};
    if (tipo === "whatsapp") base.props = {titulo: "Fale com a gente", texto: "", rotulo: "Falar no WhatsApp", mensagem: "Olá!", estilo: "faixa"};
    if (tipo === "botao") base.props = {rotulo: "Saiba mais", url: "/"};
    if (tipo === "banner") base.props = {titulo: "Título", subtitulo: "", estilo: "cheio", selo: "", botao: "", url: "", botao2: "", url2: ""};
    if (tipo === "formulario") base.props = {titulo: "Fale conosco", botao: "Enviar", modo: "contato", opcoes: [], texto: ""};
    if (tipo === "vitrine") base.props = {titulo: "Destaques", fonte: "catalogo.produto", limite: 8, estilo: "cards"};
    if (tipo === "imagem") base.props = {midia_id: "", alt: ""};
    if (tipo === "video") base.props = {url: ""};
    return base;
  }
  function achar(lista, alvo, pai) {
    for (var i = 0; i < lista.length; i++) {
      if (lista[i].id === alvo) return {lista: lista, i: i, no: lista[i], pai: pai};
      if (lista[i].filhos) {
        var achou = achar(lista[i].filhos, alvo, lista[i]);
        if (achou) return achou;
      }
    }
    return null;
  }
  function aceitaFilho(no) { return no && (no.tipo === "secao" || no.tipo === "grade"); }

  function cartao(no) {
    var el = document.createElement("article");
    el.className = "site-bloco" + (selecionado === no.id ? " selecionado" : "");
    el.draggable = true;
    el.dataset.id = no.id;
    var head = document.createElement("header");
    head.textContent = nomes[no.tipo] || no.tipo;
    var resumo = document.createElement("div");
    resumo.textContent = (no.props && (no.props.texto || no.props.titulo || no.props.rotulo ||
      (no.props.itens && no.props.itens.length + " itens"))) || "";
    el.appendChild(head);
    el.appendChild(resumo);
    el.addEventListener("click", function (ev) { ev.stopPropagation(); selecionado = no.id; desenhar(); });
    el.addEventListener("dragstart", function (ev) {
      ev.dataTransfer.setData("text/bloco", no.id);
      ev.stopPropagation();
    });
    if (aceitaFilho(no)) {
      var zona = document.createElement("div");
      zona.className = "site-drop";
      zona.dataset.pai = no.id;
      (no.filhos || []).forEach(function (f) { zona.appendChild(cartao(f)); });
      el.appendChild(zona);
    }
    return el;
  }
  function desenhar() {
    canvas.innerHTML = "";
    var zona = document.createElement("div");
    zona.className = "site-drop";
    zona.dataset.pai = "";
    arvore.forEach(function (n) { zona.appendChild(cartao(n)); });
    canvas.appendChild(zona);
    desenharProps();
  }
  function campo(rotulo, valor, aoMudar, tipo) {
    var lab = document.createElement("label");
    lab.textContent = rotulo + " ";
    var input = document.createElement(tipo === "area" ? "textarea" : "input");
    input.value = valor || "";
    input.addEventListener("input", function () { aoMudar(input.value); });
    lab.appendChild(input);
    return lab;
  }
  function escolha(rotulo, valor, opcoes, aoMudar) {
    var lab = document.createElement("label");
    lab.textContent = rotulo + " ";
    var sel = document.createElement("select");
    opcoes.forEach(function (o) {
      var op = document.createElement("option");
      op.value = o[0]; op.textContent = o[1];
      if (o[0] === valor) op.selected = true;
      sel.appendChild(op);
    });
    sel.addEventListener("change", function () { aoMudar(sel.value); });
    lab.appendChild(sel);
    return lab;
  }
  function listaParaTexto(itens, chaves) {
    return (itens || []).map(function (it) {
      return chaves.map(function (k) { return it[k] || ""; }).join(" | ").replace(/( \| )+$/, "");
    }).join("\n");
  }
  function textoParaLista(txt, chaves) {
    return txt.split("\n").map(function (l) { return l.trim(); }).filter(Boolean).map(function (l) {
      var partes = l.split("|"), it = {};
      chaves.forEach(function (k, i) { it[k] = (partes[i] || "").trim(); });
      return it;
    });
  }
  function enviarImagem(aoEnviar) {
    var arq = document.createElement("input");
    arq.type = "file";
    arq.accept = "image/*";
    arq.addEventListener("change", function () {
      if (!arq.files[0]) return;
      var corpo = new FormData();
      corpo.append("arquivo", arq.files[0]);
      fetch(raiz.dataset.midia, {method: "POST", body: corpo}).then(function (r) { return r.json(); }).then(function (j) {
        if (j.id) { aoEnviar(j.id); desenhar(); }
        else window.alert(j.erro || "Não consegui enviar a imagem.");
      }).catch(function () { window.alert("Não consegui enviar a imagem. Confira a conexão e tente de novo."); });
    });
    return arq;
  }
  function desenharProps() {
    var guarda = props.querySelector("[data-fixo]");
    var painel = props.querySelector("[data-painel]");
    if (!painel) {
      painel = document.createElement("div");
      painel.dataset.painel = "1";
      props.insertBefore(painel, props.firstChild);
    }
    painel.innerHTML = "";
    var achou = selecionado ? achar(arvore, selecionado, null) : null;
    if (!achou) {
      painel.textContent = "Escolha um bloco para ajustar.";
      return;
    }
    var no = achou.no;
    painel.appendChild(document.createTextNode(nomes[no.tipo] || no.tipo));
    function set(chave, valor) { no.props[chave] = valor; }
    if (no.tipo === "texto") {
      painel.appendChild(campo("Texto", no.props.texto, function (v) { set("texto", v); }, "area"));
      painel.appendChild(escolha("Estilo", no.props.estilo || "corpo",
        [["corpo", "Parágrafo"], ["titulo", "Título"], ["destaque", "Texto em destaque"]], function (v) { set("estilo", v); }));
    }
    if (no.tipo === "banner") {
      painel.appendChild(escolha("Estilo", no.props.estilo || "cheio",
        [["cheio", "Cor ou foto de fundo"], ["dividido", "Texto e foto lado a lado"], ["centro", "Centralizado e leve"]],
        function (v) { set("estilo", v); }));
      painel.appendChild(campo("Selo (texto pequeno acima)", no.props.selo, function (v) { set("selo", v); }));
      painel.appendChild(campo("Título", no.props.titulo, function (v) { set("titulo", v); }));
      painel.appendChild(campo("Subtítulo", no.props.subtitulo, function (v) { set("subtitulo", v); }));
      painel.appendChild(campo("Botão principal", no.props.botao, function (v) { set("botao", v); }));
      painel.appendChild(campo("Endereço do botão principal", no.props.url, function (v) { set("url", v); }));
      painel.appendChild(campo("Segundo botão", no.props.botao2, function (v) { set("botao2", v); }));
      painel.appendChild(campo("Endereço do segundo botão", no.props.url2, function (v) { set("url2", v); }));
    }
    if (LISTAS[no.tipo]) {
      var cfg = LISTAS[no.tipo];
      painel.appendChild(campo("Título", no.props.titulo, function (v) { set("titulo", v); }));
      painel.appendChild(campo("Itens", listaParaTexto(no.props.itens, cfg.chaves), function (v) {
        set("itens", textoParaLista(v, cfg.chaves));
      }, "area"));
      var ajuda = document.createElement("p");
      ajuda.className = "site-props-ajuda";
      ajuda.textContent = cfg.ajuda;
      painel.appendChild(ajuda);
      if (no.tipo === "destaques") painel.appendChild(escolha("Estilo", no.props.estilo || "lista",
        [["lista", "Lista com faixa"], ["passos", "Passos numerados"]], function (v) { set("estilo", v); }));
      if (no.tipo === "servicos") {
        painel.appendChild(campo("Botão", no.props.botao, function (v) { set("botao", v); }));
        painel.appendChild(campo("Endereço do botão", no.props.url, function (v) { set("url", v); }));
      }
    }
    if (no.tipo === "galeria") {
      no.props.itens = no.props.itens || [];
      painel.appendChild(campo("Título", no.props.titulo, function (v) { set("titulo", v); }));
      painel.appendChild(escolha("Colunas", String(no.props.colunas || 3), [["2", "2"], ["3", "3"], ["4", "4"]],
        function (v) { set("colunas", Number(v)); }));
      painel.appendChild(campo("Legendas (uma por foto, na ordem)", no.props.itens.map(function (g) { return g.legenda || ""; }).join("\n"),
        function (v) {
          var linhas = v.split("\n");
          no.props.itens.forEach(function (g, i) { g.legenda = (linhas[i] || "").trim(); });
        }, "area"));
      painel.appendChild(document.createTextNode("Adicionar foto: "));
      painel.appendChild(enviarImagem(function (mid) {
        var vazia = no.props.itens.filter(function (g) { return !g.midia_id; })[0];
        if (vazia) vazia.midia_id = mid; else no.props.itens.push({midia_id: mid, legenda: ""});
      }));
    }
    if (no.tipo === "contato") {
      painel.appendChild(campo("Título", no.props.titulo, function (v) { set("titulo", v); }));
      painel.appendChild(campo("Horário", no.props.horario, function (v) { set("horario", v); }, "area"));
      var obs = document.createElement("p");
      obs.className = "site-props-ajuda";
      obs.textContent = "Endereço, telefone e e-mail vêm do cadastro da empresa. O WhatsApp vem do Visual do site.";
      painel.appendChild(obs);
    }
    if (no.tipo === "whatsapp") {
      painel.appendChild(escolha("Estilo", no.props.estilo || "faixa", [["faixa", "Faixa colorida"], ["botao", "Só o botão"]],
        function (v) { set("estilo", v); }));
      painel.appendChild(campo("Título", no.props.titulo, function (v) { set("titulo", v); }));
      painel.appendChild(campo("Texto", no.props.texto, function (v) { set("texto", v); }));
      painel.appendChild(campo("Botão", no.props.rotulo, function (v) { set("rotulo", v); }));
      painel.appendChild(campo("Mensagem que já vem escrita", no.props.mensagem, function (v) { set("mensagem", v); }));
    }
    if (no.tipo === "botao") {
      painel.appendChild(campo("Texto", no.props.rotulo, function (v) { set("rotulo", v); }));
      painel.appendChild(campo("Endereço", no.props.url, function (v) { set("url", v); }));
    }
    if (no.tipo === "grade") painel.appendChild(campo("Colunas (1 a 4)", no.props.colunas, function (v) { set("colunas", Number(v) || 2); }));
    if (no.tipo === "secao") {
      painel.appendChild(campo("Fundo (fundo, superficie, primaria, secundaria, texto ou #RRGGBB)", no.props.fundo, function (v) { set("fundo", v); }));
      painel.appendChild(campo("Espaço (s, m, l)", no.props.espaco, function (v) { set("espaco", v); }));
      painel.appendChild(campo("Borda (nenhuma, fina, card)", no.props.borda, function (v) { set("borda", v); }));
    }
    if (no.tipo === "imagem" || no.tipo === "banner") {
      painel.appendChild(enviarImagem(function (mid) { no.props.midia_id = mid; }));
      if (no.tipo === "imagem") painel.appendChild(campo("Descrição", no.props.alt, function (v) { set("alt", v); }));
    }
    if (no.tipo === "video") painel.appendChild(campo("YouTube ou Vimeo", no.props.url, function (v) { set("url", v); }));
    if (no.tipo === "formulario") {
      painel.appendChild(escolha("Tipo", no.props.modo || "contato",
        [["contato", "Contato"], ["agendamento", "Agendamento"], ["reserva", "Reserva de mesa"], ["orcamento", "Orçamento"]],
        function (v) { set("modo", v); }));
      painel.appendChild(campo("Título", no.props.titulo, function (v) { set("titulo", v); }));
      painel.appendChild(campo("Texto de apoio", no.props.texto, function (v) { set("texto", v); }));
      painel.appendChild(campo("Opções (uma por linha)", (no.props.opcoes || []).join("\n"), function (v) {
        set("opcoes", v.split("\n").map(function (x) { return x.trim(); }).filter(Boolean));
      }, "area"));
      painel.appendChild(campo("Botão", no.props.botao, function (v) { set("botao", v); }));
    }
    if (no.tipo === "vitrine") {
      painel.appendChild(campo("Título", no.props.titulo, function (v) { set("titulo", v); }));
      painel.appendChild(campo("Origem (catalogo.produto ou rest.item)", no.props.fonte, function (v) { set("fonte", v); }));
      painel.appendChild(campo("Quantidade", no.props.limite, function (v) { set("limite", Number(v) || 8); }));
      painel.appendChild(escolha("Estilo", no.props.estilo || "cards", [["cards", "Cartões"], ["lista", "Lista (cardápio)"]],
        function (v) { set("estilo", v); }));
    }
    var barra = document.createElement("p");
    ["Subir", "Descer", "Excluir"].forEach(function (rotulo, idx) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "o-btn o-btn-secondary";
      b.textContent = rotulo;
      b.addEventListener("click", function () {
        if (idx === 2) { achou.lista.splice(achou.i, 1); selecionado = null; }
        else if (idx === 0 && achou.i > 0) achou.lista.splice(achou.i - 1, 0, achou.lista.splice(achou.i, 1)[0]);
        else if (idx === 1 && achou.i < achou.lista.length - 1) achou.lista.splice(achou.i + 1, 0, achou.lista.splice(achou.i, 1)[0]);
        desenhar();
      });
      barra.appendChild(b);
    });
    painel.appendChild(barra);
    if (guarda) props.appendChild(guarda);
  }

  function soltar(destinoId, blocoId, tipo) {
    var item = tipo ? novo(tipo) : null;
    if (!item && blocoId) {
      var achou = achar(arvore, blocoId, null);
      if (!achou) return;
      if (destinoId === blocoId) return;
      item = achou.lista.splice(achou.i, 1)[0];
    }
    if (!item) return;
    if (!destinoId) { arvore.push(item); return; }
    var pai = achar(arvore, destinoId, null);
    if (!pai || !aceitaFilho(pai.no)) { arvore.push(item); return; }
    pai.no.filhos = pai.no.filhos || [];
    pai.no.filhos.push(item);
  }
  canvas.addEventListener("dragover", function (ev) { ev.preventDefault(); });
  canvas.addEventListener("drop", function (ev) {
    ev.preventDefault();
    var zona = ev.target.closest("[data-pai]");
    var destino = zona ? zona.dataset.pai : "";
    var tipo = ev.dataTransfer.getData("text/tipo");
    var blocoId = ev.dataTransfer.getData("text/bloco");
    soltar(destino, blocoId, tipo);
    selecionado = null;
    desenhar();
  });
  raiz.querySelectorAll("[data-tipo]").forEach(function (botao) {
    botao.addEventListener("dragstart", function (ev) { ev.dataTransfer.setData("text/tipo", botao.dataset.tipo); });
    botao.addEventListener("click", function () { soltar(selecionado || "", "", botao.dataset.tipo); desenhar(); });
  });
  document.getElementById("site-salvar").addEventListener("click", function () {
    var botao = document.getElementById("site-salvar");
    botao.disabled = true;
    botao.textContent = "Salvando…";
    fetch(raiz.dataset.salvar, {method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify({arvore: arvore})})
      .then(function (r) { return r.json().then(function (j) { return {ok: r.ok, j: j}; }); })
      .then(function (res) {
        botao.disabled = false;
        botao.textContent = res.ok ? "Rascunho salvo" : "Não salvou";
        if (!res.ok && res.j && res.j.erro) window.alert(res.j.erro);   // diz o motivo (bloco inválido, texto longo...)
        if (res.ok) {
          var previa = document.getElementById("site-previa");
          previa.src = previa.src.split("?")[0] + "?t=" + Date.now();
        }
      })
      .catch(function () { botao.disabled = false; botao.textContent = "Não salvou"; });
  });
  document.querySelectorAll("[data-largura]").forEach(function (b) {
    b.addEventListener("click", function () {
      document.getElementById("site-previa").style.width = b.dataset.largura + "px";
    });
  });
  desenhar();
})();
