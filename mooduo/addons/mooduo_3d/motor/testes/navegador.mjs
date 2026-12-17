// Casos de ouro e tempos do motor num navegador de verdade (mini-E0 da E3; parecer A4).
// Uso: sirva a pasta do addon mooduo_3d (ex.: python -m http.server) e abra /motor/testes/navegador.html.
// O resultado fica em window.__resultado e no <pre id="saida">. Os mesmos casos de rodar.mjs (Node).
import Module from "../vendor/manifold.js";
import * as opentype from "../vendor/opentype.min.mjs";
import { criarMotor } from "../interpretador.js";
import { malhaFechada, arred } from "../malha.js";

const jget = async (u) => (await fetch(u)).json();
const agora = () => performance.now();
const mediana = (l) => { const s = [...l].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };
const r2 = (x) => Math.round(x * 100) / 100;

const CASOS = [
  ["placa_nome", {}], ["placa_nome", { nome: "Mooduo", largura: 90 }],
  ["chaveiro_nome", {}], ["chaveiro_nome", { argola: false }],
  ["enfeite_natal", {}], ["enfeite_natal", { pontas: 7, tamanho: 100 }],
  ["medalhao_texto", {}], ["medalhao_texto", { texto: "1º Lugar" }],
  ["tag_pet", {}], ["tag_pet", { formato: "poligono_regular" }],
  ["todas_operacoes", {}], ["todas_operacoes", { logo: "logo_teste", rotulo: "Ação" }],
];

// Proxy da exportação: grava STL binário das partes (o exportador real, com OBJ e 3MF, é da E4).
function stlBinario(partes) {
  const ntri = partes.reduce((n, p) => n + p.triangulos.length / 3, 0);
  const buf = new ArrayBuffer(84 + 50 * ntri), dv = new DataView(buf);
  dv.setUint32(80, ntri, true);
  let o = 84;
  for (const p of partes) {
    const v = p.vertices, t = p.triangulos, np = p.numProp || 3;
    for (let i = 0; i < t.length; i += 3) {
      o += 12;
      for (let k = 0; k < 3; k++) { const b = t[i + k] * np; dv.setFloat32(o, v[b], true); dv.setFloat32(o + 4, v[b + 1], true); dv.setFloat32(o + 8, v[b + 2], true); o += 12; }
      o += 2;
    }
  }
  return buf.byteLength;
}

async function rodar() {
  const res = { navegador: navigator.userAgent, nucleos: navigator.hardwareConcurrency, falhas: [], ouro: {}, tempos: {} };
  let t0 = agora();
  const manifold = await Module(); manifold.setup();
  res.tempos.iniciar_manifold_ms = r2(agora() - t0);
  t0 = agora();
  const [esquema, ouro] = await Promise.all([jget("../esquema_v1.json"), jget("./ouro.json")]);
  const bytes = await (await fetch("../fontes/Inter-Bold.ttf")).arrayBuffer();
  const fonte = opentype.parse(bytes);
  res.tempos.carregar_esquema_e_fonte_ms = r2(agora() - t0);
  const ativos = {
    logo_teste: { contornos: [[[0, 0], [10, 0], [10, 10], [0, 10]], [[3, 3], [7, 3], [7, 7], [3, 7]]] },
    tetra: { malha: { vertices: [0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1], triangulos: [0, 2, 1, 0, 1, 3, 0, 3, 2, 1, 2, 3] } },
  };
  const motor = criarMotor({ manifold, esquema, fontes: { "Inter-Bold": fonte }, ativos });
  const ex = {};
  for (const n of ["placa_nome", "chaveiro_nome", "enfeite_natal", "medalhao_texto", "tag_pet"]) ex[n] = await jget("../../receitas_exemplo/" + n + ".json");
  ex.todas_operacoes = await jget("./receita_todas_operacoes.json");
  for (const [nome, valores] of CASOS) {
    const chave = nome + " " + JSON.stringify(valores);
    const tempos = [];
    let r = null;
    for (let i = 0; i < 5; i++) { const t = agora(); r = motor.gerar(ex[nome], valores); tempos.push(agora() - t); }
    if (!r.ok) { res.falhas.push(chave + ": não gerou " + JSON.stringify(r.erros.map((e) => e.codigo))); continue; }
    for (const p of r.partes) if (!malhaFechada(p.vertices, p.triangulos)) res.falhas.push(chave + ": parte " + p.id + " aberta");
    const e = ouro.casos[chave];
    const iguais = !!e && e.hash === r.resumo.hash && e.triangulos === r.resumo.triangulos &&
      Math.abs(e.volume_mm3 - arred(r.resumo.volume_mm3, 2)) <= 0.05;
    if (!iguais) res.falhas.push(chave + ": difere do ouro (hash " + r.resumo.hash + " / ouro " + (e && e.hash) + ")");
    const t = agora(); const nbytes = stlBinario(r.partes); const tStl = agora() - t;
    res.ouro[chave] = { igual: iguais, hash: r.resumo.hash, triangulos: r.resumo.triangulos, primeira_ms: r2(tempos[0]), mediana_ms: r2(mediana(tempos)), stl_ms: r2(tStl), stl_bytes: nbytes };
  }
  res.ok = !res.falhas.length;
  return res;
}

rodar().then((r) => { window.__resultado = r; document.getElementById("saida").textContent = JSON.stringify(r, null, 1); })
  .catch((ex) => { window.__resultado = { ok: false, erro: String(ex && ex.stack || ex) }; document.getElementById("saida").textContent = String(ex); });
