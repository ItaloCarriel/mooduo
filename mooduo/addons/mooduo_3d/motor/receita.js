// Receita v1 do Personalizador 3D (etapa E2): validador e valores do cliente no navegador.
// Espelho de mooduo/addons/mooduo_3d/receitas.py (mesma ordem de conferência, mesmos códigos de erro). O esquema
// (formas, operações, limites) vem de motor/esquema_v1.json, o mesmo arquivo que o Python lê.
// Formato de erro: {chave, parte, operacao, codigo, mensagem, valores}.

import * as X from "./expressoes.js";

const RE_CHAVE = /^[a-z][a-z0-9_]{0,29}$/;
const RE_REF = /^\$([a-z][a-z0-9_]{0,29})$/;
const RE_COR = /^#[0-9A-Fa-f]{6}$/;
const RE_FONTE = /^[A-Za-z0-9_-]{1,40}$/;
const RE_ARQUIVO = /^[A-Za-z0-9_.-]{1,64}$/;
const RE_PLANO = /^[a-z][a-z0-9_]{0,29}$/;
const RE_CONTROLE = /[\x00-\x1f\x7f]/;
const RE_BRANCO = /^[ \t\n\r]*$/;
const NUMERICOS = ["numero", "inteiro", "booleano"];

export const MENSAGENS = {
  receita_invalida: "A receita precisa ser um objeto JSON.",
  schema_desconhecido: "Versão do esquema da receita desconhecida (esperado 1).",
  chave_desconhecida: "Campo desconhecido na receita.",
  campo_obrigatorio: "Campo obrigatório ausente.",
  tipo_errado: "Tipo de valor errado.",
  unidade_invalida: "A unidade da receita é mm.",
  geracao_invalida: "Geração deve ser auto ou botao.",
  saidas_invalidas: "Saídas devem ser stl, obj e/ou 3mf, sem repetir.",
  limite_excedido: "Itens demais.",
  limite_acima_do_teto: "Limite acima do teto do Personalizador 3D.",
  chave_invalida: "Chave do parâmetro: letras minúsculas, números e _ (começa com letra, até 30).",
  chave_repetida: "Chave de parâmetro repetida.",
  tipo_parametro_desconhecido: "Tipo de parâmetro desconhecido.",
  ajuda_ausente: "Todo campo precisa de texto de ajuda.",
  valor_invalido: "Valor inválido.",
  plano_invalido: "Plano exigido deve ser um código técnico (ex.: pro).",
  unidade_ausente: "Número sem unidade.",
  faixa_ausente: "Falta o mínimo ou o máximo.",
  faixa_invalida: "O mínimo precisa ser menor que o máximo.",
  nao_inteiro: "O valor precisa ser inteiro.",
  padrao_fora_da_faixa: "O valor padrão está fora da faixa permitida.",
  cor_invalida: "Cor no formato #RRGGBB.",
  opcoes_invalidas: "Lista de opções inválida.",
  parte_invalida: "Id da parte: letras minúsculas, números e _ (começa com letra, até 30).",
  parte_repetida: "Id de parte repetido.",
  parte_desconhecida: "A parte citada não existe antes desta.",
  forma_desconhecida: "Forma-base desconhecida.",
  operacao_desconhecida: "Operação desconhecida.",
  forma_ou_parte: "Informe forma ou parte (uma das duas).",
  borda_depois_de_3d: "A borda só vale antes das outras operações.",
  borda_em_forma_3d: "A borda só vale para forma plana.",
  expressao_invalida: "Expressão inválida.",
  divisao_por_zero: "Divisão por zero na expressão.",
  parametro_desconhecido: "A expressão cita um parâmetro que não existe.",
  parametro_nao_numerico: "A expressão cita um parâmetro que não é número.",
  referencia_invalida: "O campo cita um parâmetro de tipo errado.",
  texto_longo_demais: "Texto longo demais.",
  medida_fora_do_limite: "Medida fora do limite permitido.",
  valor_fora_do_limite: "Valor fora do limite do campo.",
  valor_obrigatorio: "Campo obrigatório vazio.",
  imagem_obrigatoria: "Este modelo precisa de uma imagem.",
  // Só no motor (dependem da fonte, da imagem ou da malha gerada)
  texto_nao_cabe: "O texto não cabe na peça.",
  relevo_sem_face_plana: "O relevo vai na face de cima da peça, e esta forma não tem face plana em cima (esfera). Use outra forma ou tire o relevo.",
  letra_sem_desenho: "A fonte não tem desenho para alguma letra.",
  fonte_indisponivel: "Fonte não carregada.",
  imagem_ausente: "Imagem ainda não enviada.",
  malha_base_invalida: "A malha pronta do modelo não é um sólido fechado.",
  malha_vazia: "A peça ficou vazia.",
  triangulos_demais: "A peça passou do limite de triângulos.",
  caixa_grande_demais: "A peça passou do tamanho máximo.",
  medida_incoerente: "Medidas incoerentes entre si.",
  falha_geometria: "Falha ao gerar a geometria.",
};

export function erro(codigo, { chave = null, parte = null, operacao = null, ...valores } = {}) {
  return { chave, parte, operacao, codigo, mensagem: MENSAGENS[codigo] || codigo, valores };
}

const tem = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
const ehObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const num = (v) => typeof v === "number" && Number.isFinite(v);
const inteiro = (v) => num(v) && v === Math.floor(v);
const len = (s) => [...s].length;
const vazio = (s) => RE_BRANCO.test(s);
const texto = (v, max) => typeof v === "string" && !vazio(v) && (max == null || len(v) <= max);
const ehStr = (v) => typeof v === "string";

function mesmo(a, b) {
  if (num(a) && num(b)) return a === b;
  return ehStr(a) && ehStr(b) && a === b;
}

function parametroNumerico(p) {
  if (p._com_erro) return false;
  if (NUMERICOS.includes(p.tipo)) return true;
  return p.tipo === "escolha" && (p.opcoes || []).every((o) => num(o.valor));
}

class Validador {
  constructor(receita, esquema, limitesEmpresa = null) {
    this.r = receita; this.e = esquema; this.L = esquema.limites;
    this.emp = ehObj(limitesEmpresa) ? limitesEmpresa : {};
    this.erros = []; this.params = new Map(); this.partes = []; this.expressoes = [];
  }
  add(codigo, kw = {}) { this.erros.push(erro(codigo, kw)); }
  desconhecidas(obj, permitidas, prefixo, ctx = {}) {
    for (const k of Object.keys(obj).filter((k) => !permitidas.includes(k)).sort()) this.add("chave_desconhecida", { campo: prefixo + k, ...ctx });
  }

  rodar() {
    const r = this.r, e = this.e, L = this.L;
    if (!ehObj(r)) { this.add("receita_invalida"); return this.erros; }
    this.desconhecidas(r, e.chaves_receita, "");
    if (!(num(r.schema) && r.schema === e.schema)) { this.add("schema_desconhecido", { campo: "schema" }); return this.erros; }
    if (tem(r, "unidade") && r.unidade !== "mm") this.add("unidade_invalida", { campo: "unidade" });
    if (tem(r, "geracao") && !(ehStr(r.geracao) && e.geracao.includes(r.geracao))) this.add("geracao_invalida", { campo: "geracao" });
    if (tem(r, "saidas")) {
      const s = r.saidas;
      if (!Array.isArray(s) || !s.length || s.some((x) => !ehStr(x) || !e.saidas.includes(x)) || new Set(s).size !== s.length)
        this.add("saidas_invalidas", { campo: "saidas" });
    }
    if (tem(r, "limites")) this.limites(r.limites);
    let params = tem(r, "parametros") ? r.parametros : [];
    if (!Array.isArray(params)) { this.add("tipo_errado", { campo: "parametros", esperado: "lista" }); params = []; }
    if (params.length > L.parametros_max) this.add("limite_excedido", { campo: "parametros", max: L.parametros_max });
    params.forEach((p, i) => this.parametro(i, p));
    let partes = r.partes;
    if (!Array.isArray(partes)) {
      if (partes == null) this.add("campo_obrigatorio", { campo: "partes" });
      else this.add("tipo_errado", { campo: "partes", esperado: "lista" });
      partes = [];
    } else if (!partes.length) this.add("campo_obrigatorio", { campo: "partes" });
    if (partes.length > L.partes_max) this.add("limite_excedido", { campo: "partes", max: L.partes_max });   // D15/A2: 8 no total...
    if (partes.filter((p) => !(ehObj(p) && p.auxiliar === true)).length > L.partes_exportaveis_max)
      this.add("limite_excedido", { campo: "partes_exportaveis", max: L.partes_exportaveis_max });           // ...e 4 no arquivo
    const totalOps = partes.reduce((n, p) => n + (ehObj(p) && Array.isArray(p.operacoes) ? p.operacoes.length : 0), 0);
    if (totalOps > L.operacoes_max) this.add("limite_excedido", { campo: "operacoes", max: L.operacoes_max });
    partes.forEach((p, j) => this.parte(j, p));
    if (!this.erros.length) this.avaliarPadroes();
    return this.erros;
  }

  limites(lim) {
    const L = this.L;
    if (!ehObj(lim)) { this.add("tipo_errado", { campo: "limites", esperado: "objeto" }); return; }
    this.desconhecidas(lim, this.e.chaves_limites, "limites.");
    if (tem(lim, "triangulos_max")) {
      const t = lim.triangulos_max;
      if (!inteiro(t) || t < 1) this.add("tipo_errado", { campo: "limites.triangulos_max", esperado: "inteiro" });
      else if (t > L.triangulos_teto) this.add("limite_acima_do_teto", { campo: "limites.triangulos_max", max: L.triangulos_teto });
    }
    if (tem(lim, "caixa_max_mm")) {
      const c = lim.caixa_max_mm;
      if (!Array.isArray(c) || c.length !== 3 || c.some((x) => !num(x) || x <= 0)) this.add("tipo_errado", { campo: "limites.caixa_max_mm", esperado: "[x, y, z]" });
      else {
        const tetos = tetoEstruturalCaixa(L, this.emp);
        if (c.some((x, i) => x > tetos[i])) this.add("limite_acima_do_teto", { campo: "limites.caixa_max_mm", max: new Set(tetos).size === 1 ? tetos[0] : tetos });
      }
    }
  }

  parametro(i, p) {
    const campo = "parametros[" + i + "]", L = this.L, e = this.e;
    if (!ehObj(p)) { this.add("tipo_errado", { campo, esperado: "objeto" }); return; }
    const chave = ehStr(p.chave) ? p.chave : null;
    let chaveOk;
    if (chave === null || !RE_CHAVE.test(chave)) { this.add("chave_invalida", { chave, campo: campo + ".chave" }); chaveOk = false; }
    else if (this.params.has(chave)) { this.add("chave_repetida", { chave, campo: campo + ".chave" }); chaveOk = false; }
    else chaveOk = true;
    const tipo = p.tipo;
    if (!ehStr(tipo) || !e.tipos_parametro.includes(tipo)) { this.add("tipo_parametro_desconhecido", { chave, campo: campo + ".tipo" }); return; }
    const cp = e.chaves_parametro;
    this.desconhecidas(p, cp.comum.concat(cp[tipo]), campo + ".", { chave });
    if (!texto(p.rotulo, L.rotulo_len_max)) this.add("campo_obrigatorio", { chave, campo: campo + ".rotulo" });
    if (!texto(p.ajuda, L.ajuda_len_max)) this.add("ajuda_ausente", { chave, campo: campo + ".ajuda" });
    if (tem(p, "secao") && !(ehStr(p.secao) && e.secoes.includes(p.secao))) this.add("valor_invalido", { chave, campo: campo + ".secao" });
    if (p.plano != null && !(ehStr(p.plano) && RE_PLANO.test(p.plano))) this.add("plano_invalido", { chave, campo: campo + ".plano" });
    if (tem(p, "obrigatorio") && typeof p.obrigatorio !== "boolean") this.add("tipo_errado", { chave, campo: campo + ".obrigatorio", esperado: "booleano" });
    const antes = this.erros.length;
    this["p_" + tipo](p, chave, campo);
    if (chaveOk) this.params.set(chave, this.erros.length === antes ? p : { ...p, _com_erro: true });
  }

  p_numero(p, chave, campo, int = false) {
    if (!(ehStr(p.unidade) && this.e.unidades.includes(p.unidade))) this.add("unidade_ausente", { chave, campo: campo + ".unidade" });
    const mn = p.min, mx = p.max, pd = p.padrao;
    if (!(num(mn) && num(mx))) { this.add("faixa_ausente", { chave, campo: campo + ".min" }); return; }
    if (int && !(inteiro(mn) && inteiro(mx))) this.add("nao_inteiro", { chave, campo: campo + ".min" });
    if (mn >= mx) this.add("faixa_invalida", { chave, campo: campo + ".min" });
    if (!num(pd)) this.add("campo_obrigatorio", { chave, campo: campo + ".padrao" });
    else if (int && !inteiro(pd)) this.add("nao_inteiro", { chave, campo: campo + ".padrao" });
    else if (pd < mn || pd > mx) this.add("padrao_fora_da_faixa", { chave, campo: campo + ".padrao" });
    if (tem(p, "passo") && !(num(p.passo) && p.passo > 0)) this.add("valor_invalido", { chave, campo: campo + ".passo" });
  }
  p_inteiro(p, chave, campo) { this.p_numero(p, chave, campo, true); }
  p_texto(p, chave, campo) {
    const ml = p.max_len;
    if (!(inteiro(ml) && ml >= 1 && ml <= this.L.texto_len_teto)) { this.add("faixa_ausente", { chave, campo: campo + ".max_len" }); return; }
    if (tem(p, "min_len") && !(inteiro(p.min_len) && p.min_len >= 0 && p.min_len <= ml)) this.add("faixa_invalida", { chave, campo: campo + ".min_len" });
    const pd = p.padrao;
    if (!ehStr(pd)) this.add("campo_obrigatorio", { chave, campo: campo + ".padrao" });
    else if (len(pd) > ml) this.add("padrao_fora_da_faixa", { chave, campo: campo + ".padrao" });
    else if (RE_CONTROLE.test(pd)) this.add("valor_invalido", { chave, campo: campo + ".padrao" });
  }
  p_cor(p, chave, campo) {
    if (!(ehStr(p.padrao) && RE_COR.test(p.padrao))) this.add("cor_invalida", { chave, campo: campo + ".padrao" });
    if (tem(p, "paleta")) {
      const pal = p.paleta;
      const ok = texto(pal, 40) || (Array.isArray(pal) && pal.length >= 1 && pal.length <= this.L.opcoes_max && pal.every((c) => ehStr(c) && RE_COR.test(c)));
      if (!ok) this.add("valor_invalido", { chave, campo: campo + ".paleta" });
    }
  }
  p_escolha(p, chave, campo) {
    const op = p.opcoes, valores = [];
    let ok = Array.isArray(op) && op.length >= 1 && op.length <= this.L.opcoes_max;
    if (ok) {
      for (const o of op) {
        if (!ehObj(o) || Object.keys(o).some((k) => k !== "valor" && k !== "rotulo") || !texto(o.rotulo, this.L.rotulo_len_max)
            || !(num(o.valor) || texto(o.valor, 60)) || valores.some((v) => mesmo(o.valor, v))) { ok = false; break; }
        valores.push(o.valor);
      }
    }
    if (!ok) { this.add("opcoes_invalidas", { chave, campo: campo + ".opcoes" }); return; }
    if (!valores.some((v) => mesmo(p.padrao, v))) this.add("padrao_fora_da_faixa", { chave, campo: campo + ".padrao" });
  }
  p_booleano(p, chave, campo) { if (typeof p.padrao !== "boolean") this.add("campo_obrigatorio", { chave, campo: campo + ".padrao" }); }
  p_fonte(p, chave, campo) {
    const op = p.opcoes;
    if (tem(p, "opcoes") && !(Array.isArray(op) && op.length >= 1 && op.length <= this.L.opcoes_max
        && op.every((f) => ehStr(f) && RE_FONTE.test(f)) && new Set(op).size === op.length)) {
      this.add("opcoes_invalidas", { chave, campo: campo + ".opcoes" }); return;
    }
    const pd = p.padrao;
    if (!(ehStr(pd) && RE_FONTE.test(pd))) this.add("campo_obrigatorio", { chave, campo: campo + ".padrao" });
    else if (Array.isArray(op) && !op.includes(pd)) this.add("padrao_fora_da_faixa", { chave, campo: campo + ".padrao" });
  }
  p_imagem(p, chave, campo) { if (p.padrao != null) this.add("valor_invalido", { chave, campo: campo + ".padrao" }); }
  p_forma(p, chave, campo) {
    const op = p.opcoes;
    if (!(Array.isArray(op) && op.length >= 1 && op.length <= this.L.opcoes_max && op.every((f) => ehStr(f) && tem(this.e.formas, f)) && new Set(op).size === op.length)) {
      this.add("opcoes_invalidas", { chave, campo: campo + ".opcoes" }); return;
    }
    if (!op.includes(p.padrao)) this.add("padrao_fora_da_faixa", { chave, campo: campo + ".padrao" });
  }

  parte(j, p) {
    const campo = "partes[" + j + "]", L = this.L;
    if (!ehObj(p)) { this.add("tipo_errado", { campo, esperado: "objeto" }); return; }
    const pid = ehStr(p.id) ? p.id : null;
    let pidOk;
    if (pid === null || !RE_CHAVE.test(pid)) { this.add("parte_invalida", { parte: pid, campo: campo + ".id" }); pidOk = false; }
    else if (this.partes.includes(pid)) { this.add("parte_repetida", { parte: pid, campo: campo + ".id" }); pidOk = false; }
    else pidOk = true;
    const ctx = { parte: pid };
    this.desconhecidas(p, this.e.chaves_parte, campo + ".", ctx);
    if (tem(p, "nome") && !texto(p.nome, L.rotulo_len_max)) this.add("tipo_errado", { campo: campo + ".nome", esperado: "texto", ...ctx });
    if (tem(p, "auxiliar") && typeof p.auxiliar !== "boolean") this.add("tipo_errado", { campo: campo + ".auxiliar", esperado: "booleano", ...ctx });
    if (tem(p, "cor")) this.arg({ t: "cor" }, p.cor, campo + ".cor", ctx);
    else if (p.auxiliar !== true) this.add("campo_obrigatorio", { campo: campo + ".cor", ...ctx });
    if (tem(p, "se")) this.arg({ t: "num" }, p.se, campo + ".se", ctx);
    let plana = false;
    if (tem(p, "forma")) plana = this.forma(p.forma, campo + ".forma", ctx);
    else this.add("campo_obrigatorio", { campo: campo + ".forma", ...ctx });
    let ops = tem(p, "operacoes") ? p.operacoes : [];
    if (!Array.isArray(ops)) { this.add("tipo_errado", { campo: campo + ".operacoes", esperado: "lista", ...ctx }); ops = []; }
    if (ops.length > L.operacoes_por_parte_max) this.add("limite_excedido", { campo: campo + ".operacoes", max: L.operacoes_por_parte_max, ...ctx });
    let soBorda = true;
    ops.forEach((op, k) => { soBorda = this.operacao(k, op, campo + ".operacoes[" + k + "]", plana, soBorda, pid); });
    if (this.ofereceEsfera(p.forma)) // relevo na esfera ficaria solto (parecer A6): recusa já na receita
      ops.forEach((op, k) => {
        if (ehObj(op) && (op.op === "relevo_texto" || op.op === "relevo_imagem") && op.altura !== 0)
          this.add("relevo_sem_face_plana", { campo: campo + ".operacoes[" + k + "]", forma: "esfera", parte: pid, operacao: k });
      });
    if (pidOk) this.partes.push(pid);
  }

  operacao(k, op, campo, plana, soBorda, pid) {
    const ctx = { parte: pid, operacao: k };
    if (!ehObj(op)) { this.add("tipo_errado", { campo, esperado: "objeto", ...ctx }); return false; }
    const spec = ehStr(op.op) && tem(this.e.operacoes, op.op) ? this.e.operacoes[op.op] : null;
    if (!spec) { this.add("operacao_desconhecida", { campo: campo + ".op", ...ctx }); return false; }
    this.desconhecidas(op, ["op", "se", ...Object.keys(spec.args)], campo + ".", ctx);
    if (spec.um_de && spec.um_de.filter((a) => tem(op, a)).length !== 1) this.add("forma_ou_parte", { campo, ...ctx });
    if (spec.plana) {
      if (!plana) this.add("borda_em_forma_3d", { campo, ...ctx });
      else if (!soBorda) this.add("borda_depois_de_3d", { campo, ...ctx });
    }
    if (tem(op, "se")) this.arg({ t: "num" }, op.se, campo + ".se", ctx);
    this.args(spec.args, op, campo, ctx);
    return soBorda && !!spec.plana;
  }

  // A forma da parte é esfera, ou um parâmetro de forma que oferece esfera (espelho de oferece_esfera em receitas.py).
  ofereceEsfera(f) {
    const tipo = ehObj(f) ? f.tipo : null;
    if (!ehStr(tipo)) return false;
    const m = RE_REF.exec(tipo);
    if (!m) return tipo === "esfera";
    const p = this.params.get(m[1]);
    return ehObj(p) && p.tipo === "forma" && Array.isArray(p.opcoes) && p.opcoes.includes("esfera");
  }

  forma(f, campo, ctx) {
    const e = this.e;
    if (!ehObj(f)) { this.add("tipo_errado", { campo, esperado: "objeto", ...ctx }); return false; }
    const tipo = f.tipo;
    const m = ehStr(tipo) ? RE_REF.exec(tipo) : null;
    let nomes;
    if (m) {
      const p = this.params.get(m[1]);
      if (!p) { this.add("parametro_desconhecido", { campo: campo + ".tipo", ref: m[1], ...ctx }); return false; }
      if (p.tipo !== "forma" || p._com_erro) { this.add("referencia_invalida", { campo: campo + ".tipo", ref: m[1], ...ctx }); return false; }
      nomes = [...p.opcoes];
    } else if (ehStr(tipo) && tem(e.formas, tipo)) nomes = [tipo];
    else { this.add("forma_desconhecida", { campo: campo + ".tipo", ...ctx }); return false; }
    const specs = {}, obrig = [];
    for (const n of nomes) {
      for (const [a, s] of Object.entries(e.formas[n].args)) {
        if (!tem(specs, a)) specs[a] = s;
        if (s.obrig && !obrig.includes(a)) obrig.push(a);
      }
    }
    this.desconhecidas(f, ["tipo", ...Object.keys(specs)], campo + ".", ctx);
    for (const [a, s] of Object.entries(specs)) {
      if (tem(f, a)) this.arg(s, f[a], campo + "." + a, ctx);
      else if (obrig.includes(a)) this.add("campo_obrigatorio", { campo: campo + "." + a, ...ctx });
    }
    return nomes.every((n) => e.formas[n].plana);
  }

  args(specs, obj, campo, ctx) {
    for (const [a, s] of Object.entries(specs)) {
      if (tem(obj, a)) this.arg(s, obj[a], campo + "." + a, ctx);
      else if (s.obrig) this.add("campo_obrigatorio", { campo: campo + "." + a, ...ctx });
    }
  }

  ref(v) { const m = ehStr(v) ? RE_REF.exec(v) : null; return m ? m[1] : null; }
  refTipo(ref, tipos, campo, ctx) {
    const p = this.params.get(ref);
    if (!p) this.add("parametro_desconhecido", { campo, ref, ...ctx });
    else if (!tipos.includes(p.tipo)) this.add("referencia_invalida", { campo, ref, ...ctx });
  }

  arg(s, v, campo, ctx) {
    const t = s.t, L = this.L;
    if (t === "num" || t === "int") {
      if (num(v)) {
        if ((tem(s, "min") && v < s.min) || (tem(s, "max") && v > s.max)) this.add("medida_fora_do_limite", { campo, valor: v, min: s.min ?? null, max: s.max ?? null, ...ctx });
        else if (t === "int" && !inteiro(v)) this.add("nao_inteiro", { campo, ...ctx });
        return;
      }
      if (!ehStr(v)) { this.add("tipo_errado", { campo, esperado: "número ou expressão", ...ctx }); return; }
      let arvore;
      try { arvore = X.compilar(v); }
      catch (ex) {
        if (!(ex instanceof X.ErroExpressao)) throw ex;
        this.add("expressao_invalida", { campo, expressao: [...v].slice(0, X.LEN_MAX).join(""), motivo: ex.motivo, ...ctx }); return;
      }
      let ok = true;
      for (const ref of X.referencias(arvore)) {
        const p = this.params.get(ref);
        if (!p) { this.add("parametro_desconhecido", { campo, ref, ...ctx }); ok = false; }
        else if (!parametroNumerico(p)) { this.add("parametro_nao_numerico", { campo, ref, ...ctx }); ok = false; }
      }
      if (ok) this.expressoes.push([arvore, s, campo, ctx]);
      return;
    }
    if (t === "texto") {
      const ref = this.ref(v);
      if (ref) this.refTipo(ref, ["texto"], campo, ctx);
      else if (!ehStr(v)) this.add("tipo_errado", { campo, esperado: "texto", ...ctx });
      else if (len(v) > L.texto_len_teto) this.add("texto_longo_demais", { campo, max: L.texto_len_teto, ...ctx });
      else if (RE_CONTROLE.test(v)) this.add("valor_invalido", { campo, ...ctx });
      return;
    }
    if (t === "cor") {
      const ref = this.ref(v);
      if (ref) this.refTipo(ref, ["cor"], campo, ctx);
      else if (!(ehStr(v) && RE_COR.test(v))) this.add("cor_invalida", { campo, ...ctx });
      return;
    }
    if (t === "fonte") {
      const ref = this.ref(v);
      if (ref) this.refTipo(ref, ["fonte"], campo, ctx);
      else if (!(ehStr(v) && RE_FONTE.test(v))) this.add("valor_invalido", { campo, ...ctx });
      return;
    }
    if (t === "imagem") {
      const ref = this.ref(v);
      if (ref) this.refTipo(ref, ["imagem"], campo, ctx);
      else this.add("referencia_invalida", { campo, ...ctx });
      return;
    }
    if (t === "malha") { if (!(ehStr(v) && RE_ARQUIVO.test(v))) this.add("valor_invalido", { campo, ...ctx }); return; }
    if (t === "enum") { if (!ehStr(v) || !s.valores.includes(v)) this.add("valor_invalido", { campo, ...ctx }); return; }
    if (t === "forma") { this.forma(v, campo, ctx); return; }
    if (t === "parte") { if (!ehStr(v) || !this.partes.includes(v)) this.add("parte_desconhecida", { campo, ...ctx }); }
  }

  avaliarPadroes() {
    const valores = padroes(this.r);
    for (const [arvore, s, campo, ctx] of this.expressoes) {
      let v;
      try { v = X.avaliarArvore(arvore, valores); }
      catch (ex) {
        if (!(ex instanceof X.ErroExpressao)) throw ex;
        this.add(ex.codigo, { campo, ...(ex.ref ? { ref: ex.ref } : {}), ...ctx }); continue;
      }
      if ((tem(s, "min") && v < s.min) || (tem(s, "max") && v > s.max)) this.add("medida_fora_do_limite", { campo, valor: v, min: s.min ?? null, max: s.max ?? null, ...ctx });
      else if (s.t === "int" && !inteiro(v)) this.add("nao_inteiro", { campo, ...ctx });
    }
  }
}

// Gancho limitesEmpresa (opcional, ainda sem uso; D26 entra na E4/E5): { caixa_max_mm: [x, y, z], triangulos_max }.
// Caixa: sem empresa, 250 (caixa_teto_mm); com empresa, o dela até caixa_teto_empresa_mm (350). Triângulos: só baixa.
// Espelho de teto_triangulos/teto_caixa em receitas.py.
export function tetoTriangulos(L, emp) {
  const t = emp && emp.triangulos_max;
  return inteiro(t) && t > 0 ? Math.min(L.triangulos_teto, t) : L.triangulos_teto;
}
// O validador confere só o teto estrutural (250 sem empresa; 350 com empresa); o limite da empresa só baixa o efetivo na geração.
export function tetoEstruturalCaixa(L, emp) {
  const c = emp && emp.caixa_max_mm;
  const t = Array.isArray(c) && c.length === 3 && c.every((x) => num(x) && x > 0) ? L.caixa_teto_empresa_mm : L.caixa_teto_mm;
  return [t, t, t];
}
export function tetoCaixa(L, emp) {
  const c = emp && emp.caixa_max_mm;
  if (Array.isArray(c) && c.length === 3 && c.every((x) => num(x) && x > 0)) return c.map((x) => Math.min(L.caixa_teto_empresa_mm, x));
  return [L.caixa_teto_mm, L.caixa_teto_mm, L.caixa_teto_mm];
}

export function validarReceita(receita, esquema, { limitesEmpresa = null } = {}) {
  return new Validador(receita, esquema, limitesEmpresa).rodar();
}

export function padroes(receita) {
  const out = {};
  for (const p of receita.parametros || []) {
    if (ehObj(p) && ehStr(p.chave) && !tem(out, p.chave)) {
      if (NUMERICOS.includes(p.tipo) || (p.tipo === "escolha" && num(p.padrao))) out[p.chave] = p.padrao;
    }
  }
  return out;
}

// Valores do cliente conferidos contra a receita (espelho de receitas.normalizar_valores). "liberado(codigo)" diz se o
// plano libera o campo (D21); null = tudo liberado (MVP).
export function normalizarValores(receita, valores, liberado = null) {
  valores = ehObj(valores) ? valores : {};
  const out = {}, erros = [];
  for (const p of receita.parametros || []) {
    const chave = p.chave, pd = p.padrao;
    let v = tem(valores, chave) ? valores[chave] : pd;
    if (p.plano && liberado && !liberado(p.plano)) v = pd;
    const codigo = conferirValor(p, v);
    if (codigo) {
      erros.push(erro(codigo, { chave, campo: chave }));
      if (codigo !== "imagem_obrigatoria") v = pd;
    }
    out[chave] = p.tipo === "cor" && ehStr(v) ? v.toUpperCase() : v;
  }
  return { valores: out, erros };
}

function conferirValor(p, v) {
  const tipo = p.tipo;
  if (tipo === "numero" || tipo === "inteiro") {
    if (!num(v) || (tipo === "inteiro" && !inteiro(v))) return "valor_invalido";
    return v < p.min || v > p.max ? "valor_fora_do_limite" : null;
  }
  if (tipo === "texto") {
    if (!ehStr(v) || RE_CONTROLE.test(v)) return "valor_invalido";
    if (len(v) > p.max_len) return "texto_longo_demais";
    if ((p.obrigatorio && vazio(v)) || len(v) < (p.min_len || 0)) return "valor_obrigatorio";
    return null;
  }
  if (tipo === "cor") return ehStr(v) && RE_COR.test(v) ? null : "valor_invalido";
  if (tipo === "escolha") return p.opcoes.some((o) => mesmo(v, o.valor)) ? null : "valor_invalido";
  if (tipo === "booleano") return typeof v === "boolean" ? null : "valor_invalido";
  if (tipo === "fonte") {
    if (!(ehStr(v) && RE_FONTE.test(v))) return "valor_invalido";
    return Array.isArray(p.opcoes) && !p.opcoes.includes(v) ? "valor_invalido" : null;
  }
  if (tipo === "imagem") {
    if (v == null) return p.obrigatorio ? "imagem_obrigatoria" : null;
    return ehStr(v) && RE_ARQUIVO.test(v) ? null : "valor_invalido";
  }
  if (tipo === "forma") return p.opcoes.includes(v) ? null : "valor_invalido";
  return "valor_invalido";
}
