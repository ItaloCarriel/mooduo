// Personalizador 3D: o motor rodando num Web Worker (etapa E3).
// A tela (static/editor.js) cria este worker como módulo, manda {tipo: "iniciar"} e depois {tipo: "gerar", ...}.
// O editor encerra o worker (terminate) se uma geração passar do tempo-limite (parecer A5) e cria outro.
// E4a: {tipo: "exportar", id, formato, titulo, receita, valores, bloqueados} gera de novo na qualidade final e devolve o arquivo.
// Mensagens que saem: {tipo: "pronto", ms, etapas, recursos, origem} | {tipo: "resultado", id, ok, erros, partes, resumo, valores, ms}
//   | {tipo: "exportado", id, ok, erros, arquivo: {nome, mime, dados}, resumo, partes, ms_geracao, ms_exportacao} | {tipo: "falha", id, mensagem}
import Module from "./vendor/manifold.js";
import * as opentype from "./vendor/opentype.min.mjs";
import { criarMotor } from "./interpretador.js";
import { exportar as exportarArquivo, sha256 } from "./exportar.js";

let manifold = null, esquema = null, limitesEmpresa = null, disponiveis = [];
const fontes = {};

async function iniciar(msg) {
  const t0 = performance.now();
  disponiveis = msg.fontes || [];
  const etapas = {};
  const marca = (nome) => { etapas[nome] = Math.round(performance.now() - t0); };
  // A8: wasm, esquema e as fontes da primeira geração baixam ao mesmo tempo (antes, as fontes esperavam o 1º "gerar")
  const pWasm = Module().then((m) => { m.setup(); marca("wasm_pronto_ms"); return m; });
  const pEsquema = fetch(new URL("./esquema_v1.json", import.meta.url)).then((r) => r.json())
    .then((esq) => { esquema = esq; marca("esquema_ms"); return esq; });
  const pFontes = pEsquema.then(() => Promise.all(fontesUsadas(msg.receita || {}, msg.valores || {}).map(carregarFonte)))
    .then(() => marca("fontes_ms"));
  const [m] = await Promise.all([pWasm, pEsquema, pFontes]);
  manifold = m;
  // D26: o limite de caixa da empresa (se houver) baixa o efetivo na geração e, portanto, na exportação
  limitesEmpresa = msg.limitesEmpresa || null;
  // tempos dos arquivos que o worker baixou (para decompor a primeira prévia; relativos ao t0 deste "iniciar")
  const recursos = performance.getEntriesByType("resource").map((e) => ({ nome: e.name.split("/").pop(),
    inicio_ms: Math.round(e.startTime - t0), fim_ms: Math.round(e.responseEnd - t0), bytes: e.transferSize || e.encodedBodySize || 0 }));
  postMessage({ tipo: "pronto", ms: performance.now() - t0, etapas, recursos, origem: performance.timeOrigin + t0 });
}

// Fontes que a geração vai usar: as dos campos "fonte", as escritas na receita e a padrão do esquema.
function fontesUsadas(receita, valores) {
  const ids = new Set([esquema.fonte_padrao]);
  for (const p of receita.parametros || []) if (p.tipo === "fonte" && typeof valores[p.chave] === "string") ids.add(valores[p.chave]);
  (function andar(o) {
    if (Array.isArray(o)) o.forEach(andar);
    else if (o && typeof o === "object") for (const [k, v] of Object.entries(o)) {
      if (k === "fonte" && typeof v === "string" && !v.startsWith("$")) ids.add(v); else andar(v);
    }
  })(receita.partes || []);
  return [...ids].filter((id) => disponiveis.includes(id) && !fontes[id]);
}

async function carregarFonte(id) {
  const r = await fetch(new URL("./fontes/" + encodeURIComponent(id) + ".ttf", import.meta.url));
  if (!r.ok) return;
  fontes[id] = opentype.parse(await r.arrayBuffer());
}

async function gerar(msg) {
  const t0 = performance.now();
  await Promise.all(fontesUsadas(msg.receita, msg.valores || {}).map(carregarFonte));
  const t1 = performance.now();
  const bloqueados = msg.bloqueados || [];
  const motor = criarMotor({ manifold, esquema, fontes, ativos: msg.ativos || {}, limitesEmpresa });
  const r = motor.gerar(msg.receita, msg.valores || {}, { liberado: bloqueados.length ? (c) => !bloqueados.includes(c) : null });
  const ms = performance.now() - t1; // A8: só o motor; baixar fonte numa rede lenta não conta para a regra dos 1,5 s
  const partes = (r.partes || []).map((p) => ({ id: p.id, nome: p.nome, cor: p.cor, numProp: p.numProp, ntri: p.ntri, volume: p.volume,
    caixa: p.caixa, vertices: p.vertices, triangulos: p.triangulos }));
  const transferir = [];
  for (const p of partes) transferir.push(p.vertices.buffer, p.triangulos.buffer);
  postMessage({ tipo: "resultado", id: msg.id, ok: r.ok, erros: r.erros, partes, resumo: r.resumo, valores: r.valores, ms, ms_fontes: t1 - t0 }, transferir);
}

// E4a: a exportação sempre gera de novo com os valores pedidos (nunca reaproveita a prévia) e só escreve o arquivo
// se a geração passar em todos os limites (triângulos, caixa efetiva D26, partes): o mesmo motor da prévia.
async function exportar(msg) {
  const t0 = performance.now();
  await Promise.all(fontesUsadas(msg.receita, msg.valores || {}).map(carregarFonte));
  const bloqueados = msg.bloqueados || [];
  const motor = criarMotor({ manifold, esquema, fontes, ativos: msg.ativos || {}, limitesEmpresa });
  const r = motor.gerar(msg.receita, msg.valores || {}, { liberado: bloqueados.length ? (c) => !bloqueados.includes(c) : null });
  if (!r.ok) { postMessage({ tipo: "exportado", id: msg.id, ok: false, erros: r.erros }); return; }
  const t1 = performance.now();
  const arq = await exportarArquivo(msg.formato, r.partes, { titulo: msg.titulo, medidas: r.resumo.medidas_mm });
  const t2 = performance.now();
  const hash = await sha256(arq.dados);
  const dados = arq.dados.byteOffset === 0 && arq.dados.byteLength === arq.dados.buffer.byteLength ? arq.dados.buffer : arq.dados.slice().buffer;
  postMessage({ tipo: "exportado", id: msg.id, ok: true, erros: [], arquivo: { nome: arq.nome, mime: arq.mime, dados, bytes: dados.byteLength, sha256: hash },
    resumo: r.resumo, partes: r.partes.length, valores: r.valores, ms_geracao: t1 - t0, ms_exportacao: t2 - t1 }, [dados]);
}

self.onmessage = async (ev) => {
  const msg = ev.data || {};
  try {
    if (msg.tipo === "iniciar") await iniciar(msg);
    else if (msg.tipo === "gerar") await gerar(msg);
    else if (msg.tipo === "exportar") await exportar(msg);
  } catch (ex) {
    postMessage({ tipo: "falha", id: msg.id, mensagem: String((ex && ex.message) || ex).slice(0, 300) });
  }
};
