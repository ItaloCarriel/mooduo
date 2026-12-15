// Teste de unidade do static/editor.js (parecer A9), sem navegador: DOM mínimo de mentira, worker falso e fetch falso.
// Uso: node editor_unidade.mjs  → imprime {"ok": true|false, "cenarios": {...}}. Cada cenário roda num processo próprio.
// Cobre: B1 (estouro de tempo não repete a geração sozinho), regra "1,5 s duas vezes → botão" (A8 mede só o motor),
// A8 (o worker recebe receita e valores no "iniciar"), A7 (falha de rede no Salvar) e A14 (Restaurar padrão e variante).
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const EDITOR = path.join(AQUI, "..", "..", "static", "editor.js");
const PLACA = JSON.parse(fs.readFileSync(path.join(AQUI, "..", "..", "receitas_exemplo", "placa_nome.json"), "utf8"));
const espera = (ms) => new Promise((r) => setTimeout(r, ms));

// Elemento de mentira: guarda o que a tela grava, registra ouvintes e devolve outro elemento para o resto.
function el(nome, inicial = {}) {
  const store = { ...inicial }, ouvintes = {};
  const p = new Proxy(function () {}, {
    get(_t, k) {
      if (k in store) return store[k];
      if (k === "addEventListener") return (tipo, fn) => { (ouvintes[tipo] ||= []).push(fn); };
      if (k === "disparar") return (tipo, ev = {}) => (ouvintes[tipo] || []).forEach((fn) => fn({ target: p, preventDefault() {}, ...ev }));
      if (k === "append") return (...filhos) => { store.filhos = filhos; };
      if (k === "querySelectorAll") return () => [];
      if (k === Symbol.iterator) return function* () {};
      if (k === Symbol.toPrimitive) return () => "";
      if (k === "then" || k === "toJSON") return undefined;
      const s = el(nome + "." + String(k)); store[k] = s; return s;
    },
    set(_t, k, v) { store[k] = v; return true; },
    apply() { return el(nome + "()"); },
  });
  return p;
}

function montar({ responder, fetchFalso, online = true }) {
  const D = {
    receita: PLACA, valores: {}, padroes: {}, fontes: ["Inter-Bold"], motor: "/motor/",
    estatico: "data:text/javascript,export async function criarVisor(){return null}//",
    tempo_limite_ms: 60, limite_auto_ms: 1500, geracao: "auto", bloqueados: [], projeto: null, modelo: { id: "m1" },
    ajustes: [], casa: null, variante_id: "v1",
    variantes: [{ id: "v1", nome: "Pequena", valores: { largura: 60 }, padrao: false }, { id: "v2", nome: "Grande", valores: { largura: 90 }, padrao: true }],
    urls: { criar: "/3d/projetos", projeto: "/3d/projetos/", presets: "/p", excluir_preset: "/e/" },
  };
  const ids = {}, sels = {};
  for (const p of PLACA.parametros) if (p.tipo === "numero" || p.tipo === "inteiro") sels["#n-" + p.chave] = el("n-" + p.chave, { value: String(p.padrao) });
  ids["m3d-dados"] = el("dados", { textContent: JSON.stringify(D) });
  ids["f-variante"] = el("f-variante", { value: "v1" });
  ids["m3d-form"] = el("form", { querySelector: (s) => (sels[s] ||= el(s)) });
  const documento = {
    getElementById: (id) => (ids[id] ||= el("#" + id)),
    querySelector: (s) => (sels[s] ||= el(s)),
    querySelectorAll: () => [],
    createElement: (t) => el("<" + t + ">"),
    addEventListener() {},
  };
  const workers = [], gerados = [];
  class WorkerFalso {
    constructor(url) { this.url = url; this.msgs = []; this.terminado = false; workers.push(this); }
    postMessage(m) {
      this.msgs.push(m);
      if (m.tipo === "gerar") gerados.push(m);
      setTimeout(() => { if (!this.terminado) { const r = responder(m); if (r) this.onmessage({ data: r }); } }, 2);
    }
    terminate() { this.terminado = true; }
  }
  const def = (k, v) => Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
  def("document", documento);
  def("window", { addEventListener() {}, confirm: () => true });
  def("navigator", { onLine: online });
  def("history", { state: null, replaceState() {} });
  def("CSS", { escape: (s) => String(s) });
  def("getComputedStyle", () => ({ position: "static" }));
  def("Worker", WorkerFalso);
  def("fetch", fetchFalso || (async () => { throw new TypeError("sem fetch"); }));
  const statusTexto = () => { const f = ids["m3d-status"] && ids["m3d-status"].filhos; if (!f) return ""; const s = f[1]; return [s.textContent, s.innerHTML].find((x) => typeof x === "string" && x) || ""; };
  return { ids, workers, gerados, statusTexto, D };
}
const pronto = { tipo: "pronto", ms: 1, etapas: {}, recursos: [] };
const resultado = (m, ms) => ({ tipo: "resultado", id: m.id, ok: true, erros: [], valores: m.valores, ms, ms_fontes: 0,
  partes: [{ id: "base", nome: "Base", cor: "#FFFFFF", vertices: new Float32Array(0), triangulos: new Uint32Array(0) }],
  resumo: { medidas_mm: [60, 20, 4], triangulos: 100 } });
const carregar = () => import(pathToFileURL(EDITOR).href + "?t=" + Date.now());

const CENARIOS = {
  // B1: o worker trava em toda geração. Depois do estouro, o worker novo só libera o botão; nada gera sozinho.
  async estouro() {
    const t = montar({ responder: (m) => (m.tipo === "iniciar" ? pronto : null) });
    await carregar(); await espera(500);
    const btn = t.ids["m3d-gerar"];
    const r = { gerados_sozinho: t.gerados.length, workers: t.workers.length, primeiro_encerrado: t.workers[0].terminado,
      botao_visivel: btn.hidden === false, botao_livre: btn.disabled === false, status: t.statusTexto() };
    btn.disparar("click"); await espera(400);
    r.gerados_depois_do_clique = t.gerados.length; r.workers_depois = t.workers.length;
    r.ok = r.gerados_sozinho === 1 && r.workers === 2 && r.primeiro_encerrado && r.botao_visivel && r.botao_livre &&
      /interrompida/.test(r.status) && r.gerados_depois_do_clique === 2 && r.workers_depois === 3;
    return r;
  },
  // Regra do adendo 1.2: duas gerações automáticas acima de 1,5 s → modo botão; o "iniciar" leva receita e valores (A8).
  async lenta() {
    const t = montar({ responder: (m) => (m.tipo === "iniciar" ? pronto : resultado(m, 2000)) });
    await carregar(); await espera(50);
    const form = t.ids["m3d-form"];
    const digitar = async (v) => { form.disparar("input", { target: el("campo", { name: "nome", type: "text", inputMode: "text", value: v }) }); await espera(400); };
    await digitar("Bia"); await digitar("Bea");          // 2 gerações automáticas lentas (a 1ª, da abertura, não conta)
    const apos2 = t.gerados.length;
    await digitar("Bel");                                // já no modo botão: não gera sozinho
    const ini = t.workers[0].msgs[0];
    const r = { gerados: apos2, gerados_depois: t.gerados.length, botao_visivel: t.ids["m3d-gerar"].hidden === false,
      status: t.statusTexto(), iniciar_com_receita: !!(ini.receita && ini.valores) };
    r.ok = r.gerados === 3 && r.gerados_depois === 3 && r.botao_visivel && /lenta/.test(t.statusAntes || "") === false && r.iniciar_com_receita;
    return r;
  },
  // A7: o fetch falha (sem conexão): aparece a mensagem e o Salvar volta; navigator.onLine não bloqueia a tentativa.
  async rede() {
    let chamadas = 0;
    const t = montar({ responder: (m) => (m.tipo === "iniciar" ? pronto : resultado(m, 5)), online: false,
      fetchFalso: async () => { chamadas++; throw new TypeError("Failed to fetch"); } });
    await carregar(); await espera(50);
    t.ids["m3d-salvar"].disparar("click"); await espera(50);
    const r = { chamadas, status: t.statusTexto(), salvar_livre: t.ids["m3d-salvar"].disabled === false };
    r.ok = chamadas === 1 && /Sem conexão/.test(r.status) && r.salvar_livre;
    return r;
  },
  // A14: "Restaurar padrão" devolve o seletor de variante à variante padrão.
  async restaurar() {
    const t = montar({ responder: (m) => (m.tipo === "iniciar" ? pronto : resultado(m, 5)) });
    await carregar(); await espera(50);
    t.ids["m3d-restaurar"].disparar("click");
    const r = { variante: t.ids["f-variante"].value };
    r.ok = r.variante === "v2";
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
