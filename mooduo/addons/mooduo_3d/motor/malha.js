// Medidas e hash das malhas geradas pelo motor do Personalizador 3D (etapa E2).
// O hash é determinístico: mesma receita + mesmos valores + mesma versão do motor = mesmo hash (teste de ouro).

const Q = 10000; // coordenadas quantizadas em 0,0001 mm antes do hash

function fnv(h, byte) { return Math.imul(h ^ byte, 16777619) >>> 0; }

function hashInt(hs, v) {
  for (let k = 0; k < 4; k++) { const b = (v >>> (8 * k)) & 255; hs[0] = fnv(hs[0], b); hs[1] = fnv(hs[1], b ^ 0x5a); }
}

function hashTexto(hs, s) {
  const bytes = new TextEncoder().encode(s);
  for (const b of bytes) { hs[0] = fnv(hs[0], b); hs[1] = fnv(hs[1], b ^ 0x5a); }
  hashInt(hs, bytes.length);
}

// partes: [{id, cor, vertices: Float32Array (x,y,z...), triangulos: Uint32Array}]
export function hashMalha(partes) {
  const hs = [2166136261, 2166136261 ^ 0x9e3779b9];
  for (const p of partes) {
    hashTexto(hs, p.id);
    hashTexto(hs, p.cor || "");
    hashInt(hs, p.vertices.length);
    for (let i = 0; i < p.vertices.length; i++) hashInt(hs, Math.round(p.vertices[i] * Q) | 0);
    hashInt(hs, p.triangulos.length);
    for (let i = 0; i < p.triangulos.length; i++) hashInt(hs, p.triangulos[i]);
  }
  return hs.map((h) => (h >>> 0).toString(16).padStart(8, "0")).join("");
}

// Malha fechada e orientada: cada aresta aparece uma vez em cada sentido (conferência independente do manifold).
export function malhaFechada(vertices, triangulos) {
  const nv = vertices.length / 3;
  const arestas = new Map();
  for (let t = 0; t < triangulos.length; t += 3) {
    for (let k = 0; k < 3; k++) {
      const a = triangulos[t + k], b = triangulos[t + ((k + 1) % 3)];
      if (a >= nv || b >= nv || a === b) return false;
      const chave = a * nv + b;
      if (arestas.has(chave)) return false;
      arestas.set(chave, 1);
    }
  }
  for (const chave of arestas.keys()) {
    const a = Math.floor(chave / nv), b = chave % nv;
    if (!arestas.has(b * nv + a)) return false;
  }
  return triangulos.length > 0;
}

export function arred(v, casas = 3) { const f = 10 ** casas; const r = Math.round(v * f) / f; return Object.is(r, -0) ? 0 : r; }
