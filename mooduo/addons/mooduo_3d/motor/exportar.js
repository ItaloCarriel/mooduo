// Personalizador 3D: exportadores STL, OBJ e 3MF (etapa E4a). JS puro e sem dependências: roda no worker e no Node.
// Entrada: as partes que o motor devolve ({id, nome, cor, numProp, vertices: Float32Array, triangulos: Uint32Array}).
// Unidade: milímetros nos três formatos. A malha já sai fechada (manifold) do motor; aqui só se escreve, sem mexer nela.
//   STL: binário, todas as partes juntas num arquivo (STL não tem cor) ou um STL por parte dentro de um ZIP.
//   OBJ: texto, um grupo (o/g) por parte, índices a partir de 1; a cor vai em comentário (sem .mtl, um arquivo só).
//   3MF: núcleo 3MF (core 2015/02) com <basematerials> do núcleo: uma cor por parte (displaycolor), cada parte um
//        objeto com pid/pindex e um objeto-montagem com os componentes, para os fatiadores abrirem como uma peça só
//        com várias partes. Detalhes por fatiador em ../docs ou na descrição do PR da E4a.

export const APLICACAO = "Mooduo Personalizador 3D";
export const MIME = { stl: "model/stl", obj: "model/obj", "3mf": "model/3mf", zip: "application/zip" };
const NS_3MF = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02";
const enc = new TextEncoder();

// ------------------------------------------------------------------ nomes e números
const RESERVADOS = /^(con|prn|aux|nul|com\d|lpt\d)$/;
export function slug(texto, max = 60) {
  let s = String(texto == null ? "" : texto).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, max).replace(/-+$/, "");
  if (RESERVADOS.test(s)) s = "modelo-" + s;
  return s;
}
// "placa-de-nome-ana-60mm.3mf": nome do projeto/modelo sem acento nem símbolo, maior medida do plano XY em mm.
export function nomeArquivo(nome, medidasMm, ext) {
  const base = slug(nome) || "modelo-3d";
  const maior = Array.isArray(medidasMm) && medidasMm.length >= 2 ? Math.round(Math.max(medidasMm[0], medidasMm[1])) : 0;
  return base + (maior > 0 ? "-" + maior + "mm" : "") + "." + ext;
}
// número com até 4 casas, sem zeros à direita e sem "-0"
export function n4(x) {
  const s = (Math.round(x * 1e4) / 1e4).toFixed(4).replace(/\.?0+$/, "");
  return s === "-0" ? "0" : s;
}
function corHex(c) { return /^#[0-9a-fA-F]{6}$/.test(String(c)) ? String(c).toUpperCase() : "#A1A1A6"; }
function xml(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;" }[c])); }
function linha(s) { return String(s == null ? "" : s).replace(/[\r\n]+/g, " ").slice(0, 120); }
const passo = (p) => p.numProp || 3;
export function contarTriangulos(partes) { return partes.reduce((n, p) => n + p.triangulos.length / 3, 0); }

export function caixaDe(partes) {
  const mn = [Infinity, Infinity, Infinity], mx = [-Infinity, -Infinity, -Infinity];
  for (const p of partes) {
    const v = p.vertices, s = passo(p);
    for (let i = 0; i < v.length; i += s) for (let k = 0; k < 3; k++) { if (v[i + k] < mn[k]) mn[k] = v[i + k]; if (v[i + k] > mx[k]) mx[k] = v[i + k]; }
  }
  if (mn[0] === Infinity) return { min: [0, 0, 0], max: [0, 0, 0], medidas: [0, 0, 0] };
  return { min: mn, max: mx, medidas: mx.map((x, k) => x - mn[k]) };
}

// ------------------------------------------------------------------ STL binário
export function stl(partes, titulo = "") {
  const n = contarTriangulos(partes);
  const buf = new ArrayBuffer(84 + 50 * n), dv = new DataView(buf), u8 = new Uint8Array(buf);
  const cab = ("Mooduo Personalizador 3D - unidade mm - " + slug(titulo, 30)).slice(0, 80);
  for (let i = 0; i < cab.length; i++) u8[i] = cab.charCodeAt(i);   // não começa por "solid": não confunde com STL texto
  dv.setUint32(80, n, true);
  let o = 84;
  for (const p of partes) {
    const v = p.vertices, t = p.triangulos, s = passo(p);
    for (let i = 0; i < t.length; i += 3) {
      const a = t[i] * s, b = t[i + 1] * s, c = t[i + 2] * s;
      const ux = v[b] - v[a], uy = v[b + 1] - v[a + 1], uz = v[b + 2] - v[a + 2];
      const wx = v[c] - v[a], wy = v[c + 1] - v[a + 1], wz = v[c + 2] - v[a + 2];
      const nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx, l = Math.hypot(nx, ny, nz) || 1;
      dv.setFloat32(o, nx / l, true); dv.setFloat32(o + 4, ny / l, true); dv.setFloat32(o + 8, nz / l, true); o += 12;
      for (const k of [a, b, c]) { dv.setFloat32(o, v[k], true); dv.setFloat32(o + 4, v[k + 1], true); dv.setFloat32(o + 8, v[k + 2], true); o += 12; }
      dv.setUint16(o, 0, true); o += 2;
    }
  }
  return u8;
}

// ------------------------------------------------------------------ OBJ
export function obj(partes, titulo = "") {
  const L = ["# " + APLICACAO, "# " + linha(titulo), "# unidade: mm", "# partes: " + partes.length];
  let base = 1;
  const usados = new Set();
  for (const p of partes) {
    let nome = slug(p.nome || p.id, 40) || "parte";
    while (usados.has(nome)) nome += "-" + (usados.size + 1);
    usados.add(nome);
    L.push("o " + nome, "g " + nome, "# cor " + corHex(p.cor));
    const v = p.vertices, s = passo(p), nv = v.length / s, t = p.triangulos;
    for (let i = 0; i < nv; i++) L.push("v " + n4(v[i * s]) + " " + n4(v[i * s + 1]) + " " + n4(v[i * s + 2]));
    for (let i = 0; i < t.length; i += 3) L.push("f " + (t[i] + base) + " " + (t[i + 1] + base) + " " + (t[i + 2] + base));
    base += nv;
  }
  return enc.encode(L.join("\n") + "\n");
}

// ------------------------------------------------------------------ 3MF
export function modelo3mf(partes, titulo = "") {
  const cores = [], idx = new Map();
  for (const p of partes) { const c = corHex(p.cor); if (!idx.has(c)) { idx.set(c, cores.length); cores.push({ cor: c, nome: p.nome || p.id }); } }
  const cx = caixaDe(partes);
  // a peça vai para o plano: menor Z em 0 e centro do XY na origem (o fatiador centraliza na mesa)
  const tx = -(cx.min[0] + cx.max[0]) / 2, ty = -(cx.min[1] + cx.max[1]) / 2, tz = -cx.min[2];
  const X = ['<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="pt-BR" xmlns="' + NS_3MF + '">',
    ' <metadata name="Title">' + xml(linha(titulo) || "Modelo 3D") + "</metadata>",
    ' <metadata name="Application">' + APLICACAO + "</metadata>",
    " <resources>", '  <basematerials id="1">'];
  for (const c of cores) X.push('   <base name="' + xml(linha(c.nome)) + '" displaycolor="' + c.cor + '"/>');
  X.push("  </basematerials>");
  partes.forEach((p, j) => {
    X.push('  <object id="' + (j + 2) + '" type="model" name="' + xml(linha(p.nome || p.id)) + '" pid="1" pindex="' + idx.get(corHex(p.cor)) + '">',
      "   <mesh>", "    <vertices>");
    const v = p.vertices, s = passo(p), nv = v.length / s, t = p.triangulos;
    for (let i = 0; i < nv; i++) X.push('     <vertex x="' + n4(v[i * s]) + '" y="' + n4(v[i * s + 1]) + '" z="' + n4(v[i * s + 2]) + '"/>');
    X.push("    </vertices>", "    <triangles>");
    for (let i = 0; i < t.length; i += 3) X.push('     <triangle v1="' + t[i] + '" v2="' + t[i + 1] + '" v3="' + t[i + 2] + '"/>');
    X.push("    </triangles>", "   </mesh>", "  </object>");
  });
  const montagem = partes.length + 2;
  X.push('  <object id="' + montagem + '" type="model" name="' + xml(linha(titulo) || "Modelo 3D") + '">', "   <components>");
  partes.forEach((_p, j) => X.push('    <component objectid="' + (j + 2) + '"/>'));
  X.push("   </components>", "  </object>", " </resources>", " <build>",
    '  <item objectid="' + montagem + '" transform="1 0 0 0 1 0 0 0 1 ' + n4(tx) + " " + n4(ty) + " " + n4(tz) + '"/>', " </build>", "</model>");
  return X.join("\n") + "\n";
}
export const TIPOS_3MF = '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
  '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
  '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>\n';
export const RELS_3MF = '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
  '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>\n';

export function tresmf(partes, titulo = "") {
  return zip([{ nome: "[Content_Types].xml", dados: TIPOS_3MF }, { nome: "_rels/.rels", dados: RELS_3MF },
    { nome: "3D/3dmodel.model", dados: modelo3mf(partes, titulo) }]);
}

// ------------------------------------------------------------------ ZIP (deflate pelo CompressionStream; sem ele, guarda)
const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
export function crc32(u8) { let c = 0xFFFFFFFF; for (let i = 0; i < u8.length; i++) c = CRC[(c ^ u8[i]) & 0xFF] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }
async function deflateRaw(u8) {
  if (typeof CompressionStream !== "function") return null;
  try {
    const s = new Blob([u8]).stream().pipeThrough(new CompressionStream("deflate-raw"));
    return new Uint8Array(await new Response(s).arrayBuffer());
  } catch (_e) { return null; }
}
export function juntar(pedacos) {
  const out = new Uint8Array(pedacos.reduce((n, x) => n + x.length, 0));
  let o = 0; for (const x of pedacos) { out.set(x, o); o += x.length; }
  return out;
}
export async function zip(arquivos, { comprimir = true } = {}) {
  const locais = [], central = []; let off = 0;
  for (const a of arquivos) {
    const nome = enc.encode(a.nome), dados = typeof a.dados === "string" ? enc.encode(a.dados) : a.dados;
    const crc = crc32(dados); let metodo = 0, corpo = dados;
    if (comprimir && dados.length > 64) { const d = await deflateRaw(dados); if (d && d.length < dados.length) { metodo = 8; corpo = d; } }
    const lh = new DataView(new ArrayBuffer(30));
    lh.setUint32(0, 0x04034b50, true); lh.setUint16(4, 20, true); lh.setUint16(6, 0x0800, true); lh.setUint16(8, metodo, true);
    lh.setUint16(10, 0, true); lh.setUint16(12, 0x21, true);   // data fixa 01/01/1980: o mesmo conteúdo dá o mesmo arquivo
    lh.setUint32(14, crc, true); lh.setUint32(18, corpo.length, true); lh.setUint32(22, dados.length, true);
    lh.setUint16(26, nome.length, true); lh.setUint16(28, 0, true);
    locais.push(new Uint8Array(lh.buffer), nome, corpo);
    const ch = new DataView(new ArrayBuffer(46));
    ch.setUint32(0, 0x02014b50, true); ch.setUint16(4, 20, true); ch.setUint16(6, 20, true); ch.setUint16(8, 0x0800, true);
    ch.setUint16(10, metodo, true); ch.setUint16(12, 0, true); ch.setUint16(14, 0x21, true); ch.setUint32(16, crc, true);
    ch.setUint32(20, corpo.length, true); ch.setUint32(24, dados.length, true); ch.setUint16(28, nome.length, true);
    ch.setUint32(42, off, true);
    central.push(new Uint8Array(ch.buffer), nome);
    off += 30 + nome.length + corpo.length;
  }
  const tam = central.reduce((n, x) => n + x.length, 0);
  const fim = new DataView(new ArrayBuffer(22));
  fim.setUint32(0, 0x06054b50, true); fim.setUint16(8, arquivos.length, true); fim.setUint16(10, arquivos.length, true);
  fim.setUint32(12, tam, true); fim.setUint32(16, off, true);
  return juntar([...locais, ...central, new Uint8Array(fim.buffer)]);
}

// ------------------------------------------------------------------ SHA-256 (registro da exportação, D5)
// crypto.subtle só existe em contexto seguro (https/localhost); no servidor local por http usa esta versão em JS.
const K256 = new Uint32Array([0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
  0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
  0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb,
  0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f,
  0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
export function sha256js(u8) {
  const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const nbits = u8.length * 8, total = ((u8.length + 9 + 63) >> 6) << 6;
  const m = new Uint8Array(total); m.set(u8); m[u8.length] = 0x80;
  const dv = new DataView(m.buffer);
  dv.setUint32(total - 8, Math.floor(nbits / 2 ** 32)); dv.setUint32(total - 4, nbits >>> 0);
  const w = new Uint32Array(64);
  const rot = (x, n) => (x >>> n) | (x << (32 - n));
  for (let o = 0; o < total; o += 64) {
    for (let i = 0; i < 16; i++) w[i] = dv.getUint32(o + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rot(w[i - 15], 7) ^ rot(w[i - 15], 18) ^ (w[i - 15] >>> 3), s1 = rot(w[i - 2], 17) ^ rot(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, hh] = h;
    for (let i = 0; i < 64; i++) {
      const t1 = (hh + (rot(e, 6) ^ rot(e, 11) ^ rot(e, 25)) + ((e & f) ^ (~e & g)) + K256[i] + w[i]) >>> 0;
      const t2 = ((rot(a, 2) ^ rot(a, 13) ^ rot(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
  }
  return [...h].map((x) => x.toString(16).padStart(8, "0")).join("");
}
export async function sha256(u8) {
  try {
    if (globalThis.crypto && crypto.subtle) return [...new Uint8Array(await crypto.subtle.digest("SHA-256", u8))].map((x) => x.toString(16).padStart(2, "0")).join("");
  } catch (_e) { /* sem contexto seguro */ }
  return sha256js(u8);
}

// ------------------------------------------------------------------ entrada única
// formato: "3mf" | "stl" (partes juntas) | "zip" (um STL por parte) | "obj". Devolve {nome, mime, dados: Uint8Array}.
export async function exportar(formato, partes, { titulo = "", medidas = null } = {}) {
  if (!partes || !partes.length) throw new Error("Nada para exportar: o modelo não tem partes.");
  const med = medidas || caixaDe(partes).medidas;
  if (formato === "3mf") return { nome: nomeArquivo(titulo, med, "3mf"), mime: MIME["3mf"], dados: await tresmf(partes, titulo) };
  if (formato === "stl") return { nome: nomeArquivo(titulo, med, "stl"), mime: MIME.stl, dados: stl(partes, titulo) };
  if (formato === "obj") return { nome: nomeArquivo(titulo, med, "obj"), mime: MIME.obj, dados: obj(partes, titulo) };
  if (formato === "zip") {
    const base = slug(titulo) || "modelo-3d", usados = new Set();
    const arqs = partes.map((p, j) => {
      let n = base + "-" + (slug(p.nome || p.id, 30) || "parte-" + (j + 1));
      while (usados.has(n)) n += "-" + (j + 1);
      usados.add(n);
      return { nome: n + ".stl", dados: stl([p], (p.nome || "") + " " + titulo) };
    });
    return { nome: nomeArquivo(titulo, med, "zip"), mime: MIME.zip, dados: await zip(arqs) };
  }
  throw new Error("Formato desconhecido: " + formato);
}
