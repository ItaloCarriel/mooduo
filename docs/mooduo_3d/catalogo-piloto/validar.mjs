import fs from "node:fs";
import { fileURLToPath } from "node:url";
import Module from "../../../mooduo/addons/mooduo_3d/motor/vendor/manifold.js";
import * as ot from "../../../mooduo/addons/mooduo_3d/motor/vendor/opentype.min.mjs";
import { criarMotor } from "../../../mooduo/addons/mooduo_3d/motor/interpretador.js";
import { stl, tresmf, contarTriangulos, caixaDe } from "../../../mooduo/addons/mooduo_3d/motor/exportar.js";
const dir = new URL("./", import.meta.url);
const base = new URL("../../../mooduo/addons/mooduo_3d/motor/", dir);
const esquema = JSON.parse(fs.readFileSync(new URL("esquema_v1.json",base),"utf8"));
const manifold = await Module(); manifold.setup();
const fontes = {};
for(const x of fs.readdirSync(new URL("fontes/", base)).filter(x=>x.endsWith(".ttf"))){
 const b=fs.readFileSync(new URL("fontes/"+x,base));
 fontes[x.slice(0,-4)]=(ot.parse?ot:ot.default).parse(b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength));
}
const motor=criarMotor({manifold,esquema,fontes,ativos:{}});
function componentes(p) {
 const pais = new Map();
 const raiz = x => { while (pais.get(x) !== x) x = pais.get(x); return x; };
 const key = i => Array.from(p.vertices.slice(i*p.numProp,i*p.numProp+3)).map(v=>Math.round(v*100000)).join(",");
 for(let j=0;j<p.triangulos.length;j+=3){
  const ks=Array.from(p.triangulos.slice(j,j+3),key);
  for(const k of ks) if(!pais.has(k)) pais.set(k,k);
  for(const k of ks.slice(1)) pais.set(raiz(k),raiz(ks[0]));
 }
 return new Set(Array.from(pais.keys(),raiz)).size;
}
const all=[], errs=[]; const meshes={}; const write=process.argv.includes('--relatorio');
if(write)fs.mkdirSync(new URL('amostras/',dir),{recursive:true});
for(const file of fs.readdirSync(dir).filter(f=>/^\d\d-.*\.json$/.test(f))){
 const raw=fs.readFileSync(new URL(file,dir),"utf8"), p=JSON.parse(raw);
 if(p.formato!=="mooduo-3d-pacote"||p.versao!==1||p.modelos.length!==3||Buffer.byteLength(raw)>2000000)throw Error(file);
 for(const m of p.modelos){
  const rec=m.receita; const numeric=rec.parametros.filter(x=>x.tipo==="numero");
  const input=[{}];
  for (let b=0;b<2**numeric.length;b++) input.push(Object.fromEntries(numeric.map((p,i)=>[p.chave,p[(b>>i)&1?"max":"min"]])));
  let row={codigo:m.codigo,lote:file,casos:0};
  for(const [i,v] of input.entries()){
   const r=motor.gerar(rec,v);
   if(!r.ok||r.erros?.length){errs.push([m.codigo,i,r.erros]);continue}
   const tri=contarTriangulos(r.partes);
   if(!tri||r.partes.some(p=>!(p.volume>0)||componentes(p)!==1)){errs.push([m.codigo,i,"malha vazia ou desconexa"]);continue}
   const box=caixaDe(r.partes);
   if(Math.abs(box.min[2])>.001||box.medidas.some((v,i)=>v>[180,180,160][i]+.001)){errs.push([m.codigo,i,"chão ou envelope inválido"]);continue}
   row.casos++;
   if(!i){const s=stl(r.partes,m.nome),t=await tresmf(r.partes,m.nome);
    if(s.byteLength!==84+50*tri||t[0]!==80||t[1]!==75)throw Error(m.codigo+" exportação inválida");
    if(write){fs.writeFileSync(new URL('amostras/'+m.codigo+'.stl',dir),s); fs.writeFileSync(new URL('amostras/'+m.codigo+'.3mf',dir),t); meshes[m.codigo]=r.partes.map(p=>({v:Array.from(p.vertices),t:Array.from(p.triangulos),s:p.numProp,cor:p.cor}));}
    Object.assign(row,{triangulos:tri,caixa:caixaDe(r.partes),stl_bytes:s.byteLength,tresmf_bytes:t.length});
   }
  }
  all.push(row);
 }
}
if(!all.length||new Set(all.map(x=>x.codigo)).size!==all.length)throw Error("Duplicidade");
console.log(JSON.stringify({modelos:all.length,casos:all.reduce((n,x)=>n+x.casos,0),erros:errs},null,2));
if(errs.length)process.exitCode=1;
else if(process.argv.includes("--relatorio"))fs.writeFileSync(fileURLToPath(new URL("validacao.json",dir)),JSON.stringify(all,null,2)+"\n");

if(write&&!errs.length) fs.writeFileSync(new URL('amostras/malhas.json',dir),JSON.stringify(meshes));
