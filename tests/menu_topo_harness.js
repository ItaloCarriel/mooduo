// Harness do teste tests/test_menu_topo.py.
// Harness do menu_topo.js: DOM mínimo com uma barra de largura simulada (sem navegador).
const fs = require('fs');
const SRC = process.argv[2];
let W = 1440;                                   // largura da janela
const rafs = [], ros = [], mos = [];
let desligados = 0;

function parseSel(sel) {
  return sel.trim().split(/\s+/).map(part => {
    const c = { tag: null, cls: [], attrs: [] };
    const m = part.match(/^[a-zA-Z]+/); if (m) c.tag = m[0].toUpperCase();
    (part.match(/\.[\w-]+/g) || []).forEach(x => c.cls.push(x.slice(1)));
    (part.match(/\[[^\]]+\]/g) || []).forEach(x => {
      const mm = x.slice(1, -1).match(/^([\w-]+)(?:=["']?([^"']*)["']?)?$/); c.attrs.push([mm[1], mm[2]]);
    });
    (part.match(/#[\w-]+/g) || []).forEach(x => c.attrs.push(['id', x.slice(1)]));
    return c;
  });
}
function casa(el, c) {
  if (!(el instanceof El)) return false;
  if (c.tag && el.tagName !== c.tag) return false;
  if (c.cls.some(k => !el.classList.contains(k))) return false;
  return c.attrs.every(([a, v]) => a === 'open' ? el.open : (el.hasAttribute(a) && (v === undefined || el.getAttribute(a) === v)));
}
function matches(el, sel) {
  return sel.split(',').some(s => {
    const cs = parseSel(s); let i = cs.length - 1;
    if (!casa(el, cs[i])) return false;
    let p = el.parentNode; i--;
    while (i >= 0 && p) { if (casa(p, cs[i])) i--; p = p.parentNode; }
    return i < 0;
  });
}

class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null; this.attrs = {}; this._text = ''; this._open = false; this.ouv = []; this.style = {};
    const self = this;
    this.classList = {
      contains: k => (self.attrs['class'] || '').split(/\s+/).includes(k),
      add: k => { if (!self.classList.contains(k)) self.className = (self.className + ' ' + k).trim(); },
      remove: k => { self.className = (self.attrs['class'] || '').split(/\s+/).filter(x => x && x !== k).join(' '); },
      toggle: (k, on) => { if (on === undefined) on = !self.classList.contains(k); on ? self.classList.add(k) : self.classList.remove(k); },
    };
  }
  get className() { return this.attrs['class'] || ''; } set className(v) { this.attrs['class'] = v; }
  get id() { return this.attrs.id || ''; }
  get title() { return this.attrs.title || ''; } set title(v) { this.attrs.title = v; }
  get href() { return this.attrs.href || ''; } set href(v) { this.attrs.href = v; }
  get hidden() { return 'hidden' in this.attrs; } set hidden(v) { if (v) this.attrs.hidden = ''; else delete this.attrs.hidden; }
  get open() { return this._open; }
  set open(v) { v = !!v; if (v === this._open) return; this._open = v; disparar(this, 'toggle', {}); }
  setAttribute(a, v) { this.attrs[a] = String(v); } getAttribute(a) { return a in this.attrs ? this.attrs[a] : null; }
  hasAttribute(a) { return a in this.attrs; } removeAttribute(a) { delete this.attrs[a]; }
  get firstElementChild() { return this.children[0] || null; } get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get firstChild() { return this.children[0] || null; }
  appendChild(c) { if (c.parentNode) c.parentNode.children.splice(c.parentNode.children.indexOf(c), 1); c.parentNode = this; this.children.push(c); return c; }
  insertBefore(c, ref) { if (!ref) return this.appendChild(c); c.parentNode = this; this.children.splice(this.children.indexOf(ref), 0, c); return c; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  set textContent(v) { this.children.forEach(c => c.parentNode = null); this.children = []; this._text = String(v); }
  set innerHTML(html) { this.textContent = ''; parseHTML(html, this); }
  cloneNode() { const n = new El(this.tagName); n.attrs = { ...this.attrs }; n._text = this._text; this.children.forEach(c => n.appendChild(c.cloneNode(true))); return n; }
  contains(x) { while (x) { if (x === this) return true; x = x.parentNode; } return false; }
  closest(sel) { let x = this; while (x instanceof El) { if (matches(x, sel)) return x; x = x.parentNode; } return null; }
  matches(sel) { return matches(this, sel); }
  todos() { return this.children.flatMap(c => [c, ...c.todos()]); }
  querySelectorAll(sel) { return this.todos().filter(e => matches(e, sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  addEventListener(t, f) { this.ouv.push([t, f]); } removeEventListener() {}
  focus() { document.activeElement = this; }
  get isConnected() { let x = this; while (x.parentNode) x = x.parentNode; return x === document.documentElement; }
  getClientRects() { return visivel(this) ? [1] : []; }
  getBoundingClientRect() { return caixa(this); }
  get clientWidth() { if (this === navbar) return W; return this === nav ? Math.min(navScroll(), Math.max(0, trayLeft() - caixa(nav).left)) : caixa(this).width; }
  get scrollWidth() { return this === nav ? navScroll() : caixa(this).width; }
}
function parseHTML(html, raiz) {
  const pilha = [raiz]; const re = /<(\/?)([a-zA-Z]+)([^>]*)>|([^<]+)/g; let m;
  while ((m = re.exec(html))) {
    const topo = pilha[pilha.length - 1];
    if (m[4]) { topo._text += m[4]; continue; }
    if (m[1]) { pilha.pop(); continue; }
    const e = new El(m[2]); (m[3].match(/[\w-]+(="[^"]*")?/g) || []).forEach(a => { const [k, v] = a.split('='); e.attrs[k] = v ? v.slice(1, -1) : ''; });
    topo.appendChild(e); if (!/\/$/.test(m[3])) pilha.push(e);
  }
}
function disparar(alvo, tipo, ev) {
  ev.type = tipo; ev.target = alvo; ev.preventDefault = () => { ev.padrao = true; };
  const cadeia = []; let x = alvo; while (x) { cadeia.push(x); x = x.parentNode; }
  if (!cadeia.includes(document.documentElement) || alvo === window) cadeia.length = cadeia.length;
  cadeia.push(document); if (alvo === window) cadeia.splice(0, cadeia.length, window);
  cadeia.forEach(n => (n.ouv || []).filter(o => o[0] === tipo).forEach(o => o[1](ev)));
}

// ---- layout simulado ----
function largNatural(e) {
  if (e === toggle) return 48;
  if (e === brand) return brand.textContent.length * 8 + 16;
  if (e === burger) return 80;
  if (e === tray) return 220 + pill.textContent.length * 7;
  if (e.parentNode === nav) { const s = e.querySelector('summary'); return (s ? s.textContent.trim().length * 7 + 40 : e.textContent.trim().length * 7 + 24); }
  return 0;
}
function visivel(e) {
  if (e.hidden) return false;
  if (e === burger) return W <= 900 && W > 700;
  if (e === nav) return W > 700;
  if (e.classList.contains('o-sync-ponto')) return W <= 700;
  if (e.parentNode === nav) { if (e.classList.contains('o-menu-mais') && W <= 900) return false; if (W > 900 && e.hasAttribute('data-no-mais')) return false; }
  return true;
}
function trayLeft() { return W - largNatural(tray); }
function navScroll() { return nav.children.filter(visivel).reduce((s, c) => s + largNatural(c), 0); }
function caixa(e) {
  if (e === tray) return { left: trayLeft(), right: W, width: largNatural(tray) };
  if (e.parentNode === navbar) {
    let x = 0; for (const c of navbar.children) { if (c === e) break; if (c !== tray && visivel(c)) x += c === nav ? nav.clientWidth : largNatural(c); }
    const w = e === nav ? Math.min(navScroll(), Math.max(0, trayLeft() - x)) : largNatural(e);
    return { left: x, right: x + w, width: w };
  }
  if (e.parentNode === nav) {
    if (!visivel(e)) return { left: 0, right: 0, width: 0 };
    let x = caixa(nav).left; for (const c of nav.children) { if (c === e) break; if (visivel(c)) x += largNatural(c); }
    return { left: x, right: x + largNatural(e), width: largNatural(e) };
  }
  if (e.id === 'o-menu-mais-lista') { const l = caixa(e.parentNode).left + (parseFloat(e.style.left) || 0); return { left: l, right: l + 260, width: 260 }; }
  return { left: 0, right: 0, width: 0 };
}

// ---- documento ----
const document = { ouv: [], addEventListener(t, f) { this.ouv.push([t, f]); }, removeEventListener() {}, activeElement: null };
document.documentElement = new El('html');
Object.defineProperty(document.documentElement, 'clientWidth', { get: () => W });
const body = document.documentElement.appendChild(new El('body'));
document.body = body;
document.querySelector = s => document.documentElement.querySelector(s);
document.querySelectorAll = s => document.documentElement.querySelectorAll(s);
document.getElementById = id => document.documentElement.querySelector('#' + id);
document.createElement = t => new El(t);
const window = { ouv: [], addEventListener(t, f) { this.ouv.push([t, f]); }, removeEventListener() {} };
window.matchMedia = q => ({ get matches() { return W <= parseInt(q.match(/\d+/)[0]); }, addEventListener() {} });
window.ResizeObserver = class { constructor(f) { this.f = f; ros.push(this); } observe() {} disconnect() { desligados++; this.off = true; } };
window.MutationObserver = class { constructor(f) { this.f = f; mos.push(this); } observe() {} disconnect() { desligados++; this.off = true; } };
Object.assign(globalThis, { window, document, ResizeObserver: window.ResizeObserver, MutationObserver: window.MutationObserver, getComputedStyle: () => ({ columnGap: '0px', paddingLeft: '0px', paddingRight: '0px' }),
  requestAnimationFrame: f => { rafs.push(f); return rafs.length; } });
function rodarRafs() { while (rafs.length) rafs.shift()(); }

let navbar, toggle, brand, burger, nav, tray, pill;
function montar(ativo) {
  body.textContent = '';
  navbar = body.appendChild(new El('header')); navbar.className = 'o-navbar';
  toggle = navbar.appendChild(new El('a')); toggle.className = 'o-menu-toggle';
  brand = navbar.appendChild(new El('a')); brand.className = 'o-menu-brand'; brand.textContent = 'Configurações';
  burger = navbar.appendChild(new El('button')); burger.className = 'o-menu-burger';
  nav = navbar.appendChild(new El('nav')); nav.className = 'o-menu-sections'; nav.setAttribute('id', 'o-menu-sections');
  const MENU = [['Configurações Gerais', ['Empresa', 'Moeda']], ['Minha segurança', null], ['Usuários e Empresas', ['Usuários', 'Empresas']],
    ['Pagamentos', ['Formas', 'Maquininhas']], ['E-mail', null], ['Balanças', ['Cadastro', 'Etiquetas']], ['Sincronização', null], ['Técnico', ['Parâmetros', 'Logs']]];
  MENU.forEach(([rot, sub]) => {
    if (!sub) { const a = nav.appendChild(new El('a')); a.href = '/' + rot; a.textContent = rot; if (rot === ativo) a.className = 'active'; return; }
    const d = nav.appendChild(new El('details')); d.className = 'o-dropdown o-menu-drop' + (sub.includes(ativo) ? ' active' : ''); d.setAttribute('data-dropdown', '');
    const s = d.appendChild(new El('summary')); s.textContent = rot + ' ';
    const m = d.appendChild(new El('div')); m.className = 'o-dropdown-menu';
    sub.forEach(x => { const a = m.appendChild(new El('a')); a.className = 'o-dropdown-item' + (x === ativo ? ' active' : ''); a.setAttribute('role', 'menuitem'); a.href = '/' + x; a.textContent = x; });
  });
  tray = navbar.appendChild(new El('div')); tray.className = 'o-systray';
  pill = tray.appendChild(new El('a')); pill.className = 'o-sync o-sync-ok'; pill.setAttribute('id', 'sync-pill'); pill.href = '/sincronizacao'; pill.title = 'ok';
  const t = pill.appendChild(new El('span')); t.className = 'sync-text'; t.textContent = 'Tudo sincronizado';
}
function rodar() { new Function(fs.readFileSync(SRC, 'utf8'))(); }
function rotulo(c) { const s = c.querySelector('summary'); return (s || c).textContent.trim(); }
function estado() {
  const mais = nav.querySelector('.o-menu-mais'), lista = mais.querySelector('#o-menu-mais-lista');
  const itens = nav.children.filter(c => c !== mais);
  const vis = itens.filter(visivel), fora = itens.filter(c => c.hasAttribute('data-no-mais'));
  const ultimo = visivel(mais) ? mais : vis[vis.length - 1];
  return { W, naBarra: vis.map(rotulo), noMais: fora.map(rotulo), maisVisivel: visivel(mais), maisAtivo: mais.classList.contains('active'),
    lista: lista.children.map(e => (e.classList.contains('o-dropdown-header') ? 'H:' : '') + e.textContent.trim() + (e.classList.contains('active') ? '*' : '') + (e.getAttribute('aria-current') === 'page' ? '@' : '')),
    folga: ultimo ? Math.round(trayLeft() - caixa(ultimo).right) : null, ariaExpanded: mais.firstElementChild.getAttribute('aria-expanded'), aberto: mais.open };
}
const tecla = (alvo, key) => disparar(alvo, 'keydown', { key });
const R = {};
for (const w of [1600, 1440, 1280, 1024, 950]) { W = w; montar('Minha segurança'); rodar(); R['larg-' + w] = estado(); }
W = 1024; montar('Logs'); rodar(); R.ativoNoMais = estado();
W = 1024; montar('Minha segurança'); rodar(); W = 900; disparar(window, 'resize', {}); rodarRafs(); R.gaveta = estado();
W = 1440; disparar(window, 'resize', {}); rodarRafs(); R.voltou1440 = estado();
W = 1024; disparar(window, 'resize', {}); rodarRafs(); R.resize1024 = estado();
// sincronização com texto maior: o ResizeObserver da área da direita pede o recálculo
W = 1280; montar('Minha segurança'); rodar(); R.sincAntes = estado();
pill.querySelector('.sync-text').textContent = 'Sincronizando 3 registros com a nuvem…';
ros.filter(r => !r.off).forEach(r => r.f([])); rodarRafs(); R.sincDepois = estado();
// teclado
W = 1024; montar('Minha segurança'); rodar();
const mais = nav.querySelector('.o-menu-mais'), resumo = mais.firstElementChild, lista = mais.lastElementChild;
const foco = () => document.activeElement ? document.activeElement.textContent.trim() : null;
const K = {};
tecla(resumo, 'ArrowDown'); K.abriu = mais.open; K.aria = resumo.getAttribute('aria-expanded'); K.primeiro = foco();
tecla(document.activeElement, 'ArrowDown'); K.segundo = foco();
tecla(document.activeElement, 'End'); K.ultimo = foco();
tecla(document.activeElement, 'Home'); K.home = foco();
tecla(document.activeElement, 'ArrowUp'); K.circulou = foco();
tecla(document.activeElement, 'Escape'); K.fechouEsc = !mais.open; K.focoNoMais = document.activeElement === resumo; K.ariaFechado = resumo.getAttribute('aria-expanded');
tecla(resumo, 'Enter'); K.enterAbre = mais.open;
disparar(body, 'click', {}); K.cliqueForaFecha = !mais.open;
mais.open = true; nav.querySelector('details[data-dropdown]').open = true; K.outroMenuFecha = !mais.open;
R.teclado = K;
// celular: ponto da sincronização
W = 390; montar('Minha segurança'); rodar();
const ponto = tray.querySelector('.o-sync-ponto');
R.celular = { ponto: !!ponto, primeiroDaArea: tray.firstElementChild === ponto, classe: ponto && ponto.className, aria: ponto && ponto.getAttribute('aria-label'), href: ponto && ponto.href };
pill.className = 'o-sync o-sync-error'; pill.querySelector('.sync-text').textContent = 'Erro na sincronização';
mos.filter(m => !m.off).forEach(m => m.f([]));
R.celular.classeErro = ponto.className; R.celular.ariaErro = ponto.getAttribute('aria-label');
// troca de tela (spa.js): nova execução solta os observadores da anterior e não duplica o "Mais"
const antes = desligados; montar('Minha segurança'); rodar(); R.spa = { desligou: desligados > antes, mais: nav.querySelectorAll('.o-menu-mais').length, pontos: tray.querySelectorAll('.o-sync-ponto').length };
console.log(JSON.stringify(R));
