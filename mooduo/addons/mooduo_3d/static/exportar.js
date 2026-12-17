// Personalizador 3D: tela de exportação (etapa E4a; tela c do protótipo do Design).
// O worker do motor gera de novo os valores salvos do projeto e monta o arquivo (3MF, STL, ZIP de STL por parte ou OBJ)
// neste navegador; a página baixa o arquivo e registra os metadados no servidor (m3d_exportacao, D5: sem o arquivo).
// O registro é declarado por este navegador (bytes, sha256, triângulos): métrica e auditoria de uso, não prova (A9 do #361).
// A7 do #361: só a primeira carga gera sozinha, com tempo-limite; depois de um estouro o worker novo NÃO gera sozinho
// (mesma regra do B1 do #359): espera o usuário pedir "Tentar de novo".
const D = JSON.parse(document.getElementById("m3d-dados").textContent);
const $ = (id) => document.getElementById(id);
const fmt = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const inteiro = new Intl.NumberFormat("pt-BR");
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ROTULO = { "3mf": "3MF", stl: "STL", zip: "ZIP", obj: "OBJ" };
const btn = $("m3d-exp-baixar"), estado = $("m3d-estado");
let worker = null, pronto = false, seq = 0, pedido = null, timer = 0, ger = null, ultimoArquivo = null;
let primeiraCarga = true, geracaoInicial = 0, timerInicial = 0, pendente = false, ultimoRegistro = null;

function tamanho(b) { return b >= 1048576 ? fmt.format(b / 1048576) + " MB" : b >= 1024 ? fmt.format(b / 1024) + " KB" : b + " B"; }
function formato() {
  const f = (document.querySelector('input[name="formato"]:checked') || {}).value || "3mf";
  return f === "stl" ? (document.querySelector('input[name="stl_modo"]:checked') || {}).value || "stl" : f;
}
function rotuloBotao() { btn.querySelector("span").textContent = "Baixar " + ROTULO[formato()]; }
function situacao(html, acoes) {
  estado.innerHTML = html + '<div class="m3d-actions">' + (acoes || "") + "</div>";
}
function acaoBaixar(texto) {
  return '<button type="button" class="o-btn o-btn-primary o-btn-lg" data-acao="baixar"><svg class="o-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 20h14"/></svg> <span>' + esc(texto) + "</span></button>";
}
function alerta(titulo, texto, codigo) {
  return '<div class="o-alert o-alert-danger" role="alert"><div><b>' + esc(titulo) + "</b> " + esc(texto) + (codigo ? '<small class="m3d-code">' + esc(codigo) + "</small>" : "") + "</div></div>";
}
estado.addEventListener("click", (ev) => {
  const a = ev.target.closest("[data-acao]");
  if (!a) return;
  if (a.dataset.acao === "baixar") exportar();
  if (a.dataset.acao === "de-novo" && ultimoArquivo) salvarArquivo(ultimoArquivo);
  if (a.dataset.acao === "registrar" && ultimoRegistro) registrarDeNovo(a);
  if (a.dataset.acao === "stl") { document.querySelector('input[name="formato"][value="stl"]').checked = true; trocouFormato(); exportar(); }
});
function trocouFormato() {
  $("m3d-stl-modo").hidden = (document.querySelector('input[name="formato"]:checked') || {}).value !== "stl";
  const b = estado.querySelector('[data-acao="baixar"] span'); if (b) b.textContent = "Baixar " + ROTULO[formato()];
  if (ger) $("m3d-exp-tam").textContent = estimar(ger, formato()) + " (" + ROTULO[formato()] + ")";
}
for (const r of document.querySelectorAll('input[name="formato"], input[name="stl_modo"]')) r.addEventListener("change", trocouFormato);

// tamanho: STL é exato (84 + 50 bytes por triângulo); OBJ e 3MF, estimados pelos vértices e triângulos
function estimar(g, f) {
  const nv = g.partes.reduce((n, p) => n + p.vertices.length / (p.numProp || 3), 0), nt = g.resumo.triangulos;
  if (f === "stl") return tamanho(84 + 50 * nt);
  if (f === "zip") return "≈ " + tamanho((84 + 50 * nt) * 0.45);
  if (f === "obj") return "≈ " + tamanho(nv * 24 + nt * 12);
  return "≈ " + tamanho((nv * 50 + nt * 45) * 0.15);   // XML do 3MF comprimido no ZIP (medido: ~15%)
}
function resumo(g) {
  ger = g;
  const m = g.resumo.medidas_mm;
  $("m3d-exp-medidas").textContent = m.map((x) => fmt.format(x)).join(" × ") + " mm";
  $("m3d-exp-tri").textContent = inteiro.format(g.resumo.triangulos);
  $("m3d-exp-partes").innerHTML = g.partes.map((p) => '<span class="m3d-sw" style="background:' + esc(p.cor) + '"></span>' + esc(p.nome || p.id)).join("<br>");
  for (const f of ["3mf", "stl", "obj"]) { const el = document.querySelector('[data-tam="' + f + '"]'); if (el) el.textContent = estimar(g, f); }
  trocouFormato();
}

function criarWorker() {
  worker = new Worker(D.motor + "worker.js", { type: "module" });
  worker.onmessage = (ev) => receber(ev.data);
  worker.onerror = (ev) => { ev.preventDefault && ev.preventDefault(); falhou("O motor 3D parou com um erro" + (ev.message ? ": " + ev.message : "."), "motor_falhou"); };
  worker.postMessage({ tipo: "iniciar", fontes: D.fontes, receita: D.receita, valores: D.valores, limitesEmpresa: D.limites_empresa });
}
function receber(m) {
  if (m.tipo === "pronto") {
    pronto = true;
    if (pendente) { pendente = false; exportar(); return; }
    if (!primeiraCarga) return;   // worker recriado depois de estouro: não gera sozinho
    primeiraCarga = false;
    geracaoInicial = ++seq;
    worker.postMessage({ tipo: "gerar", id: geracaoInicial, receita: D.receita, valores: D.valores, bloqueados: D.bloqueados,
    ativos: Object.fromEntries(Object.values(D.relevo || {}).map(a => [a.id, { contornos: a.contornos }])) });
    timerInicial = setTimeout(() => {
      if (!geracaoInicial) return;
      geracaoInicial = 0;
      worker.terminate(); pronto = false; criarWorker();
      falhou("A prévia da peça passou de " + Math.round(D.tempo_limite_ms / 1000) + " s e foi interrompida.", "tempo_esgotado");
    }, D.tempo_limite_ms);
    return;
  }
  if (m.tipo === "resultado") {
    if (m.id !== geracaoInicial) return;   // resposta de geração já abandonada
    clearTimeout(timerInicial); geracaoInicial = 0;
    if (!m.ok) { erroGeracao(m.erros || []); return; }
    resumo(m);
    situacao('<div role="status" aria-live="polite"><b>Pronto para baixar.</b> <span class="o-muted">' + esc(fmt.format(m.resumo.medidas_mm[0])) + " × " + esc(fmt.format(m.resumo.medidas_mm[1])) + " × " + esc(fmt.format(m.resumo.medidas_mm[2])) + " mm</span></div>",
      acaoBaixar("Baixar " + ROTULO[formato()]) + '<span class="o-muted">O arquivo é montado neste computador; leva poucos segundos.</span>');
    return;
  }
  if (m.tipo === "falha") { falhou("O gerador parou antes de terminar: " + m.mensagem, "exportacao_falhou"); return; }
  if (m.tipo === "exportado" && pedido && m.id === pedido.id) {
    clearTimeout(timer);
    const p = pedido; pedido = null;
    if (!m.ok) { erroGeracao(m.erros || []); return; }
    terminou(p, m);
  }
}
function erroGeracao(erros) {
  const e = erros[0] || { codigo: "erro", mensagem: "Erro desconhecido." };
  const v = e.valores || {};
  if (e.codigo === "triangulos_demais") {
    situacao(alerta("A peça ficou detalhada demais para baixar.", "Ela tem " + inteiro.format(v.triangulos) + " triângulos e o limite deste modelo é " + inteiro.format(v.max) + ". O número é o mesmo em qualquer formato. Volte e reduza a medida, troque a fonte por uma mais simples ou encurte o texto.",
      "código triangulos_demais · " + inteiro.format(v.triangulos) + " > " + inteiro.format(v.max) + " triângulos"), '<a class="o-btn o-btn-primary o-btn-lg" href="' + esc(D.urls.editor) + '">Voltar e ajustar</a>');
  } else if (e.codigo === "caixa_grande_demais") {
    const med = (v.medidas_mm || []).map((x) => fmt.format(x)).join(" × "), max = (v.max_mm || D.caixa_mm).map((x) => fmt.format(x)).join(" × ");
    situacao(alerta("A peça passou do tamanho máximo.", "Ela mede " + med + " mm e o máximo para esta empresa e modelo é " + max + " mm. Volte e diminua as medidas.", "código caixa_grande_demais"),
      '<a class="o-btn o-btn-primary o-btn-lg" href="' + esc(D.urls.editor) + '">Voltar e ajustar</a>');
  } else {
    situacao(alerta("Não deu para gerar a peça.", (e.mensagem || e.codigo) + " Volte ao editor e confira os campos marcados.", "código " + e.codigo),
      '<a class="o-btn o-btn-primary o-btn-lg" href="' + esc(D.urls.editor) + '">Voltar e ajustar</a>');
  }
}
function falhou(texto, codigo) {
  clearTimeout(timer); pedido = null;
  situacao(alerta("Não deu para montar o arquivo " + ROTULO[formato()] + ".", texto + " Suas escolhas continuam aqui. Tente de novo; se repetir, feche outras abas do navegador ou baixe em STL.", "código " + codigo + " · " + ROTULO[formato()]),
    acaoBaixar("Tentar de novo") + (formato() === "stl" ? "" : '<button type="button" class="o-btn o-btn-secondary o-btn-lg" data-acao="stl">Baixar em STL</button>'));
}

function exportar() {
  if (pedido) return;
  if (!pronto) {   // worker recriado ainda subindo: exporta assim que ficar pronto
    pendente = true;
    situacao('<div role="status" aria-live="polite"><b>Preparando o motor 3D…</b></div>', "");
    return;
  }
  const f = formato(), id = ++seq;
  pedido = { id, formato: f, t0: performance.now() };
  situacao('<div role="status" aria-live="polite"><b>Montando o arquivo ' + ROTULO[f] + "…</b></div>",
    '<button type="button" class="o-btn o-btn-primary o-btn-lg" aria-disabled="true" disabled>Montando…</button><span class="o-muted">Pode continuar nesta página.</span>');
  worker.postMessage({ tipo: "exportar", id, formato: f, titulo: D.projeto.nome || D.modelo.nome, receita: D.receita, valores: D.valores, bloqueados: D.bloqueados,
    ativos: Object.fromEntries(Object.values(D.relevo || {}).map(a => [a.id, { contornos: a.contornos }])) });
  timer = setTimeout(() => {   // mesmo tempo-limite do editor (parecer A5), em dobro: a exportação gera e escreve
    if (!pedido || pedido.id !== id) return;
    worker.terminate(); pronto = false; criarWorker();
    falhou("A montagem passou de " + Math.round(D.tempo_limite_ms * 2 / 1000) + " s e foi interrompida.", "tempo_esgotado");
  }, D.tempo_limite_ms * 2);
}
function salvarArquivo(a) {
  const url = URL.createObjectURL(new Blob([a.dados], { type: a.mime }));
  const link = document.createElement("a");
  link.href = url; link.download = a.nome; link.rel = "noopener";
  document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
async function terminou(p, m) {
  ultimoArquivo = m.arquivo;
  salvarArquivo(m.arquivo);
  const ms = Math.round(performance.now() - p.t0);
  try { performance.mark("m3d:exportado", { detail: { formato: p.formato, ms, ms_geracao: m.ms_geracao, ms_exportacao: m.ms_exportacao, bytes: m.arquivo.bytes } }); } catch (_e) { /* antigo */ }
  const corpo = { formato: p.formato, partes: m.partes, triangulos: m.resumo.triangulos, bytes: m.arquivo.bytes, sha256: m.arquivo.sha256,
    medidas_mm: m.resumo.medidas_mm, valores: D.valores };
  let res = await registrar(corpo);
  if (!res.ok && res.repetir) { await new Promise((ok) => setTimeout(ok, 1500)); res = await registrar(corpo); }   // A10: uma nova tentativa curta
  ultimoRegistro = res.ok ? null : corpo;
  const aviso = res.ok ? "" : res.aviso;
  situacao('<div class="m3d-ready" role="status"><svg class="m3d-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 5 5 9-10"/></svg><div><b>Arquivo pronto</b><code>' + esc(m.arquivo.nome) + "</code> · " + tamanho(m.arquivo.bytes) +
    '<br><span class="o-muted">O download começou. Se não começou, use Baixar de novo.</span>' + (aviso ? '<br><span class="o-muted" data-aviso>' + esc(aviso) + "</span>" : "") + "</div></div>",
    '<button type="button" class="o-btn o-btn-primary o-btn-lg" data-acao="de-novo"><svg class="o-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 20h14"/></svg> Baixar de novo</button>' +
    '<button type="button" class="o-btn o-btn-secondary o-btn-lg" data-acao="baixar"><span>Baixar ' + ROTULO[formato()] + "</span></button>" +
    (aviso ? '<button type="button" class="o-btn o-btn-secondary o-btn-lg" data-acao="registrar">Registrar de novo</button>' : "") +
    '<a class="o-btn o-btn-secondary o-btn-lg" href="' + esc(D.urls.catalogo) + '">Personalizar outro modelo</a>');
}

// registro dos metadados (declarado pelo navegador): {ok} | {ok:false, aviso, repetir}
async function registrar(corpo) {
  try {
    const r = await fetch(D.urls.registrar, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(corpo), credentials: "same-origin" });
    const d = await r.json().catch(() => ({ ok: false, mensagem: "Resposta inesperada do servidor (" + r.status + ")." }));
    if (d.ok) { $("m3d-exp-situacao").textContent = d.estado_rotulo || "Baixado"; return { ok: true }; }
    return { ok: false, repetir: r.status >= 500, aviso: "O arquivo baixou, mas o registro não foi salvo: " + (d.mensagem || "erro " + r.status) + "." };
  } catch (_e) { return { ok: false, repetir: true, aviso: "O arquivo baixou, mas sem conexão com o servidor o registro não foi salvo." }; }
}
async function registrarDeNovo(botao) {
  botao.disabled = true;
  const res = await registrar(ultimoRegistro);
  const av = estado.querySelector("[data-aviso]");
  if (res.ok) { ultimoRegistro = null; if (av) av.textContent = "Registro salvo."; botao.remove(); }
  else { if (av) av.textContent = res.aviso; botao.disabled = false; }
}

if (typeof WebAssembly !== "object" || typeof Worker !== "function") {
  situacao(alerta("Navegador não suportado.", "Falta WebAssembly ou Web Worker: não é possível montar o arquivo aqui.", "código navegador_sem_suporte"), "");
} else {
  btn.disabled = true; rotuloBotao();
  criarWorker();
}
