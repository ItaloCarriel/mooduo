// Editor de código Python do modo desenvolvedor: cores, formatação e lista de campos ao digitar o ponto.
// Em todo <textarea data-py-editor data-py-model="modelo">. O botão [data-py-format] formata o código.
(function () {
  "use strict";

  var INDENT = "    ";
  var KEYS = { for: 1, in: 1, if: 1, else: 1, elif: 1, while: 1, and: 1, or: 1, not: 1,
    True: 1, False: 1, None: 1, break: 1, continue: 1, pass: 1 };

  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function highlight(src) {
    var out = "", i = 0;
    while (i < src.length) {
      var c = src[i];
      if (c === "#") {
        var nl = src.indexOf("\n", i);
        if (nl < 0) nl = src.length;
        out += '<span class="p-c">' + esc(src.slice(i, nl)) + "</span>";
        i = nl;
        continue;
      }
      if (c === '"' || c === "'") {
        var j = i + 1;
        while (j < src.length && src[j] !== c && src[j] !== "\n") {
          if (src[j] === "\\") j++;
          j++;
        }
        if (j < src.length && src[j] === c) j++;
        out += '<span class="p-s">' + esc(src.slice(i, j)) + "</span>";
        i = j;
        continue;
      }
      if (/[0-9]/.test(c) && (i === 0 || /[^A-Za-z0-9_]/.test(src[i - 1]))) {
        var k = i;
        while (k < src.length && /[0-9.]/.test(src[k])) k++;
        out += '<span class="p-n">' + esc(src.slice(i, k)) + "</span>";
        i = k;
        continue;
      }
      if (/[A-Za-z_]/.test(c)) {
        var w = i;
        while (w < src.length && /[A-Za-z0-9_]/.test(src[w])) w++;
        var word = src.slice(i, w);
        out += KEYS[word] ? '<span class="p-k">' + esc(word) + "</span>" : esc(word);
        i = w;
        continue;
      }
      out += esc(c);
      i++;
    }
    return out + "\n";
  }

  function formatPy(src) {
    var lines = src.replace(/\t/g, INDENT).split("\n"), out = [], depth = 0, pad = function (n) {
      return new Array(Math.max(n, 0) + 1).join(INDENT);
    };
    for (var i = 0; i < lines.length; i++) {
      var t = lines[i].trim();
      if (!t) { out.push(""); continue; }
      if (/^(elif\b|else\b|except\b|finally\b)/.test(t)) depth = Math.max(0, depth - 1);
      out.push(pad(depth) + t);
      if (/:\s*(#.*)?$/.test(t) && t.charAt(0) !== "#") depth++;
    }
    return out.join("\n").replace(/\s+$/, "");
  }

  var cache = {};
  function campos(model, cb) {
    if (!model) { cb([]); return; }
    if (cache[model]) { cb(cache[model]); return; }
    fetch("/api/dev/campos?model=" + encodeURIComponent(model), { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : { fields: [] }; })
      .then(function (d) {
        var items = (d.fields || []).map(function (f) {
          return { name: f.name, label: f.label || "", kind: f.type || "" };
        });
        (d.methods || []).forEach(function (m) { items.push({ name: m, label: "método", kind: "método" }); });
        cache[model] = items;
        cb(items);
      })
      .catch(function () { cb([]); });
  }

  function mount(ta) {
    if (ta.dataset.pyReady) return;
    ta.dataset.pyReady = "1";
    var wrap = document.createElement("div");
    wrap.className = "o-xml-editor o-py-editor";
    var gutter = document.createElement("div");
    gutter.className = "o-xml-gutter";
    gutter.setAttribute("aria-hidden", "true");
    var gnum = document.createElement("div");
    gutter.appendChild(gnum);
    var body = document.createElement("div");
    body.className = "o-xml-body";
    var hl = document.createElement("pre");
    hl.className = "o-xml-hl";
    hl.setAttribute("aria-hidden", "true");
    var ac = document.createElement("div");
    ac.className = "o-py-ac";
    ac.hidden = true;
    ac.setAttribute("role", "listbox");
    ta.parentNode.insertBefore(wrap, ta);
    body.appendChild(hl);
    body.appendChild(ta);
    wrap.appendChild(gutter);
    wrap.appendChild(body);
    wrap.appendChild(ac);
    ta.classList.add("o-xml-input");
    ta.spellcheck = false;
    ta.setAttribute("wrap", "off");

    var items = [], shown = [], sel = 0, token = null;

    function lines() { return ta.value.split("\n").length; }
    function paint() {
      hl.innerHTML = highlight(ta.value);
      var n = lines(), html = "";
      for (var i = 1; i <= n; i++) html += "<span>" + i + "</span>\n";
      gnum.innerHTML = html;
      hl.style.transform = "translate(" + (-ta.scrollLeft) + "px," + (-ta.scrollTop) + "px)";
      gnum.style.transform = "translateY(" + (-ta.scrollTop) + "px)";
    }
    function close() { ac.hidden = true; shown = []; token = null; }
    function draw() {
      ac.innerHTML = "";
      if (!shown.length) { close(); return; }
      shown.slice(0, 40).forEach(function (it, i) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = i === sel ? "on" : "";
        b.setAttribute("role", "option");
        b.innerHTML = "<b>" + esc(it.name) + "</b><small>" + esc(it.label) + (it.kind && it.kind !== "método" ? " · " + esc(it.kind) : "") + "</small>";
        b.addEventListener("mousedown", function (e) {
          e.preventDefault();
          sel = i;
          escolher();
        });
        ac.appendChild(b);
      });
      ac.hidden = false;
      var cur = ac.querySelector(".on");
      if (cur) cur.scrollIntoView({ block: "nearest" });
    }
    function filtrar(prefix) {
      var p = prefix.toLowerCase();
      shown = items.filter(function (it) { return !p || it.name.toLowerCase().indexOf(p) === 0; });
      sel = 0;
      draw();
    }
    function escolher() {
      if (!token || !shown[sel]) return;
      var nome = shown[sel].name;
      ta.focus();
      ta.setSelectionRange(token.from, token.to);
      if (!document.execCommand("insertText", false, nome)) ta.setRangeText(nome, token.from, token.to, "end");
      close();
      paint();
    }
    function olhar() {
      var pos = ta.selectionStart, ate = ta.value.slice(0, pos);
      var m = /([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z0-9_]*)$/.exec(ate);
      if (!m) { close(); return; }
      token = { from: pos - m[2].length, to: pos, ident: m[1] };
      var prefix = m[2];
      if (m[1] === "env") {
        items = [{ name: "company", label: "Empresa ativa", kind: "" }, { name: "company_id", label: "Id da empresa", kind: "" }];
        filtrar(prefix);
        return;
      }
      campos(ta.dataset.pyModel || "", function (lista) {
        if (!token || token.ident !== m[1]) return;
        items = lista;
        filtrar(prefix);
      });
    }

    ta.addEventListener("input", function () { paint(); olhar(); });
    ta.addEventListener("scroll", paint);
    ta.addEventListener("click", olhar);
    ta.addEventListener("keyup", function (e) {
      if (e.key === "Backspace" || e.key === "Delete") olhar();
    });
    ta.addEventListener("keydown", function (e) {
      if (!ac.hidden && shown.length) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          sel = (sel + (e.key === "ArrowDown" ? 1 : shown.length - 1)) % Math.min(shown.length, 40);
          draw();
          return;
        }
        if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); escolher(); return; }
        if (e.key === "Escape") { e.preventDefault(); close(); return; }
      }
      if (e.key === "Tab" && !e.ctrlKey && !e.altKey && !e.metaKey) {
        e.preventDefault();
        var a = ta.selectionStart, b = ta.selectionEnd, v = ta.value;
        if (a === b && !e.shiftKey) {
          if (!document.execCommand("insertText", false, INDENT)) ta.setRangeText(INDENT, a, a, "end");
          paint();
          return;
        }
        var s = v.lastIndexOf("\n", a - 1) + 1, block = v.slice(s, b);
        var changed = e.shiftKey ? block.replace(new RegExp("^ {1," + INDENT.length + "}", "gm"), "") : block.replace(/^/gm, INDENT);
        ta.setSelectionRange(s, b);
        if (!document.execCommand("insertText", false, changed)) ta.setRangeText(changed, s, b, "end");
        ta.setSelectionRange(s, s + changed.length);
        paint();
      } else if (e.key === "Enter" && !e.ctrlKey && !e.altKey && !e.metaKey) {
        var v2 = ta.value, p = ta.selectionStart;
        var ls = v2.lastIndexOf("\n", p - 1) + 1, le = v2.indexOf("\n", p);
        if (le < 0) le = v2.length;
        var linha = v2.slice(ls, le), indent = (/^\s*/.exec(linha) || [""])[0];
        if (/:\s*(#.*)?$/.test(linha.trim())) indent += INDENT;
        e.preventDefault();
        var add = "\n" + indent;
        if (!document.execCommand("insertText", false, add)) ta.setRangeText(add, p, ta.selectionEnd, "end");
        paint();
      }
    });
    ta.addEventListener("blur", function () { setTimeout(close, 150); });

    var dono = wrap.parentElement;
    if (dono) dono.querySelectorAll("[data-py-format]").forEach(function (btn) {
      if (btn.dataset.pyBound) return;
      btn.dataset.pyBound = "1";
      btn.addEventListener("click", function () {
        var alvo = dono.querySelector("textarea[data-py-editor]") || ta;
        alvo.focus();
        alvo.select();
        var fmt = formatPy(alvo.value);
        if (!document.execCommand("insertText", false, fmt)) alvo.setRangeText(fmt, 0, alvo.value.length, "end");
        paint();
      });
    });
    paint();
  }

  function mountAll() {
    Array.prototype.forEach.call(document.querySelectorAll("textarea[data-py-editor]"), mount);
  }
  window.MooduoPy = { highlight: highlight, formatPy: formatPy, mountAll: mountAll };
})();
