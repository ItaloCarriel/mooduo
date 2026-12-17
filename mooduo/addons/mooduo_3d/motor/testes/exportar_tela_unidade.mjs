// Teste de unidade do static/exportar.js (A7 e A10 do #361), sem navegador: DOM mínimo, worker falso e fetch falso.
// Uso: node exportar_tela_unidade.mjs → {"ok": true|false, "cenarios": {...}}. Cada cenário roda num processo próprio.
// Cobre: estouro da geração inicial (o worker novo não gera sozinho; "Tentar de novo" exporta), exportação que passa
// do tempo (sem nova geração automática) e registro que falha (uma nova tentativa automática e "Registrar de novo").
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const TELA = path.join(AQUI, "..", "..", "static", "exportar.js");
const espera = (ms) => new Promise((r) => setTimeout(r, ms));

function el(id) {
  const ouvintes = {};
  return {
    id, hidden: false, disabled: false, textContent: "", innerHTML: "", checked: false, value: "",
    addEventListener(t, fn) { (ouvintes[t] ||= []).push(fn); },
    disparar(t, ev) { (ouvintes[t] || []).forEach((fn) => fn(ev)); },
    querySelector() { return { textContent: "" }; },
    appendChild() {}, click() {}, remove() {},
  };
}

function montar({ responder, fetchFalso }) {
  const D = { receita: { parametros: [] }, valores: { nome: "Ana" }, bloqueados: [], fontes: [], motor: "/motor/", limites_empresa: null,
    tempo_limite_ms: 80, caixa_mm: [250, 250, 250], projeto: { nome: "Placa" }, modelo: { nome: "Placa" },
    urls: { editor: "/ed", registrar: "/reg", catalogo: "/3d" } };
  const ids = { "m3d-dados": Object.assign(el("dados"), { textContent: JSON.stringify(D) }) };
  const estado = ids["m3d-estado"] = el("m3d-estado");
  // botões que a tela desenha em estado.innerHTML: devolve um alvo com o data-acao pedido
  estado.querySelector = (s) => {
    const m = /data-acao="([a-z-]+)"/.exec(s);
    if (m) return estado.innerHTML.includes('data-acao="' + m[1] + '"') ? { dataset: { acao: m[1] }, disabled: false, remove() {}, textContent: "" } : null;
    if (s === "[data-aviso]") return estado._aviso ||= { textContent: "" };
    return null;
  };
  const clicar = (acao) => { const alvo = estado.querySelector('[data-acao="' + acao + '"]'); if (!alvo) return false; estado.disparar("click", { target: { closest: () => alvo } }); return true; };
  const radios = { "3mf": Object.assign(el("r3mf"), { value: "3mf", checked: true }) };
  const documento = {
    getElementById: (id) => (ids[id] ||= el(id)),
    querySelector: (s) => (s.includes(":checked") && s.includes('"formato"') ? radios["3mf"] : null),
    querySelectorAll: () => [],
    createElement: () => el("a"),
    body: el("body"),
  };
  const workers = [], gerados = [], exportados = [];
  class WorkerFalso {
    constructor() { this.msgs = []; this.terminado = false; workers.push(this); }
    postMessage(m) {
      this.msgs.push(m);
      if (m.tipo === "gerar") gerados.push(m);
      if (m.tipo === "exportar") exportados.push(m);
      setTimeout(() => { if (!this.terminado) { const r = responder(m, this); if (r) this.onmessage({ data: r }); } }, 2);
    }
    terminate() { this.terminado = true; }
  }
  const def = (k, v) => Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
  def("document", documento);
  def("Worker", WorkerFalso);
  def("WebAssembly", {});
  def("fetch", fetchFalso || (async () => ({ status: 200, json: async () => ({ ok: true, estado_rotulo: "Baixado" }) })));
  URL.createObjectURL = () => "blob:x"; URL.revokeObjectURL = () => {};
  return { ids, estado, workers, gerados, exportados, clicar, D };
}
const pronto = { tipo: "pronto", ms: 1, etapas: {}, recursos: [] };
const parte = { id: "base", nome: "Base", cor: "#FFFFFF", vertices: new Float32Array(9), numProp: 3, triangulos: new Uint32Array(3) };
const resultado = (m) => ({ tipo: "resultado", id: m.id, ok: true, erros: [], partes: [parte], resumo: { medidas_mm: [60, 20, 4], triangulos: 1 }, ms: 1 });
const exportado = (m) => ({ tipo: "exportado", id: m.id, ok: true, erros: [], partes: 1, resumo: { medidas_mm: [60, 20, 4], triangulos: 1 },
  arquivo: { nome: "placa.3mf", mime: "model/3mf", dados: new Uint8Array(10), bytes: 10, sha256: "0".repeat(64) }, ms_geracao: 1, ms_exportacao: 1 });
const carregar = () => import(pathToFileURL(TELA).href + "?t=" + Date.now());

const CENARIOS = {
  // A7: a geração inicial trava. Depois do tempo-limite: worker novo, nenhuma geração sozinha, "Tentar de novo" exporta.
  async estouro_inicial() {
    const t = montar({ responder: (m) => (m.tipo === "iniciar" ? pronto : m.tipo === "exportar" ? exportado(m) : null) });
    await carregar(); await espera(400);
    const r = { gerados: t.gerados.length, workers: t.workers.length, primeiro_encerrado: t.workers[0].terminado,
      interrompida: /interrompida/.test(t.estado.innerHTML), tentar: /Tentar de novo/.test(t.estado.innerHTML) };
    r.clicou = t.clicar("baixar"); await espera(100);
    r.exportados = t.exportados.length; r.pronto_depois = /Arquivo pronto/.test(t.estado.innerHTML);
    r.ok = r.gerados === 1 && r.workers === 2 && r.primeiro_encerrado && r.interrompida && r.tentar && r.clicou && r.exportados === 1 && r.pronto_depois;
    return r;
  },
  // A7: a exportação passa do tempo; o worker novo fica pronto mas não gera nem exporta sozinho, e o erro continua na tela.
  async estouro_exportacao() {
    const t = montar({ responder: (m) => (m.tipo === "iniciar" ? pronto : m.tipo === "gerar" ? resultado(m) : null) });
    await carregar(); await espera(50);
    t.clicar("baixar"); await espera(400);
    const r = { gerados: t.gerados.length, exportados: t.exportados.length, workers: t.workers.length,
      erro_na_tela: /interrompida/.test(t.estado.innerHTML), sem_pronto: !/Pronto para baixar/.test(t.estado.innerHTML) };
    r.ok = r.gerados === 1 && r.exportados === 1 && r.workers === 2 && r.erro_na_tela && r.sem_pronto;
    return r;
  },
  // A10: o registro falha duas vezes (uma nova tentativa automática); "Registrar de novo" tenta e salva.
  async registro() {
    let chamadas = 0;
    const t = montar({ responder: (m) => (m.tipo === "iniciar" ? pronto : m.tipo === "gerar" ? resultado(m) : exportado(m)),
      fetchFalso: async () => { chamadas++; if (chamadas <= 2) throw new TypeError("Failed to fetch"); return { status: 200, json: async () => ({ ok: true, estado_rotulo: "Baixado" }) }; } });
    await carregar(); await espera(50);
    t.clicar("baixar"); await espera(2000);
    const r = { chamadas_auto: chamadas, botao: /Registrar de novo/.test(t.estado.innerHTML), aviso: /registro não foi salvo/.test(t.estado.innerHTML) };
    r.clicou = t.clicar("registrar"); await espera(50);
    r.chamadas = chamadas; r.situacao = t.ids["m3d-exp-situacao"].textContent;
    r.ok = r.chamadas_auto === 2 && r.botao && r.aviso && r.clicou && r.chamadas === 3 && r.situacao === "Baixado";
    return r;
  },
};

const nome = process.argv[2];
const errosSoltos = [];
process.on("unhandledRejection", (e) => errosSoltos.push(String((e && e.stack) || e).slice(0, 400)));
if (nome) {
  const r = await CENARIOS[nome]().catch((e) => ({ ok: false, erro: String((e && e.stack) || e).slice(0, 800) }));
  if (errosSoltos.length) { r.ok = false; r.erros_soltos = errosSoltos; }
  process.stdout.write(JSON.stringify(r));
  process.exit(0);
}
const cenarios = {};
for (const n of Object.keys(CENARIOS)) {
  try { cenarios[n] = JSON.parse(execFileSync(process.execPath, [fileURLToPath(import.meta.url), n], { encoding: "utf8", timeout: 30000 })); }
  catch (e) { cenarios[n] = { ok: false, erro: String(e).slice(0, 500) }; }
}
console.log(JSON.stringify({ ok: Object.values(cenarios).every((c) => c.ok), cenarios }));
