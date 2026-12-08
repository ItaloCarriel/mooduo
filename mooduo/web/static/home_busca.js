// Busca da home, como a paleta de comandos do Odoo: com o foco na tela (nenhum campo ativo), começar a digitar abre a
// caixa com o texto já digitado; Ctrl+K (Cmd+K no Mac) também abre. Procura nos apps e menus que a pessoa vê na barra
// (lista pronta do servidor em #o-home-busca-dados, montada por busca_menus.itens_busca: já respeita módulo, ramo,
// grupos, perfil e personalização). Sem diferenciar maiúsculas e acentos; cada palavra digitada precisa aparecer no
// nome do app ou no caminho do menu. Setas navegam, Enter abre, Ctrl+Enter abre em nova aba, Esc fecha.
(function () {
  "use strict";
  var dlg = document.getElementById("o-home-busca");
  var dados = document.getElementById("o-home-busca-dados");
  if (!dlg || !dados) return;
  var q = dlg.querySelector("[data-cmd-q]"), lista = dlg.querySelector("[data-cmd-lista]");
  if (!q || !lista) return;

  var itens;
  try { itens = JSON.parse(dados.textContent || "[]"); } catch (e) { itens = []; }
  if (!Array.isArray(itens)) itens = [];

  function normalizar(s) {
    return String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
  }
  // só endereços internos (o servidor já manda assim; a trava evita "javascript:" se a lista vier errada)
  itens = itens.filter(function (it) { return it && typeof it.href === "string" && /^\/(?![\/\\])/.test(it.href); });
  itens.forEach(function (it) {
    it.rotulo = it.tipo === "app" ? String(it.nome) : (it.caminho || [it.nome]).join(" / ");
    it._nome = normalizar(it.nome);
    it._texto = normalizar(it.rotulo);
  });

  // apps primeiro, depois menus; dentro de cada grupo, nome que começa com o texto > nome que contém > só o caminho
  function filtrar(texto) {
    var t = normalizar(texto).replace(/^\/\s*/, "");          // "/" no começo é o atalho do Odoo para menus
    var palavras = t ? t.split(" ") : [];
    var achados = itens.filter(function (it) {
      return palavras.every(function (p) { return it._texto.indexOf(p) >= 0; });
    });
    function nota(it) { return !t ? 0 : it._nome.indexOf(t) === 0 ? 0 : it._nome.indexOf(t) >= 0 ? 1 : 2; }
    function ordenar(grupo) {
      return grupo.map(function (it, i) { return [nota(it), i, it]; })
        .sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; })
        .map(function (x) { return x[2]; });
    }
    return {
      apps: ordenar(achados.filter(function (it) { return it.tipo === "app"; })),
      menus: ordenar(achados.filter(function (it) { return it.tipo !== "app"; }))
    };
  }

  var vistos = [], ativo = -1;

  function icone(key) {
    var tpl = dlg.querySelector('template[data-cmd-icone="' + String(key).replace(/[^\w-]/g, "") + '"]');
    return tpl && tpl.content ? tpl.content.cloneNode(true) : null;
  }

  function linha(it, n) {
    var a = document.createElement("a");
    a.className = "o-cmd-item" + (it.tipo === "app" ? " o-cmd-app" : "");
    a.setAttribute("href", it.href);
    a.setAttribute("role", "option");
    a.id = "o-cmd-i-" + n;
    a.dataset.n = String(n);
    if (it.tipo === "app") { var ic = icone(it.key); if (ic) a.appendChild(ic); }
    var txt = document.createElement("span");
    txt.className = "o-cmd-txt";
    txt.textContent = it.rotulo;
    a.appendChild(txt);
    var dica = document.createElement("span");
    dica.className = "o-cmd-dica";
    dica.textContent = "Ctrl + Enter: nova aba";
    a.appendChild(dica);
    return a;
  }

  function grupo(titulo, lista_, base) {
    if (!lista_.length) return;
    var h = document.createElement("div");
    h.className = "o-cmd-grupo";
    h.setAttribute("role", "presentation");
    h.textContent = titulo;
    lista.appendChild(h);
    lista_.forEach(function (it, i) { lista.appendChild(linha(it, base + i)); });
  }

  function marcar(rolar) {
    Array.prototype.forEach.call(lista.querySelectorAll(".o-cmd-item"), function (el) {
      var sim = Number(el.dataset.n) === ativo;
      el.classList.toggle("is-active", sim);
      el.setAttribute("aria-selected", sim ? "true" : "false");
      if (sim && rolar && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
    });
    if (ativo >= 0) q.setAttribute("aria-activedescendant", "o-cmd-i-" + ativo);
    else q.removeAttribute("aria-activedescendant");
  }

  function desenhar() {
    var r = filtrar(q.value);
    vistos = r.apps.concat(r.menus);
    lista.textContent = "";
    if (!vistos.length) {
      var vazio = document.createElement("p");
      vazio.className = "o-cmd-vazio";
      vazio.textContent = "Nenhum app ou menu encontrado.";
      lista.appendChild(vazio);
    }
    grupo("Aplicativos", r.apps, 0);
    grupo("Menus", r.menus, r.apps.length);
    ativo = vistos.length ? 0 : -1;
    marcar(false);
    lista.scrollTop = 0;
  }

  function abrir(texto) {
    q.value = texto || "";
    desenhar();
    if (!dlg.open) dlg.showModal();
    q.focus();
    if (q.setSelectionRange) q.setSelectionRange(q.value.length, q.value.length);
  }

  function fechar() {
    if (dlg.open) dlg.close();
    q.value = "";
  }

  function ir(it, novaAba) {
    if (!it) return;
    if (novaAba) { window.open(it.href, "_blank", "noopener"); return; }
    fechar();
    (window.mooduoIr || function (u) { window.location.href = u; })(it.href);
  }

  function emCampo(el) {
    if (!el || el === document.body) return false;
    if (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName || "")) return true;
    return !!(el.closest && el.closest("details[open]"));     // menu da empresa ou do usuário aberto
  }

  q.addEventListener("input", desenhar);
  q.addEventListener("keydown", function (ev) {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      if (!vistos.length) return;
      ativo = (ativo + (ev.key === "ArrowDown" ? 1 : -1) + vistos.length) % vistos.length;
      marcar(true);
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      ir(vistos[ativo], ev.ctrlKey || ev.metaKey);
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      fechar();
    }
  });
  dlg.addEventListener("cancel", function (ev) { ev.preventDefault(); fechar(); });
  // fundo escuro: só fecha se o botão desceu e subiu nele (arrastar a seleção do campo para fora não fecha)
  var desceuNoFundo = false;
  dlg.addEventListener("mousedown", function (ev) { desceuNoFundo = ev.target === dlg; });
  dlg.addEventListener("click", function (ev) {
    if (ev.target === dlg) { if (desceuNoFundo) fechar(); return; }
    var a = ev.target.closest && ev.target.closest(".o-cmd-item");
    if (!a || ev.button !== 0 || ev.shiftKey || ev.altKey) return;
    ev.preventDefault();
    ir(vistos[Number(a.dataset.n)], ev.ctrlKey || ev.metaKey);
  });
  // o mouse só escolhe a linha quando se mexe de verdade (rolar com as setas gera mousemove sem sair do lugar)
  var ultimoXY = "";
  lista.addEventListener("mousemove", function (ev) {
    var xy = ev.clientX + "," + ev.clientY;
    if (xy === ultimoXY) return;
    ultimoXY = xy;
    var a = ev.target.closest && ev.target.closest(".o-cmd-item");
    if (a && Number(a.dataset.n) !== ativo) { ativo = Number(a.dataset.n); marcar(false); }
  });

  document.addEventListener("keydown", function (ev) {
    if (ev.defaultPrevented || ev.isComposing) return;
    var k = ev.key || "";
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey && k.toLowerCase() === "k") {
      if (dlg.open) { ev.preventDefault(); q.focus(); return; }      // de novo com a caixa aberta: fica nela
      if (document.querySelector("dialog[open]")) return;
      ev.preventDefault();
      abrir("");
      return;
    }
    if (dlg.open || ev.ctrlKey || ev.metaKey || ev.altKey || k.length !== 1 || !k.trim()) return;
    if (emCampo(document.activeElement) || document.querySelector("dialog[open]")) return;
    ev.preventDefault();
    abrir(k);
  });

  window.mooduoHomeBusca = { filtrar: filtrar, normalizar: normalizar, abrir: abrir, fechar: fechar };
})();
