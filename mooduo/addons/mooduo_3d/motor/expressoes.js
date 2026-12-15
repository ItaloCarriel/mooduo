// Avaliador de expressões das receitas do Personalizador 3D (etapa E2), sem eval nem Function.
// Espelho de mooduo/addons/mooduo_3d/expressoes.py: mesma gramática, mesmos limites e mesmos códigos de erro.
// Os dois rodam a mesma bateria (motor/testes/expressoes_casos.json).

export const LEN_MAX = 200;
export const PROFUNDIDADE_MAX = 20;
const ALIAS = { "×": "*", "÷": "/", "−": "-" };
const TOKEN = /[ \t\n\r]*(?:([0-9]+(?:\.[0-9]*)?|\.[0-9]+)|\$([a-z][a-z0-9_]{0,29})|([a-z]+)|([\s\S]))/uy;

export class ErroExpressao extends Error {
  constructor(codigo, motivo = "", ref = null) {
    super(motivo ? codigo + ": " + motivo : codigo);
    this.codigo = codigo; this.motivo = motivo; this.ref = ref;
  }
}

function tokens(texto) {
  if (typeof texto !== "string") throw new ErroExpressao("expressao_invalida", "nao_e_texto");
  if ([...texto].length > LEN_MAX) throw new ErroExpressao("expressao_invalida", "longa_demais");
  texto = [...texto].map((ch) => ALIAS[ch] || ch).join("");
  const out = [];
  let pos = 0;
  while (pos < texto.length) {
    if (/^[ \t\n\r]*$/.test(texto.slice(pos))) break;
    TOKEN.lastIndex = pos;
    const m = TOKEN.exec(texto);
    if (!m) throw new ErroExpressao("expressao_invalida", "caractere");
    const [, num, ref, nome, outro] = m;
    if (num !== undefined) out.push(["num", Number(num)]);
    else if (ref !== undefined) out.push(["ref", ref]);
    else if (nome !== undefined) {
      if (nome !== "min" && nome !== "max") throw new ErroExpressao("expressao_invalida", "nome_desconhecido");
      out.push(["fn", nome]);
    } else if ("+-*/(),".includes(outro)) out.push(["op", outro]);
    else throw new ErroExpressao("expressao_invalida", "caractere");
    pos = TOKEN.lastIndex;
  }
  if (!out.length) throw new ErroExpressao("expressao_invalida", "vazia");
  return out;
}

class Parser {
  constructor(t) { this.t = t; this.i = 0; this.prof = 0; }
  ver() { return this.i < this.t.length ? this.t[this.i] : ["fim", null]; }
  e(tipo, valor) { const tk = this.ver(); return tk[0] === tipo && tk[1] === valor; }
  comer(tipo, valor) {
    const tk = this.ver();
    if (tk[0] !== tipo || (valor !== undefined && tk[1] !== valor)) throw new ErroExpressao("expressao_invalida", "sintaxe");
    this.i += 1;
    return tk;
  }
  entrar() { this.prof += 1; if (this.prof > PROFUNDIDADE_MAX) throw new ErroExpressao("expressao_invalida", "profunda_demais"); }
  expr() {
    this.entrar();
    let no = this.termo();
    while (this.e("op", "+") || this.e("op", "-")) { const op = this.comer("op")[1]; no = [op, no, this.termo()]; }
    this.prof -= 1;
    return no;
  }
  termo() {
    let no = this.unario();
    while (this.e("op", "*") || this.e("op", "/")) { const op = this.comer("op")[1]; no = [op, no, this.unario()]; }
    return no;
  }
  unario() {
    if (this.e("op", "-") || this.e("op", "+")) {
      const op = this.comer("op")[1];
      this.entrar();
      const filho = this.unario();
      this.prof -= 1;
      return op === "-" ? ["neg", filho] : filho;
    }
    return this.primario();
  }
  primario() {
    const tk = this.ver();
    if (tk[0] === "num") { this.i += 1; return ["num", tk[1]]; }
    if (tk[0] === "ref") { this.i += 1; return ["ref", tk[1]]; }
    if (tk[0] === "fn") {
      this.i += 1;
      this.comer("op", "(");
      const args = [this.expr()];
      while (this.e("op", ",")) { this.i += 1; args.push(this.expr()); }
      this.comer("op", ")");
      return [tk[1], ...args];
    }
    if (this.e("op", "(")) { this.i += 1; const no = this.expr(); this.comer("op", ")"); return no; }
    throw new ErroExpressao("expressao_invalida", "sintaxe");
  }
}

export function compilar(texto) {
  const p = new Parser(tokens(texto));
  const no = p.expr();
  if (p.i !== p.t.length) throw new ErroExpressao("expressao_invalida", "sintaxe");
  return no;
}

export function referencias(no) {
  const out = [];
  (function visita(n) {
    if (n[0] === "ref") { if (!out.includes(n[1])) out.push(n[1]); }
    else if (n[0] !== "num") n.slice(1).forEach(visita);
  })(no);
  return out;
}

export function avaliarArvore(no, valores) {
  const tipo = no[0];
  if (tipo === "num") return no[1];
  if (tipo === "ref") {
    if (!Object.prototype.hasOwnProperty.call(valores, no[1])) throw new ErroExpressao("parametro_desconhecido", no[1], no[1]);
    const v = valores[no[1]];
    if (typeof v === "boolean") return v ? 1 : 0;
    if (typeof v !== "number" || !Number.isFinite(v)) throw new ErroExpressao("parametro_desconhecido", no[1], no[1]);
    return v;
  }
  if (tipo === "neg") return -avaliarArvore(no[1], valores);
  if (tipo === "min" || tipo === "max") {
    const vals = no.slice(1).map((a) => avaliarArvore(a, valores));
    let r = vals[0];
    for (const v of vals.slice(1)) r = tipo === "min" ? (v < r ? v : r) : (v > r ? v : r);
    return r;
  }
  const a = avaliarArvore(no[1], valores), b = avaliarArvore(no[2], valores);
  let r;
  if (tipo === "+") r = a + b;
  else if (tipo === "-") r = a - b;
  else if (tipo === "*") r = a * b;
  else { if (b === 0) throw new ErroExpressao("divisao_por_zero"); r = a / b; }
  if (!Number.isFinite(r)) throw new ErroExpressao("expressao_invalida", "fora_do_alcance");
  return r;
}

export function avaliar(expr, valores) {
  if (typeof expr === "boolean") throw new ErroExpressao("expressao_invalida", "nao_e_numero");
  if (typeof expr === "number") {
    if (!Number.isFinite(expr)) throw new ErroExpressao("expressao_invalida", "fora_do_alcance");
    return expr;
  }
  return avaliarArvore(compilar(expr), valores);
}
