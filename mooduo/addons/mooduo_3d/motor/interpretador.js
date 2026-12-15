// Interpretador de receitas do Personalizador 3D (etapa E2): receita v1 + valores do cliente -> malha por parte.
// Roda no navegador (Web Worker, a partir da E3) e no Node (testes). Booleanas e extrusão: manifold-3d (WASM);
// texto: opentype.js. Nada de eval: as expressões passam por motor/expressoes.js.
//
//   const motor = criarMotor({ manifold, esquema, fontes: { "Inter-Bold": fonteOpentype }, ativos });
//   const r = motor.gerar(receita, valores);  // {ok, erros, partes, resumo, valores}
//
// manifold: o retorno de Module() do manifold.js (já com setup()). ativos: arquivos já tratados, pela chave/id:
//   imagem vetorizada -> {contornos: [[[x, y], ...], ...]} (E6) ; malha pronta -> {malha: {vertices: [...], triangulos: [...]}} (E5)

import * as X from "./expressoes.js";
import { erro, normalizarValores, validarReceita, tetoTriangulos, tetoCaixa } from "./receita.js";
import { arred, hashMalha } from "./malha.js";

class ErroMotor extends Error {
  constructor(e) { super(e.codigo); this.erroReceita = e; }
}

const JUNTAS = { redonda: "Round", quadrada: "Miter", chanfro: "Square" };
const RE_REF = /^\$([a-z][a-z0-9_]{0,29})$/;
const tem = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k);

export function segmentos(diametro) {
  return Math.min(128, Math.max(24, 4 * Math.ceil((Math.PI * diametro) / 2.4)));
}

export function criarMotor({ manifold, esquema, fontes = {}, ativos = {}, limitesEmpresa = null }) {
  const { Manifold, CrossSection, Mesh } = manifold;

  function gerar(receita, valoresCliente = {}, { liberado = null } = {}) {
    const errosReceita = validarReceita(receita, esquema, { limitesEmpresa });
    if (errosReceita.length) return { ok: false, erros: errosReceita, partes: [], resumo: null, valores: null };
    const { valores, erros: errosValores } = normalizarValores(receita, valoresCliente, liberado);
    const bloqueantes = errosValores.filter((e) => e.codigo !== "imagem_obrigatoria");
    if (bloqueantes.length) return { ok: false, erros: errosValores, partes: [], resumo: null, valores };

    const params = new Map((receita.parametros || []).map((p) => [p.chave, p]));
    const numericos = {};
    for (const [k, p] of params) {
      if (["numero", "inteiro", "booleano"].includes(p.tipo) || (p.tipo === "escolha" && typeof valores[k] === "number")) numericos[k] = valores[k];
    }
    const lixo = [];
    const g = (obj) => { lixo.push(obj); return obj; };
    const lim = receita.limites || {};
    // efetivo = menor entre receita, empresa (gancho limitesEmpresa, D26) e teto; sem empresa, o padrão do esquema
    const triMax = Math.min(lim.triangulos_max ?? esquema.limites.triangulos_padrao, tetoTriangulos(esquema.limites, limitesEmpresa));
    const caixaTeto = limitesEmpresa ? tetoCaixa(esquema.limites, limitesEmpresa) : esquema.limites.caixa_padrao_mm;
    const caixaMax = lim.caixa_max_mm ? lim.caixa_max_mm.map((x, i) => Math.min(x, caixaTeto[i])) : caixaTeto;
    const escalaMin = esquema.limites.texto_escala_min ?? 0.5;

    // ---------------------------------------------------------------- valores dos argumentos
    function n(spec, v, campo, ctx) {
      if (v === undefined) v = spec.padrao;
      if (v === undefined) return undefined;
      let r;
      try { r = X.avaliar(v, numericos); }
      catch (ex) {
        if (!(ex instanceof X.ErroExpressao)) throw ex;
        throw new ErroMotor(erro(ex.codigo, { campo, ...(ex.ref ? { ref: ex.ref } : {}), ...ctx }));
      }
      if ((tem(spec, "min") && r < spec.min) || (tem(spec, "max") && r > spec.max))
        throw new ErroMotor(erro("medida_fora_do_limite", { campo, valor: arred(r, 4), min: spec.min ?? null, max: spec.max ?? null, ...ctx }));
      if (spec.t === "int" && r !== Math.floor(r)) throw new ErroMotor(erro("nao_inteiro", { campo, ...ctx }));
      return r;
    }
    const ref = (v) => { const m = typeof v === "string" ? RE_REF.exec(v) : null; return m ? m[1] : null; };
    const txt = (v) => (ref(v) ? valores[ref(v)] : v);
    const cor = (v) => String(ref(v) ? valores[ref(v)] : v || "#FFFFFF").toUpperCase();
    function fonte(v, campo, ctx) {
      const id = ref(v) ? valores[ref(v)] : (v ?? esquema.fonte_padrao);
      const f = fontes[id];
      if (!f) throw new ErroMotor(erro("fonte_indisponivel", { campo, fonte: id, ...ctx }));
      return f;
    }
    function contornos(v, campo, ctx) {
      const chave = ref(v);
      const p = params.get(chave);
      const id = valores[chave];
      if (id == null) {
        if (p && p.obrigatorio) throw new ErroMotor(erro("imagem_ausente", { chave, campo, ...ctx }));
        return null;
      }
      const a = ativos[id];
      if (!a || !Array.isArray(a.contornos) || !a.contornos.length) throw new ErroMotor(erro("imagem_ausente", { chave, campo, ...ctx }));
      return a.contornos;
    }
    function args(specs, obj, campo, ctx) {
      const out = {};
      for (const [a, s] of Object.entries(specs)) {
        const v = obj[a];
        if (s.t === "num" || s.t === "int") out[a] = n(s, v, campo + "." + a, ctx);
        else out[a] = v === undefined ? s.padrao : v;
      }
      return out;
    }
    // regra do se: vale quando o valor é diferente de zero exato (booleano = 0/1; resto de ponto flutuante conta como verdadeiro)
    const ativa = (obj, campo, ctx) => !tem(obj, "se") || n({ t: "num" }, obj.se, campo + ".se", ctx) !== 0;

    // ---------------------------------------------------------------- 2D
    function secaoTexto(str, f, tamanho, ajustar, campo, ctx) {
      if (typeof str !== "string" || /^[ \t\n\r]*$/.test(str)) return null;
      const faltam = [...new Set([...str].filter((ch) => !/\s/.test(ch) && f.charToGlyphIndex(ch) === 0))];
      if (faltam.length) throw new ErroMotor(erro("letra_sem_desenho", { campo, letras: faltam.join(""), ...ctx }));
      const contornos = caminhoParaContornos(f.getPath(str, 0, 0, tamanho).commands);
      if (!contornos.length) return null;
      let cs = g(CrossSection.nonZero(contornos));
      const b = cs.bounds();
      const largura = b.max[0] - b.min[0];
      let escala = 1;
      if (ajustar !== undefined && largura > ajustar) {
        escala = ajustar / largura;
        if (escala < escalaMin) {
          const letras = [...str].length;
          throw new ErroMotor(erro("texto_nao_cabe", { campo, letras_max: Math.max(1, Math.floor((letras * ajustar) / (largura * escalaMin))),
            largura_mm: arred(largura * escalaMin, 1), largura_max_mm: arred(ajustar, 1), ...ctx }));
        }
      }
      const upm = f.unitsPerEm || 1000;
      const cap = ((f.tables && f.tables.os2 && f.tables.os2.sCapHeight) || 0.7 * upm) / upm * tamanho;
      cs = g(cs.translate([-(b.min[0] + b.max[0]) / 2, -cap / 2]));
      if (escala !== 1) cs = g(cs.scale(escala));
      return cs;
    }

    function secaoImagem(cont, largura) {
      let cs = g(CrossSection.evenOdd(cont));
      const b = cs.bounds();
      const w = b.max[0] - b.min[0];
      if (!(w > 0)) return null;
      cs = g(cs.translate([-(b.min[0] + b.max[0]) / 2, -(b.min[1] + b.max[1]) / 2]));
      return g(cs.scale(largura / w));
    }

    function poligono(pts) { return g(new CrossSection([pts])); }

    // forma -> {secao, espessura} (plana) ou {solido}
    function forma(f, campo, ctx) {
      const tipo = ref(f.tipo) ? valores[ref(f.tipo)] : f.tipo;
      const spec = esquema.formas[tipo];
      const a = args(spec.args, f, campo, ctx);
      switch (tipo) {
        case "caixa": return { secao: g(CrossSection.square([a.largura, a.profundidade], true)), espessura: a.altura };
        case "cilindro": return { secao: g(CrossSection.circle(a.diametro / 2, segmentos(a.diametro))), espessura: a.altura };
        case "esfera": return { solido: g(g(Manifold.sphere(a.diametro / 2, segmentos(a.diametro))).translate([0, 0, a.diametro / 2])) };
        case "poligono_regular": {
          const r = a.diametro / 2, pts = [];
          for (let i = 0; i < a.lados; i++) { const t = Math.PI / 2 + (2 * Math.PI * i) / a.lados; pts.push([r * Math.cos(t), r * Math.sin(t)]); }
          return { secao: poligono(pts), espessura: a.espessura };
        }
        case "placa_arredondada": {
          const r = a.raio || 0;
          if (r > Math.min(a.largura, a.altura) / 2) throw new ErroMotor(erro("medida_incoerente", { campo: campo + ".raio", ...ctx }));
          if (r <= 0) return { secao: g(CrossSection.square([a.largura, a.altura], true)), espessura: a.espessura };
          const dx = a.largura / 2 - r, dy = a.altura / 2 - r, c = g(CrossSection.circle(r, segmentos(2 * r)));
          const cantos = [[-dx, -dy], [dx, -dy], [dx, dy], [-dx, dy]].map((p) => g(c.translate(p)));
          return { secao: g(CrossSection.hull(cantos)), espessura: a.espessura };
        }
        case "estrela": {
          if (a.diametro_interno >= a.diametro_externo) throw new ErroMotor(erro("medida_incoerente", { campo: campo + ".diametro_interno", ...ctx }));
          const pts = [];
          for (let i = 0; i < 2 * a.pontas; i++) {
            const r = (i % 2 ? a.diametro_interno : a.diametro_externo) / 2, t = Math.PI / 2 + (Math.PI * i) / a.pontas;
            pts.push([r * Math.cos(t), r * Math.sin(t)]);
          }
          return { secao: poligono(pts), espessura: a.espessura };
        }
        case "coracao": {
          const h = Math.SQRT2 / 2;
          const quadrado = poligono([[0, -h], [h, 0], [0, h], [-h, 0]]);
          const c = g(CrossSection.circle(0.5, 64));
          let cs = g(CrossSection.union([quadrado, g(c.translate([-h / 2, h / 2])), g(c.translate([h / 2, h / 2]))]));
          const b = cs.bounds();
          cs = g(cs.translate([-(b.min[0] + b.max[0]) / 2, -(b.min[1] + b.max[1]) / 2]));
          return { secao: g(cs.scale(a.largura / (b.max[0] - b.min[0]))), espessura: a.espessura };
        }
        case "texto": {
          const cs = secaoTexto(txt(a.texto), fonte(a.fonte, campo + ".fonte", ctx), a.tamanho, a.ajustar_largura, campo, ctx);
          return { secao: cs, espessura: a.espessura };
        }
        case "contorno_de_imagem": {
          const cont = contornos(a.imagem, campo + ".imagem", ctx);
          return { secao: cont ? secaoImagem(cont, a.largura) : null, espessura: a.espessura };
        }
        case "modelo_base": {
          const m = ativos[a.malha] && ativos[a.malha].malha;
          if (!m) throw new ErroMotor(erro("malha_base_invalida", { campo: campo + ".malha", ...ctx }));
          let s;
          try {
            const mesh = new Mesh({ numProp: 3, vertProperties: Float32Array.from(m.vertices), triVerts: Uint32Array.from(m.triangulos) });
            mesh.merge();
            s = g(new Manifold(mesh));
          } catch (_ex) { throw new ErroMotor(erro("malha_base_invalida", { campo: campo + ".malha", ...ctx })); }
          if (s.status() !== "NoError" || s.isEmpty()) throw new ErroMotor(erro("malha_base_invalida", { campo: campo + ".malha", ...ctx }));
          return { solido: a.escala === 1 ? s : g(s.scale(a.escala)) };
        }
      }
      throw new ErroMotor(erro("forma_desconhecida", { campo: campo + ".tipo", ...ctx }));
    }

    const vazio = () => g(Manifold.union([]));
    const solidoDe = (peca) => {
      if (!peca.solido) {
        peca.solido = peca.secao && !peca.secao.isEmpty() ? g(peca.secao.extrude(peca.espessura)) : vazio();
        peca.secao = null;
      }
      return peca.solido;
    };

    // ---------------------------------------------------------------- operações
    const finais = new Map();
    function operacao(peca, op, campo, ctx) {
      const spec = esquema.operacoes[op.op];
      const a = args(spec.args, op, campo, ctx);
      if (op.op === "borda") {
        if (peca.secao) peca.secao = g(peca.secao.offset(a.distancia, JUNTAS[a.junta], 2, segmentos(2 * Math.abs(a.distancia))));
        return;
      }
      let s = solidoDe(peca);
      const caixa = () => s.boundingBox();
      switch (op.op) {
        case "mover": s = g(s.translate([a.x, a.y, a.z])); break;
        case "girar": s = g(s.rotate([a.x, a.y, a.z])); break;
        case "escalar": s = g(s.scale([a.x ?? a.fator ?? 1, a.y ?? a.fator ?? 1, a.z ?? a.fator ?? 1])); break;
        case "espelhar": s = g(s.mirror(a.eixo === "x" ? [1, 0, 0] : a.eixo === "y" ? [0, 1, 0] : [0, 0, 1])); break;
        case "unir": case "subtrair": case "intersectar": {
          let ferramenta;
          if (op.forma !== undefined) ferramenta = solidoDe(forma(op.forma, campo + ".forma", ctx));
          else ferramenta = finais.get(op.parte) || vazio();
          if (a.rx || a.ry || a.rz) ferramenta = g(ferramenta.rotate([a.rx, a.ry, a.rz]));
          if (a.x || a.y || a.z) ferramenta = g(ferramenta.translate([a.x, a.y, a.z]));
          s = g(op.op === "unir" ? s.add(ferramenta) : op.op === "subtrair" ? s.subtract(ferramenta) : s.intersect(ferramenta));
          break;
        }
        case "furo": {
          if (s.isEmpty()) break;
          const b = caixa(), h = b.max[2] - b.min[2] + 2;
          s = g(s.subtract(g(g(Manifold.cylinder(h, a.diametro / 2, a.diametro / 2, segmentos(a.diametro))).translate([a.x, a.y, b.min[2] - 1]))));
          break;
        }
        case "argola": {
          if (a.diametro_interno >= a.diametro_externo) throw new ErroMotor(erro("medida_incoerente", { campo: campo + ".diametro_interno", ...ctx }));
          if (s.isEmpty()) break;
          const b = caixa(), esp = a.espessura ?? (b.max[2] - b.min[2]);
          const anel = g(g(CrossSection.circle(a.diametro_externo / 2, segmentos(a.diametro_externo)))
            .subtract(g(CrossSection.circle(a.diametro_interno / 2, segmentos(a.diametro_interno)))));
          const ri = a.diametro_interno / 2, d = a.deslocamento;
          const centro = { topo: [d, b.max[1] + ri], base: [d, b.min[1] - ri], esquerda: [b.min[0] - ri, d], direita: [b.max[0] + ri, d] }[a.posicao];
          s = g(s.add(g(g(anel.extrude(esp)).translate([centro[0], centro[1], b.min[2]]))));
          break;
        }
        case "relevo_texto": case "relevo_imagem": {
          if (a.altura === 0) break;
          // o relevo vai no topo da caixa da peça: a esfera não tem face plana em cima (ficaria uma ilha solta)
          if (peca.tipoBase === "esfera") throw new ErroMotor(erro("relevo_sem_face_plana", { campo, forma: "esfera", ...ctx }));
          const cs = op.op === "relevo_texto"
            ? secaoTexto(txt(a.texto), fonte(a.fonte, campo + ".fonte", ctx), a.tamanho, a.ajustar_largura, campo, ctx)
            : (() => { const c = contornos(a.imagem, campo + ".imagem", ctx); return c ? secaoImagem(c, a.largura) : null; })();
          if (!cs || cs.isEmpty() || s.isEmpty()) break;
          const topo = caixa().max[2], h = Math.abs(a.altura);
          if (a.altura > 0) s = g(s.add(g(g(cs.extrude(h)).translate([a.x, a.y, topo]))));
          else s = g(s.subtract(g(g(cs.extrude(h + 0.5)).translate([a.x, a.y, topo - h]))));
          break;
        }
      }
      peca.solido = s;
      if (s.numTri() > triMax) throw new ErroMotor(erro("triangulos_demais", { triangulos: s.numTri(), max: triMax, ...ctx }));
    }

    // ---------------------------------------------------------------- execução
    try {
      const saida = [];
      (receita.partes || []).forEach((parte, j) => {
        const campo = "partes[" + j + "]", ctx = { parte: parte.id };
        if (!ativa(parte, campo, ctx)) { finais.set(parte.id, vazio()); return; }
        const peca = forma(parte.forma, campo + ".forma", ctx);
        peca.tipoBase = parte.forma ? txt(parte.forma.tipo) : null;
        (parte.operacoes || []).forEach((op, k) => {
          const c = campo + ".operacoes[" + k + "]", cx = { parte: parte.id, operacao: k };
          if (ativa(op, c, cx)) operacao(peca, op, c, cx);
        });
        const s = solidoDe(peca);
        if (s.status() !== "NoError") throw new ErroMotor(erro("falha_geometria", { status: s.status(), ...ctx }));
        finais.set(parte.id, s);
        if (!parte.auxiliar && !s.isEmpty()) saida.push({ parte, s });
      });
      if (!saida.length) return { ok: false, erros: [erro("malha_vazia")], partes: [], resumo: null, valores };
      const partes = saida.map(({ parte, s }) => {
        const m = s.getMesh();
        const bb = s.boundingBox();
        return { id: parte.id, nome: parte.nome || parte.id, cor: cor(parte.cor), vertices: Float32Array.from(m.vertProperties),
          triangulos: Uint32Array.from(m.triVerts), numProp: m.numProp, ntri: s.numTri(), volume: s.volume(), caixa: { min: [...bb.min], max: [...bb.max] } };
      });
      const tri = partes.reduce((t, p) => t + p.ntri, 0);
      const min = [0, 1, 2].map((i) => Math.min(...partes.map((p) => p.caixa.min[i])));
      const max = [0, 1, 2].map((i) => Math.max(...partes.map((p) => p.caixa.max[i])));
      const medidas = [0, 1, 2].map((i) => max[i] - min[i]);
      if (tri > triMax) return { ok: false, erros: [erro("triangulos_demais", { triangulos: tri, max: triMax })], partes: [], resumo: null, valores };
      if (medidas.some((m, i) => m > caixaMax[i] + 1e-9))
        return { ok: false, erros: [erro("caixa_grande_demais", { medidas_mm: medidas.map((m) => arred(m, 1)), max_mm: caixaMax })], partes: [], resumo: null, valores };
      const resumo = { triangulos: tri, volume_mm3: partes.reduce((v, p) => v + p.volume, 0), caixa: { min, max }, medidas_mm: medidas,
        hash: hashMalha(partes.map((p) => ({ id: p.id, cor: p.cor, vertices: p.vertices.subarray(0, p.vertices.length), triangulos: p.triangulos }))),
        motor_versao: esquema.motor_versao };
      return { ok: true, erros: errosValores, partes, resumo, valores };
    } catch (ex) {
      if (ex instanceof ErroMotor) return { ok: false, erros: [ex.erroReceita], partes: [], resumo: null, valores };
      return { ok: false, erros: [erro("falha_geometria", { detalhe: String((ex && ex.message) || ex).slice(0, 200) })], partes: [], resumo: null, valores };
    } finally {
      for (const o of lixo) { try { o.delete(); } catch (_ex) { /* já liberado */ } }
    }
  }

  return { gerar, versao: esquema.motor_versao };
}

// Caminho do opentype (y para baixo) -> contornos fechados (y para cima), curvas achatadas de forma determinística.
export function caminhoParaContornos(cmds) {
  const out = [];
  let atual = [], x = 0, y = 0;
  const fechar = () => {
    const pts = [];
    for (const p of atual) { const u = pts[pts.length - 1]; if (!u || u[0] !== p[0] || u[1] !== p[1]) pts.push(p); }
    if (pts.length > 1 && pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1]) pts.pop();
    if (pts.length >= 3) out.push(pts.map(([px, py]) => [px, -py]));
    atual = [];
  };
  const passos = (comp) => Math.min(12, Math.max(2, Math.ceil(comp / 0.3)));
  for (const c of cmds) {
    if (c.type === "M") { if (atual.length) fechar(); x = c.x; y = c.y; atual.push([x, y]); }
    else if (c.type === "L") { x = c.x; y = c.y; atual.push([x, y]); }
    else if (c.type === "Q") {
      const comp = Math.hypot(c.x1 - x, c.y1 - y) + Math.hypot(c.x - c.x1, c.y - c.y1), k = passos(comp);
      for (let i = 1; i <= k; i++) {
        const t = i / k, u = 1 - t;
        atual.push([u * u * x + 2 * u * t * c.x1 + t * t * c.x, u * u * y + 2 * u * t * c.y1 + t * t * c.y]);
      }
      x = c.x; y = c.y;
    } else if (c.type === "C") {
      const comp = Math.hypot(c.x1 - x, c.y1 - y) + Math.hypot(c.x2 - c.x1, c.y2 - c.y1) + Math.hypot(c.x - c.x2, c.y - c.y2), k = passos(comp);
      for (let i = 1; i <= k; i++) {
        const t = i / k, u = 1 - t;
        atual.push([u * u * u * x + 3 * u * u * t * c.x1 + 3 * u * t * t * c.x2 + t * t * t * c.x,
          u * u * u * y + 3 * u * u * t * c.y1 + 3 * u * t * t * c.y2 + t * t * t * c.y]);
      }
      x = c.x; y = c.y;
    } else if (c.type === "Z") fechar();
  }
  if (atual.length) fechar();
  return out;
}
