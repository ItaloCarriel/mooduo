/* Atalhos de teclado do restaurante, iguais em todas as telas: "?" mostra a lista, Esc volta, Enter confirma.
   Cada tela registra os seus. Com o foco num campo de texto só valem os atalhos marcados como "digitando" (Esc, Ctrl+Enter). */
(function (w) {
  var lista = [];
  var ajuda = null;

  function digitando(e) {
    var t = e.target;
    return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
  }

  function casa(e, a) {
    var k = (e.key || "").toLowerCase();
    if (k !== a.tecla.toLowerCase()) return false;
    var cmd = e.ctrlKey || e.metaKey;
    if (a.ctrl) return cmd && !e.altKey;
    return !cmd && !e.altKey;
  }

  function rotuloTecla(a) {
    var nomes = { escape: "Esc", enter: "Enter", arrowup: "↑", arrowdown: "↓", arrowleft: "←", arrowright: "→", " ": "Espaço" };
    var t = nomes[a.tecla.toLowerCase()] || (a.tecla.length === 1 ? a.tecla.toUpperCase() : a.tecla);
    return (a.ctrl ? "Ctrl + " : "") + t;
  }

  function criarAjuda() {
    var d = document.createElement("dialog");
    d.className = "o-dialog rest-ajuda";
    d.setAttribute("aria-label", "Atalhos de teclado");
    var f = document.createElement("form");
    f.method = "dialog";
    var h = document.createElement("h3");
    h.textContent = "Atalhos de teclado";
    f.appendChild(h);
    var t = document.createElement("table");
    t.className = "rest-ajuda-tabela";
    f.appendChild(t);
    var p = document.createElement("p");
    p.className = "o-muted";
    p.textContent = "Tudo também funciona por toque. Tab e Shift+Tab passam de um campo ao outro.";
    f.appendChild(p);
    var b = document.createElement("button");
    b.className = "o-btn o-btn-primary";
    b.textContent = "Fechar (Esc)";
    f.appendChild(b);
    d.appendChild(f);
    document.body.appendChild(d);
    return d;
  }

  function mostrarAjuda() {
    if (!ajuda) ajuda = criarAjuda();
    var tab = ajuda.querySelector("table");
    tab.textContent = "";
    lista.concat([{ tecla: "?", descricao: "Mostrar esta lista" }]).forEach(function (a) {
      var tr = document.createElement("tr");
      var k = document.createElement("td");
      var kbd = document.createElement("kbd");
      kbd.textContent = rotuloTecla(a);
      k.appendChild(kbd);
      var d = document.createElement("td");
      d.textContent = a.descricao;
      tr.appendChild(k);
      tr.appendChild(d);
      tab.appendChild(tr);
    });
    if (!ajuda.open) ajuda.showModal();
  }

  function barra() {
    var b = document.getElementById("rest-atalhos");
    if (!b) {
      b = document.createElement("div");
      b.id = "rest-atalhos";
      b.className = "rest-atalhos";
      b.setAttribute("aria-hidden", "true");
      document.body.appendChild(b);
    }
    b.textContent = "";
    lista.filter(function (a) { return a.dica; }).concat([{ tecla: "?", descricao: "Atalhos", dica: true }]).forEach(function (a) {
      var s = document.createElement("span");
      var kbd = document.createElement("kbd");
      kbd.textContent = rotuloTecla(a);
      s.appendChild(kbd);
      s.appendChild(document.createTextNode(" " + (a.curto || a.descricao)));
      b.appendChild(s);
    });
  }

  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented) return;
    if (e.key === "?" && !digitando(e)) { e.preventDefault(); mostrarAjuda(); return; }
    var aberto = document.querySelector("dialog[open]");
    for (var i = 0; i < lista.length; i++) {
      var a = lista[i];
      if (!casa(e, a)) continue;
      if (aberto && !a.emDialogo) continue;                 // o diálogo aberto cuida do próprio Enter e Esc
      if (digitando(e) && !a.digitando) continue;
      if (a.fn(e) === false) continue;                      // a tela recusou: a tecla segue o caminho normal
      e.preventDefault();
      return;
    }
  });

  w.RestAtalhos = {
    /** [{tecla, descricao, fn, ctrl?, digitando?, emDialogo?, dica?, curto?}] */
    registrar: function (itens) {
      lista = lista.concat(itens);
      barra();
    },
    ajuda: mostrarAjuda,
    digitando: digitando,
  };
})(window);
