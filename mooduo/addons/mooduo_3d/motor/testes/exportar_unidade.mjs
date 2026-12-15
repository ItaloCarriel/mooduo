// Teste de unidade dos exportadores (etapa E4a), em Node: node exportar_unidade.mjs [--saida PASTA]
// Gera a placa de nome em 2 cores pelo motor, exporta 3MF, STL (junto e ZIP por parte) e OBJ e confere a estrutura de
// cada um: STL (tamanho, contagem, normais), OBJ (contagens, índices, grupos), 3MF (zip, [Content_Types], relações,
// modelo em mm, 2 cores, índices no intervalo, malha fechada por parte, montagem) e o limite de tamanho (D26).
// Chamado por tests/test_mooduo_3d_exportar.py. Com --saida grava os arquivos de exemplo na pasta. Sai 1 se falhar.

import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { fileURLToPath } from "node:url";
import Module from "../vendor/manifold.js";
import * as opentype from "../vendor/opentype.min.mjs";
import { criarMotor } from "../interpretador.js";
import { malhaFechada } from "../malha.js";
import * as E from "../exportar.js";

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const MOTOR = path.join(AQUI, "..");
const ler = (p) => JSON.parse(fs.readFileSync(p, "utf8"));
const args = process.argv.slice(2);
const saida = args.includes("--saida") ? args[args.indexOf("--saida") + 1] : null;
const falhas = [], contagem = {};
const conta = (k) => { contagem[k] = (contagem[k] || 0) + 1; };
const confere = (k, cond, msg) => { conta(k); if (!cond) falhas.push(k + ": " + msg); };

const esquema = ler(path.join(MOTOR, "esquema_v1.json"));
const receita = ler(path.join(MOTOR, "..", "receitas_exemplo", "placa_nome.json"));
const manifold = await Module(); manifold.setup();
const buf = fs.readFileSync(path.join(MOTOR, "fontes", "Inter-Bold.ttf"));
const fonte = opentype.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength));
const motor = criarMotor({ manifold, esquema, fontes: { "Inter-Bold": fonte }, ativos: {} });

// ------------------------------------------------------------------ leitor de ZIP (só o necessário para conferir)
function lerZip(u8) {
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  let fim = -1;
  for (let i = u8.length - 22; i >= 0; i--) if (dv.getUint32(i, true) === 0x06054b50) { fim = i; break; }
  if (fim < 0) throw new Error("sem fim de diretório central");
  const n = dv.getUint16(fim + 10, true); let o = dv.getUint32(fim + 16, true);
  const out = [];
  for (let k = 0; k < n; k++) {
    if (dv.getUint32(o, true) !== 0x02014b50) throw new Error("diretório central quebrado");
    const metodo = dv.getUint16(o + 10, true), crc = dv.getUint32(o + 16, true), comp = dv.getUint32(o + 20, true);
    const tam = dv.getUint32(o + 24, true), ln = dv.getUint16(o + 28, true), lx = dv.getUint16(o + 30, true), lc = dv.getUint16(o + 32, true);
    const loc = dv.getUint32(o + 42, true);
    const nome = new TextDecoder().decode(u8.subarray(o + 46, o + 46 + ln));
    if (dv.getUint32(loc, true) !== 0x04034b50) throw new Error("cabeçalho local quebrado: " + nome);
    const ini = loc + 30 + dv.getUint16(loc + 26, true) + dv.getUint16(loc + 28, true);
    const corpo = u8.subarray(ini, ini + comp);
    const dados = metodo === 8 ? new Uint8Array(zlib.inflateRawSync(corpo)) : metodo === 0 ? corpo : null;
    if (!dados) throw new Error("método " + metodo);
    out.push({ nome, metodo, dados, crcOk: E.crc32(dados) === crc && dados.length === tam });
    o += 46 + ln + lx + lc;
  }
  return out;
}
function conferirStl(k, u8, triEsperados) {
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const n = dv.getUint32(80, true);
  confere(k, n === triEsperados, "contagem " + n + " ≠ " + triEsperados);
  confere(k, u8.length === 84 + 50 * n, "tamanho " + u8.length + " ≠ 84 + 50 × " + n);
  confere(k, new TextDecoder().decode(u8.subarray(0, 5)) !== "solid", "cabeçalho binário começa por solid");
  let ruins = 0;
  for (let i = 0; i < n; i++) { const o = 84 + 50 * i; const l = Math.hypot(dv.getFloat32(o, true), dv.getFloat32(o + 4, true), dv.getFloat32(o + 8, true)); if (Math.abs(l - 1) > 1e-3) ruins++; }
  confere(k, ruins === 0, ruins + " normais sem comprimento 1");
}
const enc_ = (s) => new TextEncoder().encode(s);
const attrs = (tag) => Object.fromEntries([...tag.matchAll(/([\w:]+)="([^"]*)"/g)].map((m) => [m[1], m[2]]));

// ------------------------------------------------------------------ placa de nome em 2 cores
const valores = { nome: "Ana", cor_base: "#FFFFFF", cor_texto: "#C62828" };
const r = motor.gerar(receita, valores);
confere("geracao", r.ok && r.partes.length === 2, "placa devia gerar 2 partes: " + JSON.stringify(r.erros));
const partes = r.partes, tri = E.contarTriangulos(partes), titulo = "Placa de nome — Ana";
const tamanhos = {};
for (const fmt of ["3mf", "stl", "zip", "obj"]) {
  const a = await E.exportar(fmt, partes, { titulo, medidas: r.resumo.medidas_mm });
  tamanhos[fmt] = { nome: a.nome, bytes: a.dados.length };
  if (saida) { fs.mkdirSync(saida, { recursive: true }); fs.writeFileSync(path.join(saida, a.nome), a.dados); }
  if (fmt === "stl") conferirStl("stl", a.dados, tri);
  if (fmt === "zip") {
    const z = lerZip(a.dados);
    confere("stl_zip", z.length === 2 && z.every((x) => x.crcOk && x.nome.endsWith(".stl")), "ZIP devia ter 2 STL íntegros: " + z.map((x) => x.nome));
    z.forEach((x, j) => conferirStl("stl_zip", x.dados, partes[j].triangulos.length / 3));
  }
  if (fmt === "obj") {
    const linhas = new TextDecoder().decode(a.dados).split("\n");
    const nv = linhas.filter((l) => l.startsWith("v ")).length, fs_ = linhas.filter((l) => l.startsWith("f "));
    const vEsp = partes.reduce((n, p) => n + p.vertices.length / (p.numProp || 3), 0);
    confere("obj", nv === vEsp && fs_.length === tri, "contagens v " + nv + "/" + vEsp + " f " + fs_.length + "/" + tri);
    confere("obj", fs_.every((l) => l.split(" ").slice(1).every((x) => +x >= 1 && +x <= nv)), "índice fora de 1.." + nv);
    confere("obj", linhas.filter((l) => l.startsWith("o ")).length === 2 && linhas.includes("# unidade: mm"), "2 grupos e unidade mm");
  }
  if (fmt === "3mf") {
    const z = lerZip(a.dados);
    confere("3mf_zip", z.map((x) => x.nome).join("|") === "[Content_Types].xml|_rels/.rels|3D/3dmodel.model" && z.every((x) => x.crcOk), "entradas " + z.map((x) => x.nome));
    const txt = (n) => new TextDecoder().decode(z.find((x) => x.nome === n).dados);
    const ct = txt("[Content_Types].xml"), rels = txt("_rels/.rels"), m = txt("3D/3dmodel.model");
    confere("3mf_tipos", /Extension="rels" ContentType="application\/vnd\.openxmlformats-package\.relationships\+xml"/.test(ct) &&
      /Extension="model" ContentType="application\/vnd\.ms-package\.3dmanufacturing-3dmodel\+xml"/.test(ct), "Content_Types");
    confere("3mf_rels", /Target="\/3D\/3dmodel\.model"/.test(rels) && /Type="http:\/\/schemas\.microsoft\.com\/3dmanufacturing\/2013\/01\/3dmodel"/.test(rels), "relação do modelo");
    confere("3mf_modelo", /<model unit="millimeter"[^>]*xmlns="http:\/\/schemas\.microsoft\.com\/3dmanufacturing\/core\/2015\/02"/.test(m), "unidade/namespace");
    const bases = [...m.matchAll(/<base [^>]*\/>/g)].map((x) => attrs(x[0]));
    confere("3mf_cores", bases.length === 2 && bases.map((b) => b.displaycolor).sort().join() === "#C62828,#FFFFFF", "cores " + JSON.stringify(bases));
    const objetos = [...m.matchAll(/<object ([^>]*)>([\s\S]*?)<\/object>/g)];
    const malhas = objetos.filter((o) => o[2].includes("<mesh>")), montagem = objetos.find((o) => o[2].includes("<components>"));
    confere("3mf_objetos", malhas.length === 2 && !!montagem, "2 malhas e 1 montagem");
    const pind = new Set();
    for (const o of malhas) {
      const at = attrs(o[1]); pind.add(at.pindex);
      confere("3mf_objetos", at.pid === "1" && at.type === "model", "pid/type " + o[1]);
      const vs = [...o[2].matchAll(/<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"\/>/g)].flatMap((x) => [+x[1], +x[2], +x[3]]);
      const ts = [...o[2].matchAll(/<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"\/>/g)].flatMap((x) => [+x[1], +x[2], +x[3]]);
      const nv = vs.length / 3;
      confere("3mf_indices", ts.every((i) => i >= 0 && i < nv), "índice fora de 0.." + (nv - 1));
      confere("3mf_manifold", malhaFechada(new Float32Array(vs), new Uint32Array(ts)), "parte " + at.name + " não é malha fechada");
    }
    confere("3mf_cores", pind.size === 2, "cada parte devia ter sua cor (pindex " + [...pind] + ")");
    const ids = [...montagem[2].matchAll(/objectid="(\d+)"/g)].map((x) => x[1]).sort().join();
    confere("3mf_objetos", ids === malhas.map((o) => attrs(o[1]).id).sort().join(), "componentes " + ids);
    const item = attrs((m.match(/<item [^>]*\/>/) || [""])[0]);
    confere("3mf_build", item.objectid === attrs(montagem[1]).id && /^1 0 0 0 1 0 0 0 1 /.test(item.transform || ""), "item " + JSON.stringify(item));
    confere("3mf_meta", m.includes('<metadata name="Application">' + E.APLICACAO + "</metadata>"), "Application");
    // a peça no plano: menor z + translação = 0
    const zs = malhas.flatMap((o) => [...o[2].matchAll(/ z="([^"]+)"/g)].map((x) => +x[1]));
    confere("3mf_build", Math.abs(Math.min(...zs) + +item.transform.split(" ")[11]) < 1e-3, "peça fora do plano");
  }
}
confere("nome", tamanhos["3mf"].nome === "placa-de-nome-ana-60mm.3mf" && tamanhos.zip.nome.endsWith(".zip"), "nome " + tamanhos["3mf"].nome);
confere("nome", E.nomeArquivo("", null, "stl") === "modelo-3d.stl" && E.nomeArquivo("CON", null, "obj") === "modelo-con.obj" &&
  E.nomeArquivo("../../etc/passwd", [10, 5, 1], "stl") === "etc-passwd-10mm.stl", "nomes seguros");
const crypto_ = await import("node:crypto");
for (const amostra of [new Uint8Array(0), enc_("abc"), new Uint8Array(1000).map((_x, i) => i * 7)])
  confere("sha256", E.sha256js(amostra) === crypto_.createHash("sha256").update(amostra).digest("hex"), "sha256 em JS diverge do node:crypto");
confere("determinismo", (await E.exportar("3mf", partes, { titulo })).dados.length === tamanhos["3mf"].bytes, "3MF devia sair igual");

// ------------------------------------------------------------------ limite de tamanho (D26): o motor recusa, nada é exportado
const motorEmpresa = criarMotor({ manifold, esquema, fontes: { "Inter-Bold": fonte }, ativos: {}, limitesEmpresa: { caixa_max_mm: [40, 40, 40] } });
const grande = motorEmpresa.gerar(receita, valores);
confere("limite", !grande.ok && grande.erros.some((e) => e.codigo === "caixa_grande_demais"), "empresa 40 mm devia recusar a placa de 60 mm");
const cabe = motorEmpresa.gerar(receita, { ...valores, largura: 36 });
if (cabe.ok) {
  const a = await E.exportar("3mf", cabe.partes, { titulo });
  const med = E.caixaDe(cabe.partes).medidas;
  confere("limite", med.every((x) => x <= 40 + 1e-6) && a.dados.length > 0, "placa de 36 mm devia caber em 40: " + med);
} else confere("limite", false, "placa de 36 mm devia gerar: " + JSON.stringify(cabe.erros));
let lancou = false; try { await E.exportar("3mf", [], {}); } catch (_e) { lancou = true; }
confere("limite", lancou, "exportar sem partes devia falhar");

console.log(JSON.stringify({ ok: !falhas.length, contagem, tamanhos, triangulos: tri, falhas }));
process.exit(falhas.length ? 1 : 0);
