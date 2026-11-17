// Mooduo — editor de XML das visões (sem biblioteca externa, funciona sem internet).
// Em todo <textarea data-xml-editor>: numeração de linhas, cores, indentação automática, fechamento de tags,
// Tab/Shift+Tab, botão "Formatar" ([data-xml-format]) e validação de sintaxe ao vivo, com a linha do erro marcada.
(function () {
  "use strict";

  function esc(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }

  // ---- cores -------------------------------------------------------------------------------
  function hlTag(t) {
    var m = /^(<\/?)([\w:.-]*)([\s\S]*?)(\/?>?)$/.exec(t);
    if (!m) return esc(t);
    var attrs = esc(m[3]).replace(/([\w:.-]+)(\s*=\s*)("[^"]*"|'[^']*')/g,
      '<span class="x-a">$1</span>$2<span class="x-v">$3</span>');
    return '<span class="x-p">' + esc(m[1]) + '</span><span class="x-t">' + esc(m[2]) + "</span>" + attrs +
      '<span class="x-p">' + esc(m[4]) + "</span>";
  }

  function highlight(src) {
    var out = "", last = 0, re = /<!--[\s\S]*?(?:-->|$)|<[^>]*>?/g, m;
    while ((m = re.exec(src))) {
      out += esc(src.slice(last, m.index));
      out += m[0].lastIndexOf("<!--", 0) === 0 ? '<span class="x-c">' + esc(m[0]) + "</span>" : hlTag(m[0]);
      last = m.index + m[0].length;
    }
    return out + esc(src.slice(last)) + "\n";
  }

  // ---- formatação ----------------------------------------------------------------------------
  function formatXml(src) {
    var tokens = src.replace(/>\s+</g, "><").split(/(<!--[\s\S]*?-->|<[^>]+>)/).filter(function (t) { return t.trim() !== ""; });
    var out = [], depth = 0, pad = function (n) { return new Array(Math.max(n, 0) + 1).join("  "); };
    for (var i = 0; i < tokens.length; i++) {
      var t = tokens[i].trim();
      if (/^<\//.test(t)) {
        depth--;
        out.push(pad(depth) + t);
      } else if (/^<[^!?\/][^>]*[^\/]>$|^<[^!?\/>]>$/.test(t)) {
        var next = tokens[i + 1], close = tokens[i + 2];
        if (next !== undefined && !/^</.test(next.trim()) && close !== undefined && /^<\//.test(close.trim())) {
          out.push(pad(depth) + t + next.trim() + close.trim());  // <a>texto</a> numa linha só
          i += 2;
          continue;
        }
        out.push(pad(depth) + t);
        depth++;
      } else {
        out.push(pad(depth) + t);
      }
    }
    return out.join("\n");
  }

  // ---- sintaxe -------------------------------------------------------------------------------
  // Devolve null se o XML está certo, ou {line, message}.
  function checkXml(src, parser) {
    if (!src.trim()) return null;
    var doc = (parser || new DOMParser()).parseFromString(src, "application/xml");
    var err = doc.getElementsByTagName("parsererror")[0];
    if (!err) return null;
    var text = err.textContent || "";
    var line = 0, msg = text.split("\n")[0];
    var c = /error on line (\d+) at column (\d+):\s*([^\n]*)/i.exec(text);      // Chrome
    if (c) { line = +c[1]; msg = c[3]; }
    else {
      var f = /Line Number (\d+)/i.exec(text);                                   // Firefox
      if (f) line = +f[1];
      msg = (text.split("\n")[0] || "").replace(/^XML Parsing Error:\s*/i, "");
    }
    return { line: line, message: translate(msg) };
  }

  function translate(msg) {
    msg = msg.replace(/\s*Below is a rendering of the page up to the first error\.?/i, "").trim();
    var rules = [
      [/Unexpected closing tag: (\S+) != (\S+)/i, "a tag <$2> está aberta e foi fechada como </$1>"],
      [/Opening and ending tag mismatch: (\S+) line \d+ and (\S+)/i, "tag aberta <$1> e fechada como </$2>"],
      [/mismatched tag/i, "tag fechada que não corresponde à aberta"],
      [/Extra content at the end of the document|junk after document element/i, "só pode haver um elemento na raiz (use <data> para vários)"],
      [/Premature end of data|unclosed token|no element found/i, "o XML terminou antes de fechar todas as tags"],
      [/AttValue: ["'] expected|attribute value|Specification mandates value for attribute (\S+)/i, "valor do atributo precisa estar entre aspas"],
      [/Attribute (\S+) redefined|duplicate attribute/i, "atributo repetido"],
      [/StartTag: invalid element name|not well-formed/i, "tag ou caractere inválido (use &amp; no lugar de &)"],
      [/Opening tag expected|Start tag expected/i, "esperava uma tag de abertura"],
    ];
    for (var i = 0; i < rules.length; i++) if (rules[i][0].test(msg)) return msg.replace(rules[i][0], rules[i][1]);
    return msg;
  }

  window.MooduoXml = { highlight: highlight, formatXml: formatXml, checkXml: checkXml };

  // ---- editor --------------------------------------------------------------------------------
  function mount(ta) {
    var wrap = document.createElement("div"); wrap.className = "o-xml-editor";
    var gutter = document.createElement("div"); gutter.className = "o-xml-gutter"; gutter.setAttribute("aria-hidden", "true");
    var gnum = document.createElement("div"); gutter.appendChild(gnum);
    var body = document.createElement("div"); body.className = "o-xml-body";
    var hl = document.createElement("pre"); hl.className = "o-xml-hl"; hl.setAttribute("aria-hidden", "true");
    var status = document.createElement("div"); status.className = "o-xml-status"; status.setAttribute("role", "status");
    ta.parentNode.insertBefore(wrap, ta);
    body.appendChild(hl); body.appendChild(ta);
    wrap.appendChild(gutter); wrap.appendChild(body); wrap.appendChild(status);
    ta.classList.add("o-xml-input"); ta.spellcheck = false; ta.setAttribute("wrap", "off");

    var errLine = 0, timer = null;

    function lines() { return ta.value.split("\n").length; }
    function paint() {
      hl.innerHTML = highlight(ta.value);
      var n = lines(), html = "";
      for (var i = 1; i <= n; i++) html += '<span class="' + (i === errLine ? "err" : "") + '">' + i + "</span>\n";
      gnum.innerHTML = html;
      sync();
    }
    function sync() {
      hl.style.transform = "translate(" + (-ta.scrollLeft) + "px," + (-ta.scrollTop) + "px)";
      gnum.style.transform = "translateY(" + (-ta.scrollTop) + "px)";
    }
    function check() {
      var r = checkXml(ta.value);
      errLine = r ? r.line : 0;
      if (r) {
        status.className = "o-xml-status err";
        status.textContent = "XML inválido" + (r.line ? " — linha " + r.line : "") + ": " + r.message;
        ta.setCustomValidity("XML inválido" + (r.line ? " na linha " + r.line : "") + ": " + r.message);
      } else {
        status.className = "o-xml-status ok";
        status.textContent = ta.value.trim() ? "Sintaxe XML válida" : "";
        ta.setCustomValidity("");
      }
      paint();
    }
    function later() { clearTimeout(timer); timer = setTimeout(check, 250); }

    function insert(text) { if (!document.execCommand("insertText", false, text)) ta.setRangeText(text, ta.selectionStart, ta.selectionEnd, "end"); }
    function lineInfo() {
      var v = ta.value, pos = ta.selectionStart;
      var s = v.lastIndexOf("\n", pos - 1) + 1, e = v.indexOf("\n", pos); if (e < 0) e = v.length;
      return { start: s, end: e, before: v.slice(s, pos), after: v.slice(pos, e), text: v.slice(s, e) };
    }

    ta.addEventListener("keydown", function (e) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "Tab") {
        e.preventDefault();
        var a = ta.selectionStart, b = ta.selectionEnd, v = ta.value;
        if (a === b && !e.shiftKey) { insert("  "); return; }
        var s = v.lastIndexOf("\n", a - 1) + 1, block = v.slice(s, b);
        var changed = e.shiftKey ? block.replace(/^( {1,2}|\t)/gm, "") : block.replace(/^/gm, "  ");
        ta.setSelectionRange(s, b);
        insert(changed);
        ta.setSelectionRange(s, s + changed.length);
      } else if (e.key === "Enter") {
        var li = lineInfo(), indent = /^\s*/.exec(li.text)[0], extra = "";
        if (/^\s*<[\w:.-]+(\s[^<>]*)?[^\/<>]?>$/.test(li.before) && !/\/>$/.test(li.before)) extra = "  ";
        if (extra && /^\s*<\//.test(li.after)) {       // <tag>|</tag>  →  linha do meio indentada
          e.preventDefault();
          var mid = "\n" + indent + extra;
          insert(mid + "\n" + indent);
          ta.setSelectionRange(ta.selectionStart - indent.length - 1, ta.selectionStart - indent.length - 1);
          return;
        }
        e.preventDefault();
        insert("\n" + indent + extra);
      } else if (e.key === ">" && ta.selectionStart === ta.selectionEnd) {
        var before = ta.value.slice(0, ta.selectionStart);
        var m = /<([\w:.-]+)(?:\s[^<>]*)?$/.exec(before);
        if (m && !/\/$/.test(before) && !/^(br|hr|img|input)$/i.test(m[1])) {
          e.preventDefault();
          var pos = ta.selectionStart;
          insert("></" + m[1] + ">");
          ta.setSelectionRange(pos + 1, pos + 1);
        }
      }
    });
    ta.addEventListener("input", function () { paint(); later(); });
    ta.addEventListener("scroll", sync);

    var form = ta.closest("form");
    if (form) {
      var fmt = form.querySelector("[data-xml-format]");
      if (fmt) fmt.addEventListener("click", function () {
        var r = checkXml(ta.value);
        if (r) { check(); ta.focus(); return; }                  // não formata XML quebrado
        ta.focus(); ta.select();
        insert(formatXml(ta.value));
        check();
      });
    }
    check();
  }

  function init() { Array.prototype.slice.call(document.querySelectorAll("textarea[data-xml-editor]")).forEach(mount); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
