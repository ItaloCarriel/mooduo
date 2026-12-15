// E5a: a conferência dos extremos do construtor, em Node, com o mesmo motor do navegador.
//   node construtor_extremos.mjs CASOS.json  -> {"ok": bool, "falhas": [...], "avisos": [...], "gerados": n}
// CASOS.json: [{"modelo": "...", "receita": {...}, "casos": [{"nome": "...", "valores": {...}}]}], montado pelo pytest com
// construtor.casos_extremos (tests/test_mooduo_3d_e5a.py). Os códigos de AVISO são os mesmos de static/construtor.js:
// o editor já mostra esses erros ao cliente (texto que não cabe, letra sem desenho) e eles não seguram a publicação.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import Module from "../vendor/manifold.js";
import * as ot from "../vendor/opentype.min.mjs";
import { criarMotor } from "../interpretador.js";

const opentype = ot.parse ? ot : ot.default;
const AQUI = path.dirname(fileURLToPath(import.meta.url));
const MOTOR = path.join(AQUI, "..");
const AVISOS = new Set(["texto_nao_cabe", "letra_sem_desenho"]);
const esquema = JSON.parse(fs.readFileSync(path.join(MOTOR, "esquema_v1.json"), "utf8"));
const manifold = await Module();
manifold.setup && manifold.setup();
const fontes = {};
for (const arq of fs.readdirSync(path.join(MOTOR, "fontes"))) {
  if (!arq.endsWith(".ttf")) continue;
  const buf = fs.readFileSync(path.join(MOTOR, "fontes", arq));
  fontes[arq.slice(0, -4)] = opentype.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength));
}
const motor = criarMotor({ manifold, esquema, fontes, ativos: {} });
const lote = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const falhas = [], avisos = [];
let gerados = 0;
for (const item of lote) {
  for (const c of item.casos) {
    const r = motor.gerar(item.receita, c.valores);
    gerados++;
    if (r.ok) continue;
    for (const e of r.erros || []) (AVISOS.has(e.codigo) ? avisos : falhas).push({ modelo: item.modelo, caso: c.nome, codigo: e.codigo, chave: e.chave || null });
  }
}
console.log(JSON.stringify({ ok: !falhas.length, falhas, avisos, gerados }));
