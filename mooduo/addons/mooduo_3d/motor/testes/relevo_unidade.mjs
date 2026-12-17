import assert from "node:assert/strict";
import fs from "node:fs";
import Module from "../vendor/manifold.js";
import { criarMotor } from "../interpretador.js";
import { exportar } from "../exportar.js";
import { malhaFechada } from "../malha.js";

const { receita, ativo } = JSON.parse(fs.readFileSync(0, "utf8"));
const esquema = JSON.parse(fs.readFileSync(new URL("../esquema_v1.json", import.meta.url), "utf8"));
const manifold = await Module();
manifold.setup();
const motor = criarMotor({ manifold, esquema, ativos: { [ativo.id]: { contornos: ativo.contornos } } });
const base = motor.gerar(receita, { logo: null });
const previa = motor.gerar(receita, { logo: ativo.id });
assert.equal(base.ok, true, JSON.stringify(base.erros));
assert.equal(previa.ok, true, JSON.stringify(previa.erros));
assert.ok(previa.resumo.medidas_mm[2] > base.resumo.medidas_mm[2]);
assert.ok(previa.partes.every(p => malhaFechada(p.vertices, p.triangulos)));
const exportavel = motor.gerar(receita, { logo: ativo.id });
assert.deepEqual(exportavel.resumo, previa.resumo);
for (const formato of ["3mf", "stl"]) {
  const f = await exportar(formato, exportavel.partes, { titulo: "Logo sintético", medidas: exportavel.resumo.medidas_mm });
  assert.ok(f.dados.length > 84 && f.nome.endsWith("." + formato));
}
