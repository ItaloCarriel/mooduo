// Harness do teste tests/test_home_busca.py: roda o home_busca.js num DOM mínimo (sem navegador).
// Uso: node home_busca_harness.js <home_busca.js> <cenario.json>
// cenario.json = {"itens": [...], "passos": [...], "tela": "home"|"interna"|"pdv"|"publica", "falha": false}
//   falha: /busca/menus responde com o redirecionamento para o login (sessão expirada)
//   home: a caixa vem embutida; interna: a caixa vem de /busca/menus (fetch); pdv: tela com teclado próprio;
//   publica: sem a barra do topo (login). Cada passo:
//   {"tecla": "f", "ctrl": false, "meta": false, "alt": false, "alvo": "body"|"q"|"campo"}  (keydown)
//   {"digitar": "texto"}  (troca o valor do campo e dispara "input")
//   {"estado": true}      (anota o estado atual na saída)
//   {"esperar": true}     (deixa a resposta de /busca/menus chegar)
//   {"modal": true|false} (abre/fecha outro modal da tela)
// Saída (JSON): {"estados": [...], "navegou": [...], "novaAba": [...], "pedidos": [...]}
const fs = require('fs');
const vm = require('vm');
const [SRC, CEN] = process.argv.slice(2);
const cen = JSON.parse(fs.readFileSync(CEN, 'utf8'));

class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null; this.attrs = {}; this._text = '';
    this.ouv = {}; this.dataset = {}; this.value = ''; this.open = false; this.scrollTop = 0; this.id = '';
    const cls = new Set(); this._cls = cls;
    this.classList = {
      add: c => cls.add(c), remove: c => cls.delete(c), contains: c => cls.has(c),
      toggle: (c, f) => { const on = f === undefined ? !cls.has(c) : !!f; if (on) cls.add(c); else cls.delete(c); return on; },
    };
  }
  set className(v) { this._cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach(c => this._cls.add(c)); }
  get className() { return [...this._cls].join(' '); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  set textContent(v) { this.children = []; this._text = String(v); }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  addEventListener(t, fn) { (this.ouv[t] = this.ouv[t] || []).push(fn); }
  disparar(t, ev) { (this.ouv[t] || []).forEach(fn => fn(ev)); }
  descendentes() { return this.children.flatMap(c => [c, ...c.descendentes()]); }
  querySelectorAll(sel) {
    const m = sel.match(/^\.([\w-]+)$/);
    return m ? this.descendentes().filter(e => e.classList.contains(m[1])) : [];
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) {
    const m = sel.match(/^\.([\w-]+)$/);
    for (let e = this; e; e = e.parentNode) if (m && e.classList && e.classList.contains(m[1])) return e;
    return null;
  }
  scrollIntoView() {}
  focus() { doc.activeElement = this; }
}

const body = new El('body');
const dlg = new El('dialog'); dlg.id = 'o-home-busca';
const q = new El('input'); q.setSelectionRange = () => {};
const lista = new El('div');
const campo = new El('input');
dlg.appendChild(q); dlg.appendChild(lista); body.appendChild(dlg); body.appendChild(campo);
dlg.showModal = () => { dlg.open = true; };
dlg.close = () => { dlg.open = false; doc.activeElement = body; };
dlg.querySelector = sel => sel === '[data-cmd-q]' ? q : sel === '[data-cmd-lista]' ? lista : null;
const dados = new El('script'); dados.textContent = JSON.stringify(cen.itens);

const tela = cen.tela || 'home';
let naTela = tela === 'home';          // a caixa (e a lista) já está no documento?
let outroModal = false;
const docOuv = {};
const doc = {
  body, activeElement: body,
  getElementById: id => (naTela ? { 'o-home-busca': dlg, 'o-home-busca-dados': dados }[id] || null : null),
  createElement: t => new El(t),
  querySelector: sel => {
    if (sel === 'dialog[open]') return (naTela && dlg.open) || outroModal ? {} : null;
    if (sel === '.o-navbar') return tela === 'publica' ? null : {};
    if (sel.indexOf('/static/pdv_') >= 0) return tela === 'pdv' ? {} : null;
    return null;
  },
  importNode: n => n,
  addEventListener: (t, fn) => { (docOuv[t] = docOuv[t] || []).push(fn); },
};
body.appendChild = c => { if (c && c.bloco) naTela = true; return c; };   // o trecho de /busca/menus entra no <body>
const navegou = [], novaAba = [], pedidos = [], engolidas = [];
const location = { href: 'http://x/produtos' };
const fetch = (url, init) => {
  pedidos.push(url);
  if (cen.falha) return Promise.resolve({ ok: true, redirected: true, text: () => Promise.resolve('<html>login</html>') });
  return Promise.resolve({ ok: true, redirected: false, text: () => Promise.resolve('<div id="o-busca-menus">…</div>') });
};
class DOMParser { parseFromString() { return { getElementById: id => (id === 'o-busca-menus' ? { bloco: true } : id === 'o-home-busca' ? dlg : null) }; } }
const win = { mooduoIr: u => navegou.push(u), open: (u, alvo) => novaAba.push([u, alvo]), location, fetch, DOMParser };
win.window = win; win.document = doc;
win.addEventListener = doc.addEventListener;            // o ouvinte de teclas fica na window
vm.runInNewContext(fs.readFileSync(SRC, 'utf8'), { window: win, document: doc, console, location, fetch, DOMParser, setTimeout, clearTimeout });

function evento(p) {
  return {
    type: 'keydown', key: p.tecla, ctrlKey: !!p.ctrl, metaKey: !!p.meta, altKey: !!p.alt, shiftKey: !!p.shift, isComposing: false,
    defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
  };
}

(async () => {
const estados = [];
for (const p of cen.passos) {
  if (p.esperar) {
    for (let i = 0; i < 10; i++) await new Promise(r => setImmediate(r));
  } else if (p.modal !== undefined) {
    outroModal = !!p.modal;
  } else if (p.tecla !== undefined) {
    if (p.alvo === 'campo') campo.focus();
    else if (p.alvo === 'body') doc.activeElement = body;
    const ev = evento(p);
    if (doc.activeElement === q) q.disparar('keydown', ev);
    (docOuv.keydown || []).forEach(fn => fn(ev));
    if (ev.defaultPrevented && doc.activeElement === campo) engolidas.push(p.tecla);   // letra que não chegou ao campo
  } else if (p.digitar !== undefined) {
    q.value = p.digitar; q.disparar('input', {});
  } else if (p.estado) {
    let grupo = null; const linhas = [];
    lista.children.forEach(c => {
      if (c.classList.contains('o-cmd-grupo')) grupo = c.textContent;
      else if (c.classList.contains('o-cmd-item')) linhas.push({ grupo, texto: c.children.find(x => x.classList.contains('o-cmd-txt')).textContent,
        href: c.getAttribute('href'), ativo: c.classList.contains('is-active') });
    });
    estados.push({ aberto: naTela && dlg.open, valor: q.value, foco: doc.activeElement === q ? 'q' : doc.activeElement === campo ? 'campo' : 'body',
      vazio: !!lista.querySelector('.o-cmd-vazio'), linhas });
  }
}
process.stdout.write(JSON.stringify({ estados, navegou, novaAba, pedidos, engolidas }));
})();
