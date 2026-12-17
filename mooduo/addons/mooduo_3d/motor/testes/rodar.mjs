// Bateria do motor do Personalizador 3D (etapa E2), em Node:
//   node rodar.mjs                      -> expressões, receitas inválidas, limites, fuzz e testes de ouro (sai 1 se falhar)
//   node rodar.mjs --saida-fuzz ARQ     -> também grava os casos do fuzz com os códigos do JS (o pytest confere no Python)
//   node rodar.mjs --atualizar-ouro     -> regrava ouro.json (só quando a mudança no motor for intencional)
// Chamado por tests/test_mooduo_3d_receita.py. Nada sai da máquina.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import Module from "../vendor/manifold.js";
import * as opentype from "../vendor/opentype.min.mjs";
import * as X from "../expressoes.js";
import { validarReceita, normalizarValores } from "../receita.js";
import { criarMotor } from "../interpretador.js";
import { arred, malhaFechada } from "../malha.js";

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const MOTOR = path.join(AQUI, "..");
const ler = (p) => JSON.parse(fs.readFileSync(p, "utf8"));
const args = process.argv.slice(2);
const opc = (n) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : null; };

const esquema = ler(path.join(MOTOR, "esquema_v1.json"));
const falhas = [];
const contagem = {};
const conta = (k) => { contagem[k] = (contagem[k] || 0) + 1; };
const falha = (onde, msg) => falhas.push(onde + ": " + msg);

// ------------------------------------------------------------------ expressões
const bat = ler(path.join(AQUI, "expressoes_casos.json"));
for (const c of bat.casos) {
  conta("expressoes");
  try {
    const v = X.avaliar(c.expr, bat.valores);
    if (c.erro) falha("expressao " + JSON.stringify(c.expr), "esperava erro " + c.erro + ", veio " + v);
    else if (v !== c.valor) falha("expressao " + JSON.stringify(c.expr), "esperava " + c.valor + ", veio " + v);
  } catch (ex) {
    if (!(ex instanceof X.ErroExpressao)) falha("expressao " + JSON.stringify(c.expr), "exceção crua " + ex);
    else if (ex.codigo !== c.erro) falha("expressao " + JSON.stringify(c.expr), "esperava " + (c.erro || c.valor) + ", veio " + ex.codigo);
  }
}

// ------------------------------------------------------------------ receitas inválidas
const corpo = ler(path.join(AQUI, "receitas_invalidas.json"));
if (validarReceita(corpo.base, esquema).length) falha("base do corpo", "a base precisa ser válida");
const codigosInvalidas = {};
for (const c of corpo.casos) {
  conta("invalidas");
  const cods = validarReceita(c.receita, esquema).map((e) => e.codigo);
  codigosInvalidas[c.nome] = cods;
  if (!cods.includes(c.espera)) falha("inválida '" + c.nome + "'", "esperava " + c.espera + ", veio " + JSON.stringify(cods));
}

// ------------------------------------------------------------------ motor
const manifold = await Module();
manifold.setup();
const buf = fs.readFileSync(path.join(MOTOR, "fontes", "Inter-Bold.ttf"));
const fonte = opentype.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength));
const ativos = {
  logo_teste: { contornos: [[[0, 0], [10, 0], [10, 10], [0, 10]], [[3, 3], [7, 3], [7, 7], [3, 7]]] },
  tetra: { malha: { vertices: [0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1], triangulos: [0, 2, 1, 0, 1, 3, 0, 3, 2, 1, 2, 3] } },
};
const motor = criarMotor({ manifold, esquema, fontes: { "Inter-Bold": fonte }, ativos });
const motorSemFonte = criarMotor({ manifold, esquema, fontes: {}, ativos });

const exemplos = {};
for (const f of fs.readdirSync(path.join(MOTOR, "..", "receitas_exemplo")).sort()) exemplos[f.replace(".json", "")] = ler(path.join(MOTOR, "..", "receitas_exemplo", f));
exemplos.todas_operacoes = ler(path.join(AQUI, "receita_todas_operacoes.json"));
const copia = (o) => JSON.parse(JSON.stringify(o));

// Testes de ouro: hash, volume, caixa e triângulos, e cada parte é malha fechada e orientada.
const casosOuro = [
  ["placa_nome", {}], ["placa_nome", { nome: "Mooduo", largura: 90 }],
  ["chaveiro_nome", {}], ["chaveiro_nome", { argola: false }],
  ["enfeite_natal", {}], ["enfeite_natal", { pontas: 7, tamanho: 100 }],
  ["medalhao_texto", {}], ["medalhao_texto", { texto: "1º Lugar" }],
  ["tag_pet", {}], ["tag_pet", { formato: "poligono_regular" }],
  ["todas_operacoes", {}], ["todas_operacoes", { logo: "logo_teste", rotulo: "Ação" }],
];
const ouro = {};
for (const [nome, valores] of casosOuro) {
  conta("ouro");
  const chave = nome + " " + JSON.stringify(valores);
  const r = motor.gerar(exemplos[nome], valores);
  if (!r.ok) { falha("ouro " + chave, "não gerou: " + JSON.stringify(r.erros)); continue; }
  for (const p of r.partes) {
    if (!malhaFechada(p.vertices, p.triangulos)) falha("ouro " + chave, "parte " + p.id + " não é malha fechada");
  }
  const r2 = motor.gerar(exemplos[nome], valores);
  if (r2.resumo.hash !== r.resumo.hash) falha("ouro " + chave, "hash muda entre duas gerações");
  ouro[chave] = { hash: r.resumo.hash, triangulos: r.resumo.triangulos, volume_mm3: arred(r.resumo.volume_mm3, 2),
    medidas_mm: r.resumo.medidas_mm.map((v) => arred(v, 3)), partes: r.partes.map((p) => p.id + ":" + p.cor) };
}
const arqOuro = path.join(AQUI, "ouro.json");
if (args.includes("--atualizar-ouro")) {
  fs.writeFileSync(arqOuro, JSON.stringify({ _doc: "Valores de ouro do motor " + esquema.motor_versao + " (node rodar.mjs --atualizar-ouro).", motor_versao: esquema.motor_versao, casos: ouro }, null, 1) + "\n");
} else {
  const esperado = ler(arqOuro);
  if (esperado.motor_versao !== esquema.motor_versao) falha("ouro", "ouro.json é de outra versão do motor");
  for (const [k, v] of Object.entries(ouro)) {
    const e = esperado.casos[k];
    if (!e) { falha("ouro " + k, "sem valor de ouro"); continue; }
    if (e.hash !== v.hash) falha("ouro " + k, "hash " + v.hash + " (ouro " + e.hash + ")");
    if (e.triangulos !== v.triangulos) falha("ouro " + k, "triângulos " + v.triangulos + " (ouro " + e.triangulos + ")");
    if (Math.abs(e.volume_mm3 - v.volume_mm3) > 0.05) falha("ouro " + k, "volume " + v.volume_mm3 + " (ouro " + e.volume_mm3 + ")");
    if (e.medidas_mm.some((m, i) => Math.abs(m - v.medidas_mm[i]) > 0.001)) falha("ouro " + k, "caixa " + v.medidas_mm + " (ouro " + e.medidas_mm + ")");
  }
}

// Limites recusados no motor (os de valor também no Python: tests/test_mooduo_3d_receita.py)
function esperaErro(nome, r, codigo) {
  conta("limites");
  const cods = (r.erros || []).map((e) => e.codigo);
  if (r.ok || !cods.includes(codigo)) falha("limite '" + nome + "'", "esperava " + codigo + ", veio ok=" + r.ok + " " + JSON.stringify(cods));
}
{
  const placaCaixa = copia(exemplos.placa_nome); placaCaixa.limites.caixa_max_mm = [50, 50, 50];
  esperaErro("caixa máxima", motor.gerar(placaCaixa, {}), "caixa_grande_demais");
  const placaTri = copia(exemplos.placa_nome); placaTri.limites.triangulos_max = 500;
  esperaErro("triângulos máximos", motor.gerar(placaTri, {}), "triangulos_demais");
  esperaErro("valor acima do máximo", motor.gerar(exemplos.placa_nome, { largura: 200 }), "valor_fora_do_limite");
  esperaErro("texto acima do tamanho", motor.gerar(exemplos.placa_nome, { nome: "x".repeat(17) }), "texto_longo_demais");
  esperaErro("texto que não cabe", motor.gerar(exemplos.chaveiro_nome, { nome: "MMMMMMMMMMMM", comprimento: 35 }), "texto_nao_cabe");
  esperaErro("letra sem desenho", motor.gerar(exemplos.placa_nome, { nome: "Ana 😀" }), "letra_sem_desenho");
  esperaErro("fonte não carregada", motorSemFonte.gerar(exemplos.tag_pet, {}), "fonte_indisponivel");
  const estrela = copia(exemplos.enfeite_natal); estrela.partes[0].forma.diametro_interno = "$tamanho * 1.2";
  esperaErro("medida incoerente", motor.gerar(estrela, {}), "medida_incoerente");
  const obrig = copia(exemplos.todas_operacoes); obrig.parametros[2].obrigatorio = true;
  esperaErro("imagem obrigatória ausente", motor.gerar(obrig, {}), "imagem_ausente");
  esperaErro("receita inválida não gera", motor.gerar(corpo.casos[0].receita, {}), "receita_invalida");
  const malhaRuim = copia(exemplos.todas_operacoes);
  const motorMalhaRuim = criarMotor({ manifold, esquema, fontes: { "Inter-Bold": fonte }, ativos: { tetra: { malha: { vertices: [0, 0, 0, 1, 0, 0, 0, 1, 0], triangulos: [0, 1, 2] } } } });
  esperaErro("malha pronta aberta", motorMalhaRuim.gerar(malhaRuim, {}), "malha_base_invalida");
  // D21: campo com plano bloqueado sai com o padrão
  conta("limites");
  const bloq = motor.gerar(exemplos.placa_nome, { cor_texto: "#000000" }, { liberado: () => false });
  const livre = motor.gerar(exemplos.placa_nome, { cor_texto: "#000000" });
  if (!bloq.ok || bloq.valores.cor_texto !== "#C62828" || livre.valores.cor_texto !== "#000000") falha("plano bloqueado", "valor não voltou ao padrão");
  // D15/A2: 4 partes exportáveis e 8 no total (auxiliares só no total); gancho limitesEmpresa (D26: só com a empresa a caixa passa de 250, até 350)
  const cinco = copia(exemplos.placa_nome);
  cinco.partes = [0, 1, 2, 3, 4].map((i) => ({ id: "p" + i, cor: "#FFFFFF", forma: { tipo: "caixa", largura: 5, profundidade: 5, altura: 2 }, operacoes: [{ op: "mover", x: i * 10 }] }));
  conta("limites");
  if (!validarReceita(cinco, esquema).some((e) => e.codigo === "limite_excedido" && e.valores.campo === "partes_exportaveis")) falha("partes_exportaveis_max", "5 partes exportáveis deviam ser recusadas");
  const cx5 = { tipo: "caixa", largura: 5, profundidade: 5, altura: 2 };
  const exp4 = [0, 1, 2, 3].map((i) => ({ id: "p" + i, cor: "#FFFFFF", forma: cx5 }));
  const aux5 = [0, 1, 2, 3, 4].map((i) => ({ id: "a" + i, auxiliar: true, forma: cx5 }));
  const lim = (partes) => validarReceita({ ...copia(exemplos.placa_nome), partes }, esquema).filter((e) => e.codigo === "limite_excedido").map((e) => e.valores.campo).join(",");
  conta("limites");
  if (lim([...exp4, ...aux5.slice(0, 4)]) !== "") falha("partes 4+4", "4 exportáveis + 4 auxiliares devia passar: " + lim([...exp4, ...aux5.slice(0, 4)]));
  conta("limites");
  if (lim([...exp4, ...aux5]) !== "partes") falha("partes 9", "9 no total devia dar só limite de partes: " + lim([...exp4, ...aux5]));
  const grande = copia(exemplos.placa_nome); grande.limites.caixa_max_mm = [300, 300, 300];
  conta("limites");
  if (!validarReceita(grande, esquema).some((e) => e.codigo === "limite_acima_do_teto")) falha("caixa 300 sem empresa", "devia recusar (teto 250)");
  conta("limites");
  if (validarReceita(grande, esquema, { limitesEmpresa: { caixa_max_mm: [350, 350, 350] } }).length) falha("caixa 300 com empresa 350", "devia aceitar");
  conta("limites");
  const g400 = copia(exemplos.placa_nome); g400.limites.caixa_max_mm = [349, 349, 360];
  conta("limites");
  if (!validarReceita(g400, esquema, { limitesEmpresa: { caixa_max_mm: [400, 400, 400] } }).some((e) => e.codigo === "limite_acima_do_teto")) falha("teto 350", "empresa não passa de 350");
  conta("limites");
  if (validarReceita(grande, esquema, { limitesEmpresa: { caixa_max_mm: [280, 280, 280] } }).length) falha("empresa 280", "o limite da empresa menor não invalida a receita (A1)");
  const motorEmpresa = criarMotor({ manifold, esquema, fontes: { "Inter-Bold": fonte }, ativos, limitesEmpresa: { caixa_max_mm: [40, 40, 40] } });
  const semLimite = copia(exemplos.placa_nome); delete semLimite.limites;
  esperaErro("caixa da empresa menor", motorEmpresa.gerar(semLimite, {}), "caixa_grande_demais");
  const comLimite = copia(exemplos.placa_nome); comLimite.limites.caixa_max_mm = [300, 300, 300];
  esperaErro("receita 300 com empresa 40: gera com o menor", motorEmpresa.gerar(comLimite, {}), "caixa_grande_demais");
  // relevo em esfera: recusado com código próprio (parecer A3)
  const bola = copia(exemplos.medalhao_texto);
  bola.partes = [{ id: "bola", cor: "#FFFFFF", forma: { tipo: "esfera", diametro: 30 }, operacoes: [{ op: "relevo_texto", texto: "Oi", tamanho: 6, altura: 1 }] }];
  esperaErro("relevo em esfera", motor.gerar(bola, {}), "relevo_sem_face_plana");
  // as 8 fontes OFL embutidas desenham o português
  for (const arq of fs.readdirSync(path.join(MOTOR, "fontes")).filter((n) => n.endsWith(".ttf"))) {
    conta("fontes");
    const b = fs.readFileSync(path.join(MOTOR, "fontes", arq));
    const f = opentype.parse(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
    const faltam = [..."ÁÉÍÓÚÂÊÔÃÕÇáéíóúâêôãõçàÀ Ação 0123456789"].filter((ch) => ch !== " " && f.charToGlyphIndex(ch) === 0);
    if (faltam.length) falha("fonte " + arq, "sem desenho para " + faltam.join(""));
    const id = arq.replace(/\.ttf$/, "");
    const m = criarMotor({ manifold, esquema, fontes: { [id]: f }, ativos });
    const placa = copia(exemplos.placa_nome); placa.parametros[1].opcoes = [id]; placa.parametros[1].padrao = id;
    const r = m.gerar(placa, { nome: "Ação" });
    if (!r.ok) falha("fonte " + arq, "não gerou: " + JSON.stringify(r.erros.map((e) => e.codigo)));
  }
  // texto_escala_min vem do esquema
  const esqApertado = copia(esquema); esqApertado.limites.texto_escala_min = 0.99;
  const motorApertado = criarMotor({ manifold, esquema: esqApertado, fontes: { "Inter-Bold": fonte }, ativos });
  const placaApertada = copia(exemplos.placa_nome); placaApertada.partes[1].forma.tamanho = 30;
  esperaErro("escala mínima do esquema", motorApertado.gerar(placaApertada, {}), "texto_nao_cabe");
  const nv = normalizarValores(exemplos.placa_nome, { largura: "60" });
  conta("limites");
  if (!nv.erros.length || nv.valores.largura !== 60) falha("valor em texto", "largura em texto devia ser recusada");
}

// ------------------------------------------------------------------ fuzz (semente fixa: o pytest repete no Python)
function prng(semente) {
  let a = semente >>> 0;
  return () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const rnd = prng(Number(opc("--semente") || 20261215));
const escolher = (l) => l[Math.floor(rnd() * l.length)];
const LIXO = [null, true, false, -1, 0, 0.5, 7, 1e9, -250, 251, "", " ", "$x", "$largura", "$nome", "$cor", "abc", "#GGGGGG", "#00FF00", "1/0",
  "((1)", "$largura * 2", "min(1)", "x".repeat(70), [], [1], {}, { tipo: "esfera", diametro: 5 }, "mover", "texto", "caixa", "pro", "Pro Plus"];
function caminhos(o, pre = []) {
  const out = [pre];
  if (Array.isArray(o)) o.forEach((v, i) => out.push(...caminhos(v, pre.concat(i))));
  else if (o && typeof o === "object") for (const k of Object.keys(o)) out.push(...caminhos(o[k], pre.concat(k)));
  return out;
}
function mutar(r) {
  const cs = caminhos(r).filter((c) => c.length);
  if (!cs.length) return r;
  const c = escolher(cs), pai = c.slice(0, -1).reduce((o, k) => o[k], r), k = c[c.length - 1];
  const tipo = Math.floor(rnd() * 5);
  if (tipo === 0) { if (Array.isArray(pai)) pai.splice(k, 1); else delete pai[k]; }
  else if (tipo === 1) pai[k] = copia(escolher(LIXO)) ?? null;
  else if (tipo === 2 && Array.isArray(pai)) pai.push(copia(pai[k]));
  else if (tipo === 3 && !Array.isArray(pai)) { pai[escolher(["extra", "se", "op", "tipo", "chave", "plano", "padrao", "min"])] = copia(escolher(LIXO)); }
  else pai[k] = typeof pai[k] === "number" ? pai[k] * escolher([-1, 10, 0.001]) : copia(escolher(LIXO));
  return r;
}
const N = Number(opc("--fuzz") || 400);
const casosFuzz = [];
const nomesEx = Object.keys(exemplos);
for (let i = 0; i < N; i++) {
  conta("fuzz");
  let r = copia(exemplos[escolher(nomesEx)]);
  const m = 1 + Math.floor(rnd() * 4);
  for (let j = 0; j < m; j++) r = mutar(r);
  let errs;
  try { errs = validarReceita(r, esquema); } catch (ex) { falha("fuzz " + i, "validador lançou " + ex); continue; }
  for (const e of errs) {
    if (!e || typeof e.codigo !== "string" || !("chave" in e) || !("parte" in e) || !("operacao" in e) || typeof e.mensagem !== "string" || typeof e.valores !== "object")
      falha("fuzz " + i, "erro fora do formato " + JSON.stringify(e));
  }
  if (!errs.length) {
    conta("fuzz_valida");
    try { const g = motor.gerar(r, {}); if (!g.ok) conta("fuzz_recusada_no_motor"); } catch (ex) { falha("fuzz " + i, "motor lançou " + ex); }
  }
  casosFuzz.push({ receita: r, codigos: errs.map((e) => e.codigo) });
}
if (opc("--saida-fuzz")) fs.writeFileSync(opc("--saida-fuzz"), JSON.stringify({ casos: casosFuzz, invalidas: codigosInvalidas }));

console.log(JSON.stringify({ ok: falhas.length === 0, contagem, falhas: falhas.slice(0, 50) }));
process.exit(falhas.length ? 1 : 0);
