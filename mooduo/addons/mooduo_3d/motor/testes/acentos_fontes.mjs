// Acentos do português em todas as fontes do motor (parecer E2/E3 do Design): cada letra precisa de desenho próprio.
// Uso: node acentos_fontes.mjs → imprime {"ok": true|false, "fontes": {"Inter-Bold": {"faltam": "..."}, ...}}.
// Maiúsculas ÁÉÍÓÚÂÊÔÃÕÇ em todas; minúsculas em todas, menos Bebas Neue (só tem maiúsculas: o editor avisa na ajuda).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import * as ot from "../vendor/opentype.min.mjs";
const opentype = ot.parse ? ot : ot.default;

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const PASTA = path.join(AQUI, "..", "fontes");
const MAIUSCULAS = "ÁÉÍÓÚÂÊÔÃÕÇÀ";
const MINUSCULAS = "áéíóúâêôãõçà";
const SO_MAIUSCULAS = new Set(["BebasNeue-Regular"]);
const fontes = {};
let ok = true;
for (const arq of fs.readdirSync(PASTA).filter((n) => n.endsWith(".ttf")).sort()) {
  const nome = arq.replace(/\.ttf$/, "");
  const b = fs.readFileSync(path.join(PASTA, arq));
  const f = opentype.parse(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
  const alvo = MAIUSCULAS + (SO_MAIUSCULAS.has(nome) ? "" : MINUSCULAS);
  const faltam = [...alvo].filter((c) => { const g = f.charToGlyph(c); return !g || g.index === 0 || !g.path || g.path.commands.length === 0; }).join("");
  const minusculas = [...MINUSCULAS].filter((c) => f.charToGlyph(c).index > 0).length;
  fontes[nome] = { faltam, minusculas };
  if (faltam) ok = false;
}
if (Object.keys(fontes).length !== 8) ok = false;
console.log(JSON.stringify({ ok, fontes }));
