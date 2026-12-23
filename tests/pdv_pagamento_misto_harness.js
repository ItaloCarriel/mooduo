/* Executa o trecho real do modal sem rede ou banco, com elementos DOM mínimos. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '../mooduo/web/templates/pdv_caixa.html'), 'utf8');
class Element {
  constructor() {
    this.value = ''; this.textContent = ''; this.children = []; this.events = {};
    this.attrs = {}; this.disabled = false; this.hidden = false;
    this.classList = { add() {}, remove() {}, toggle() {} };
  }
  addEventListener(e, fn) { this.events[e] = fn; }
  setAttribute(a, v) { this.attrs[a] = v; }
  getAttribute(a) { return this.attrs[a]; }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.append(child); }
  replaceChildren() { this.children = []; }
  focus() {}
  select() {}
  click() { if (!this.disabled) this.events.click?.call(this); }
  input(v) { this.value = v; this.events.input?.call(this); }
}
const elements = {};
const el = id => elements[id] ||= new Element();
const pix = new Element(), cash = new Element(), card = new Element();
pix.dataset = { formaId: 'pix', formaTipo: 'pix' }; pix.textContent = 'Pix';
cash.dataset = { formaId: 'cash', formaTipo: 'dinheiro' }; cash.textContent = 'Dinheiro';
card.dataset = { formaId: 'card', formaTipo: 'cartao_credito' }; card.textContent = 'Cartão';
const methods = [pix, cash, card], submissions = [];
const document = {
  querySelectorAll: () => methods,
  querySelector: () => methods.find(x => !x.disabled),
  createElement: () => new Element()
};
const context = vm.createContext({
  el, document, finalizando: false, mostrarAviso: msg => { throw Error(msg); },
  formatar: x => 'R$ ' + x.toFixed(2).replace('.', ','),
  finalizarComEspera: () => submissions.push(el('pagto-ocultos').children.map(x => [x.name, x.value]))
});
vm.runInContext(html.slice(html.indexOf('  var MAX_FORMAS = 4;'), html.indexOf('  /* ---------- finalizar com tela de espera')), context);
const valor = el('pagto-valor'), recebido = el('pagto-recebido'), add = el('pagto-adicionar'), confirm = el('pagto-confirmar');
function init(total) {
  el('pdv-painel').attrs = {'data-total': total, 'data-venda-id': 'venda-teste'};
  vm.runInContext('preparaPagamento()', context);
}
function submit() { el('form-finalizar').events.submit.call(el('form-finalizar'), { preventDefault() {} }); }
init('29.18');
pix.click(); valor.input('20,00'); assert(!add.disabled); assert(confirm.disabled); add.click();
assert.equal(el('pagto-restante').textContent, 'R$ 9,18');
assert.equal(el('pagto-pago').textContent, 'R$ 20,00');
cash.click(); assert.equal(valor.value, '9,18'); assert(add.disabled);
recebido.input('9,17'); assert(add.disabled); recebido.input('10,00'); assert(!add.disabled); add.click();
assert.equal(el('pagto-troco-total').textContent, 'R$ 0,82'); assert(!confirm.disabled);
assert.equal(el('pagto-progresso').value, 100);
submit(); assert.deepEqual(submissions.at(-1), [['forma_1','pix'],['valor_1','20.00'],['recebido_1','20.00'],['forma_2','cash'],['valor_2','9.18'],['recebido_2','10.00']]);
el('pagto-lista').children[1].children[1].click(); assert(confirm.disabled); assert.equal(el('pagto-restante').textContent, 'R$ 9,18');
card.click(); assert(el('pagto-campo-recebido').hidden); add.click(); assert(!confirm.disabled);
submit(); assert.equal(submissions.at(-1)[3][1], 'card');
init('10.00'); pix.click();
for (const invalid of ['0','-1','3abc','10,001','11','1e1','NaN','Infinity']) { valor.input(invalid); assert(add.disabled, invalid); }
valor.input('10'); assert(!add.disabled); add.click(); assert(!confirm.disabled); submit();
assert.deepEqual(submissions.at(-1), [['forma_1','pix'],['valor_1','10.00'],['recebido_1','10.00']]);
init('10.00');
for (const x of [pix, card, pix]) { x.click(); valor.input('2'); add.click(); }
card.click(); valor.input('1'); assert(add.disabled); valor.input('4'); assert(!add.disabled); add.click();
assert.equal(el('pagto-contador').textContent,'4/4'); assert(!confirm.disabled); assert(add.disabled);
submit(); assert.equal(submissions.at(-1).length,12);
init('0.30'); pix.click(); valor.input('0,10'); add.click(); pix.click(); valor.input('0,20'); add.click(); assert(!confirm.disabled);
console.log('Fluxos Pix + dinheiro, troco, remoção, cartão, Pix único, valores inválidos, quatro formas e centavos: OK');
