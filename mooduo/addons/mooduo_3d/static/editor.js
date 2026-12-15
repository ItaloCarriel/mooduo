// Personalizador 3D: tela do editor (etapa E3). Liga a coluna de ajustes ao motor (Web Worker) e à prévia (three.js).
// Dados da tela: <script type="application/json" id="m3d-dados"> (montado em web/m3d_web.py).
// Regras do Design (respostas rev. 1.1 e adendo 1.2): prévia automática 250 ms depois da última mudança; se ela passar de
// 1,5 s duas vezes seguidas, a tela muda para o botão "Gerar 3D". Tempo-limite do worker: terminate() e modo botão (A5).
const D = JSON.parse(document.getElementById("m3d-dados").textContent);
const $ = (id) => document.getElementById(id);
const form = $("m3d-form"), canvas = $("m3d-canvas"), over = $("m3d-over"), statusEl = $("m3d-status");
const btnGerar = $("m3d-gerar"), autotag = $("m3d-autotag"), savestate = $("m3d-savestate"), dims = $("m3d-dims");
const params = new Map((D.receita.parametros || []).map((p) => [p.chave, p]));
const fmt = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
const fmt1 = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

let modo = D.geracao === "botao" ? "botao" : "auto";
let worker = null, prontoMotor = false, seq = 0, emAndamento = null, pendente = false, lentas = 0, timer = 0, limiteTimer = 0;
let visor = null, semWebgl = false, ultimo = null, ultimosValoresGerados = null;
// visorPronto: three.js carrega em paralelo com o worker (A8); autoNoPronto: só a primeira carga gera sozinha (B1)
let visorPronto = Promise.resolve(null), autoNoPronto = true, primeiroQuadro = false;
let salvo = !!D.projeto, projeto = D.projeto;
let historico = [], futuro = [];

// ------------------------------------------------------------------ valores do formulário
function lerCampo(chave) {
  const p = params.get(chave), el = form.elements[chave];
  if (!p || !el) return undefined;
  if (p.tipo === "booleano") return !!el.checked;
  if (p.tipo === "numero" || p.tipo === "inteiro") {
    let txt = String((form.querySelector("#n-" + CSS.escape(chave)) || {}).value || "").trim();
    txt = txt.includes(",") ? txt.replace(/\./g, "").replace(",", ".") : txt;
    const n = Number(txt);
    return txt === "" || !Number.isFinite(n) ? NaN : n;
  }
  if (p.tipo === "escolha") { try { return JSON.parse(el.value); } catch (_e) { return el.value; } }
  const v = el.value !== undefined ? el.value : null;
  return v;
}
function lerValores() {
  const out = { ...D.valores };
  for (const chave of params.keys()) { const v = lerCampo(chave); if (v !== undefined) out[chave] = v; }
  return out;
}
function escreverValores(vals) {
  for (const [chave, p] of params) {
    if (!(chave in vals)) continue;
    const v = vals[chave], el = form.elements[chave];
    if (!el) continue;
    if (p.tipo === "booleano") el.checked = !!v;
    else if (p.tipo === "numero" || p.tipo === "inteiro") {
      const num = form.querySelector("#n-" + CSS.escape(chave)), rg = form.querySelector('input[type=range][data-par="' + chave + '"]');
      if (num) num.value = String(v).replace(".", ",");
      if (rg) rg.value = v;
    } else if (p.tipo === "escolha") el.value = JSON.stringify(v);
    else if (p.tipo === "cor" || p.tipo === "forma") {
      for (const r of form.querySelectorAll('input[type=radio][name="' + chave + '"]')) r.checked = String(r.value).toUpperCase() === String(v).toUpperCase();
    } else el.value = v;
    contar(chave);
  }
}
function contar(chave) {
  const c = form.querySelector('[data-contador="' + chave + '"]'), p = params.get(chave), el = form.elements[chave];
  if (c && p && el) c.textContent = [...(el.value || "")].length + "/" + p.max_len;
}

// ------------------------------------------------------------------ situação na barra de baixo
function status(texto, tipo = "ok", html = false) {
  statusEl.innerHTML = "";
  const dot = document.createElement("span"); dot.className = "m3d-dot " + tipo;
  const s = document.createElement("span");
  if (html) s.innerHTML = texto; else s.textContent = texto;
  statusEl.append(dot, s);
}
function marcarSalvo(sim, rotulo) {
  salvo = sim;
  savestate.textContent = sim ? (rotulo || "Salvo") : "Não salvo";
  savestate.classList.toggle("o-badge-ok", sim);
  savestate.classList.toggle("o-badge-wait", !sim);
}
function sobreposicao(html, papel = "status") {
  if (!html) { over.hidden = true; return; }
  over.hidden = false; over.setAttribute("role", papel); over.innerHTML = html;
}
function ligarVistas(sim) { for (const b of document.querySelectorAll("[data-view]")) b.disabled = !sim; }
// Marcas de tempo da primeira prévia (mini-E0): performance.getEntriesByType("mark") mostra as etapas.
function marcar(nome, detalhe) { try { performance.mark(nome, { detail: detalhe || null }); } catch (_e) { /* navegador antigo */ } }
function hora() { return new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" }); }
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ------------------------------------------------------------------ erros nos campos
function limparErros() {
  for (const e of form.querySelectorAll(".m3d-f-err")) e.remove();
  for (const e of form.querySelectorAll("[aria-invalid]")) { e.removeAttribute("aria-invalid"); e.removeAttribute("aria-errormessage"); }
}
// O erro do motor fala da parte; o campo é o parâmetro de texto (texto que não cabe) ou o citado na expressão.
function campoDoErro(e) {
  if (e.chave && params.has(e.chave)) return e.chave;
  const v = e.valores || {};
  if (v.campo && params.has(v.campo)) return v.campo;
  if (v.ref && params.has(v.ref)) return v.ref;
  if (e.parte && ["texto_nao_cabe", "letra_sem_desenho", "fonte_indisponivel"].includes(e.codigo)) {
    const parte = (D.receita.partes || []).find((p) => p.id === e.parte);
    const refs = JSON.stringify(parte || {}).match(/"\$([a-z][a-z0-9_]*)"/g) || [];
    const tipoQuer = e.codigo === "fonte_indisponivel" ? "fonte" : "texto";
    for (const r of refs) { const k = r.slice(2, -1); if (params.get(k) && params.get(k).tipo === tipoQuer) return k; }
  }
  return null;
}
function textoDoErro(e, chave) {
  const v = e.valores || {}, p = chave ? params.get(chave) : null;
  if (e.codigo === "texto_nao_cabe") {
    const tem = p ? [...String(lerCampo(chave) || "")].length : null;
    return "<b>Texto longo demais para esta medida.</b> Cabem até " + v.letras_max + " letras" + (tem ? " (o texto tem " + tem + ")" : "") + ". Encurte o texto, escolha uma fonte mais estreita ou aumente a peça.";
  }
  if (e.codigo === "letra_sem_desenho") return "<b>Esta fonte não tem desenho para: " + esc(v.letras || "") + ".</b> Tire esse caractere ou troque a fonte.";
  if (e.codigo === "valor_fora_do_limite" && p) return "<b>Fora do limite.</b> Use de " + fmt.format(p.min) + " a " + fmt.format(p.max) + (p.unidade && p.unidade !== "—" ? " " + esc(p.unidade) : "") + ".";
  if (e.codigo === "valor_invalido" && p && (p.tipo === "numero" || p.tipo === "inteiro")) return "<b>Digite um número.</b> De " + fmt.format(p.min) + " a " + fmt.format(p.max) + ".";
  return "<b>" + esc(e.mensagem || e.codigo) + "</b>";
}
function mostrarErros(erros) {
  limparErros();
  const porCampo = new Map(), gerais = [];
  for (const e of erros) { const k = campoDoErro(e); if (k) { if (!porCampo.has(k)) porCampo.set(k, e); } else gerais.push(e); }
  for (const [k, e] of porCampo) {
    const box = form.querySelector('[data-campo="' + k + '"]');
    if (!box) { gerais.push(e); continue; }
    const det = box.closest("details"); if (det) det.open = true;
    const div = document.createElement("div");
    div.className = "m3d-f-err"; div.id = "err-" + k; div.setAttribute("role", "alert");
    div.innerHTML = '<svg class="m3d-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4m0 3v.5"/></svg><span>' + textoDoErro(e, k) +
      '<small class="m3d-code">Campo ' + esc((params.get(k) || {}).rotulo || k) + (e.parte ? " · parte " + esc(e.parte) : "") + " · código " + esc(e.codigo) + "</small></span>";
    box.append(div);
    for (const inp of box.querySelectorAll("input:not([type=range]), select")) { inp.setAttribute("aria-invalid", "true"); inp.setAttribute("aria-errormessage", div.id); }
  }
  const nomes = [...porCampo.keys()].filter((k) => form.querySelector('[data-campo="' + k + '"]')).map((k) => "<b>" + esc(params.get(k).rotulo) + "</b>");
  if (nomes.length) status("Corrija " + nomes.length + (nomes.length > 1 ? " campos" : " campo") + " para gerar: " + nomes.join(", ") + ".", "err", true);
  else if (gerais.length) status("Não deu para gerar: " + (gerais[0].mensagem || gerais[0].codigo) + " (código " + gerais[0].codigo + ")", "err");
}

// ------------------------------------------------------------------ motor (worker)
function suporta() { return typeof WebAssembly === "object" && typeof Worker === "function"; }
function criarWorker() {
  worker = new Worker(D.motor + "worker.js", { type: "module" });
  prontoMotor = false;
  worker.onmessage = (ev) => receber(ev.data);
  worker.onerror = (ev) => { ev.preventDefault && ev.preventDefault(); falhaMotor("O motor 3D parou com um erro" + (ev.message ? ": " + ev.message : ".")); };
  // A8: o worker já recebe a receita e os valores para baixar as fontes da primeira geração junto com o wasm
  worker.postMessage({ tipo: "iniciar", fontes: D.fontes, receita: D.receita, valores: lerValores() });
}
function falhaMotor(texto) {
  clearTimeout(limiteTimer);
  emAndamento = null;
  status(texto, "err");
  btnGerar.disabled = false; btnGerar.textContent = "Gerar 3D";
}
function receber(m) {
  if (m.tipo === "pronto") {
    prontoMotor = true;
    btnGerar.disabled = false;
    marcar("m3d:motor-pronto", { etapas: m.etapas, recursos: m.recursos, origem: m.origem });
    // B1: só a primeira carga da página gera sozinha. Depois de um estouro de tempo o worker novo só libera o botão:
    // a mesma receita pesada não é repetida sem a pessoa pedir.
    if (autoNoPronto) { autoNoPronto = false; gerar(); }
    return;
  }
  if (m.tipo === "falha") { falhaMotor("Não deu para gerar: " + m.mensagem); return; }
  if (m.tipo !== "resultado" || !emAndamento || m.id !== emAndamento.id) return;
  clearTimeout(limiteTimer);
  const pedido = emAndamento; emAndamento = null;
  btnGerar.textContent = "Gerar 3D"; btnGerar.disabled = false;
  document.getElementById("m3d-view").classList.remove("m3d-gen");
  if (modo === "auto" && pedido.auto) {
    lentas = m.ms > D.limite_auto_ms ? lentas + 1 : 0;
    if (lentas >= 2) { mudarModo("botao", "A prévia automática ficou lenta neste aparelho: agora ela gera quando você tocar em Gerar 3D."); }
  }
  if (pendente && modo === "auto") { pendente = false; agendar(0); }
  if (!m.ok) { mostrarErros(m.erros || []); return; }
  limparErros();
  ultimo = m; ultimosValoresGerados = JSON.stringify(pedido.valores);
  if (!primeiroQuadro) marcar("m3d:primeira-geracao", { ms: m.ms, ms_fontes: m.ms_fontes });
  visorPronto.then(() => mostrarResultado(m));
}
function mostrarResultado(m) {
  atualizarBaixar();
  const med = m.resumo.medidas_mm.map((x) => fmt1.format(x)).join(" × ") + " mm";
  dims.textContent = med;
  const resumo = m.partes.length + (m.partes.length > 1 ? " partes" : " parte") + " · " + fmt.format(m.resumo.triangulos) + " triângulos";
  if (semWebgl) { mostrarResumoSemWebgl(m, med); status("Gerado · " + resumo + " · prévia indisponível neste navegador", "ok"); return; }
  sobreposicao(null);
  canvas.hidden = false; $("m3d-hint").hidden = false;
  if (visor) { visor.ajustarTamanho(); visor.mostrar(m.partes); ligarVistas(true); }
  if (!primeiroQuadro) {
    primeiroQuadro = true;
    const fim = () => marcar("m3d:primeiro-quadro");
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(fim); else fim();
  }
  if (modo === "auto") status("Prévia automática · atualizada às " + hora() + " · " + resumo, "ok");
  else status("Pronto · " + resumo + " · gerado às " + hora(), "ok");
}
function gerar(auto = false) {
  if (!prontoMotor) return;
  const valores = lerValores();
  if (emAndamento) { pendente = true; return; }
  const id = ++seq;
  emAndamento = { id, valores, auto };
  atualizarBaixar();
  btnGerar.disabled = true; btnGerar.textContent = "Gerando…";
  document.getElementById("m3d-view").classList.add("m3d-gen");
  if (!ultimo) status("Gerando o modelo 3D…", "wait");
  else if (modo === "auto") status("Prévia automática · atualizando…", "wait");
  else status("Gerando o modelo 3D… Você pode continuar ajustando.", "wait");
  worker.postMessage({ tipo: "gerar", id, receita: D.receita, valores, bloqueados: D.bloqueados });
  limiteTimer = setTimeout(() => {
    if (!emAndamento || emAndamento.id !== id) return;
    worker.terminate();
    mudarModo("botao", null);
    falhaMotor("A geração passou de " + Math.round(D.tempo_limite_ms / 1000) + " s e foi interrompida. Ajuste as medidas ou o texto e toque em Gerar 3D.");
    // B1: nada volta a gerar sozinho; o botão volta quando o worker novo avisar que está pronto
    autoNoPronto = false; pendente = false; clearTimeout(timer);
    criarWorker();
    btnGerar.disabled = true;
  }, D.tempo_limite_ms);
}
function agendar(ms = 250) {
  clearTimeout(timer);
  if (modo === "auto") timer = setTimeout(() => gerar(true), ms);
}
function mudarModo(novo, aviso) {
  modo = novo;
  autotag.hidden = modo !== "auto";
  btnGerar.hidden = modo === "auto";
  if (aviso) status(aviso, "info");
}

// ------------------------------------------------------------------ desfazer / refazer
function foto() { return JSON.stringify(lerValores()); }
let atual = null;
function registrar() {
  const f = foto();
  if (f === atual) return;
  if (atual !== null) { historico.push(atual); if (historico.length > 100) historico.shift(); futuro = []; }
  atual = f;
  $("m3d-desfazer").disabled = !historico.length; $("m3d-refazer").disabled = !futuro.length;
}
function voltarPara(f) {
  escreverValores(JSON.parse(f)); atual = f;
  $("m3d-desfazer").disabled = !historico.length; $("m3d-refazer").disabled = !futuro.length;
  mudou(false);
}
function desfazer() { if (historico.length) { futuro.push(atual); voltarPara(historico.pop()); } }
function refazer() { if (futuro.length) { historico.push(atual); voltarPara(futuro.pop()); } }

function mudou(registra = true, chave = null) {
  if (registra) registrar();
  marcarSalvo(false);
  atualizarBaixar();
  if (modo === "auto") agendar();
  else if (ultimosValoresGerados && ultimosValoresGerados !== JSON.stringify(lerValores())) {
    const p = chave && params.get(chave);
    status((p ? "Você mudou " + p.rotulo.toLowerCase() + ". " : "Você mudou os ajustes. ") + "Gere de novo para ver a versão nova.", "info");
  }
}

// ------------------------------------------------------------------ eventos do formulário
form.addEventListener("input", (ev) => {
  const t = ev.target;
  if (!t.name && !t.dataset.par) return;
  if (t.name && t.name.startsWith("__")) { if (t.name === "__nome") marcarSalvo(false); return; }
  if (t.type === "range") {
    const num = form.querySelector("#n-" + CSS.escape(t.dataset.par));
    if (num) num.value = String(t.value).replace(".", ",");
    mudou(true, t.dataset.par);
    return;
  }
  if (t.inputMode === "decimal") {
    const v = lerCampo(t.name), rg = form.querySelector('input[type=range][data-par="' + t.name + '"]');
    if (rg && Number.isFinite(v)) rg.value = v;
  }
  contar(t.name);
  mudou(true, t.name);
});
form.addEventListener("change", (ev) => {
  const t = ev.target;
  if (t.name === "__variante") { aplicarVariante(t.value); return; }
  if (t.name === "__preset") { aplicarPreset(t.value); return; }
  if (t.name && !t.name.startsWith("__") && (t.type === "radio" || t.type === "checkbox" || t.tagName === "SELECT")) mudou(true, t.name);
});
form.addEventListener("click", (ev) => {
  const q = ev.target.closest(".m3d-q");
  if (!q) return;
  const tip = $(q.getAttribute("aria-controls"));
  const abrir = q.getAttribute("aria-expanded") !== "true";
  for (const outro of form.querySelectorAll('.m3d-q[aria-expanded="true"]')) { outro.setAttribute("aria-expanded", "false"); $(outro.getAttribute("aria-controls")).hidden = true; }
  q.setAttribute("aria-expanded", String(abrir)); if (tip) tip.hidden = !abrir;
});
document.addEventListener("keydown", (ev) => {
  const k = ev.key.toLowerCase();
  if ((ev.ctrlKey || ev.metaKey) && k === "z") { ev.preventDefault(); if (ev.shiftKey) refazer(); else desfazer(); return; }
  if ((ev.ctrlKey || ev.metaKey) && k === "s") { ev.preventDefault(); salvar(); return; }
  if (document.activeElement === canvas && visor) {
    const mapa = { c: "cima", f: "frente", 0: "centro", "+": "mais", "=": "mais", "-": "menos" };
    if (mapa[ev.key]) { ev.preventDefault(); visor.vista(mapa[ev.key]); }
  }
});
$("m3d-desfazer").addEventListener("click", desfazer);
$("m3d-refazer").addEventListener("click", refazer);
btnGerar.addEventListener("click", () => gerar(false));
for (const b of document.querySelectorAll("[data-view]")) b.addEventListener("click", () => visor && visor.vista(b.dataset.view));

function aplicarVariante(id) {
  const atualVar = (D.variantes || []).find((v) => v.id === id);
  if (atualVar && atualVar.valores) escreverValores(atualVar.valores);
  D.variante_id = id || null;
  mudou(true);
}

// ------------------------------------------------------------------ ajustes salvos (D22)
let ajustes = D.ajustes || [];
function aplicarPreset(id) {
  const a = ajustes.find((x) => x.id === id);
  $("m3d-preset-excluir").hidden = !(a && a.pode_editar);
  if (!a) return;
  escreverValores({ ...D.padroes, ...(a.valores || {}) });
  mudou(true);
}
function preencherPresets(selecionar) {
  const sel = $("f-preset");
  sel.innerHTML = '<option value="">Escolha um ajuste salvo…</option>' + ajustes.map((a) =>
    '<option value="' + esc(a.id) + '">' + (a.padrao_da_casa ? "Padrão da empresa: " : "") + esc(a.nome) + (a.bloqueado ? " 🔒" : "") + "</option>").join("");
  if (selecionar) sel.value = selecionar;
  $("m3d-preset-excluir").hidden = !(ajustes.find((x) => x.id === sel.value) || {}).pode_editar;
  const casa = ajustes.find((a) => a.padrao_da_casa);
  D.casa = casa ? casa.valores : null;
}
async function postJson(url, corpo) {
  let r;
  try {
    r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(corpo || {}), credentials: "same-origin" });
  } catch (_e) { // A7: sem conexão com o servidor (o fetch lança TypeError): mensagem e o botão volta
    return { ok: false, rede: true, mensagem: "Sem conexão com o servidor: nada foi salvo. Seus ajustes continuam na tela; tente de novo." };
  }
  let dados = {};
  try { dados = await r.json(); } catch (_e) { dados = { ok: false, mensagem: "Resposta inesperada do servidor (" + r.status + ")." }; }
  if (!r.ok && dados.ok === undefined) dados.ok = false;
  return dados;
}
$("m3d-preset-salvar").addEventListener("click", () => { $("m3d-preset-novo").hidden = false; $("f-preset-nome").focus(); });
$("m3d-preset-cancelar").addEventListener("click", () => { $("m3d-preset-novo").hidden = true; });
$("m3d-preset-confirmar").addEventListener("click", async () => {
  const nome = $("f-preset-nome").value.trim();
  if (!nome) { $("f-preset-nome").focus(); return; }
  const corpo = { nome, valores: lerValores(), escopo: ($("f-preset-escopo") || {}).value || "meu", bloqueado: !!($("f-preset-cadeado") || {}).checked };
  const r = await postJson(D.urls.presets, corpo);
  if (!r.ok) { status(r.mensagem || "Não deu para salvar o ajuste.", "err"); return; }
  ajustes = r.ajustes; preencherPresets(r.ajuste.id);
  $("m3d-preset-novo").hidden = true; $("f-preset-nome").value = "";
  status("Ajuste “" + nome + "” salvo.", "ok");
});
$("m3d-preset-excluir").addEventListener("click", async () => {
  const id = $("f-preset").value, a = ajustes.find((x) => x.id === id);
  if (!a || !window.confirm("Excluir o ajuste “" + a.nome + "”?")) return;
  const r = await postJson(D.urls.excluir_preset + encodeURIComponent(id) + "/excluir", {});
  if (!r.ok) { status(r.mensagem || "Não deu para excluir o ajuste.", "err"); return; }
  ajustes = ajustes.filter((x) => x.id !== id); preencherPresets("");
  status("Ajuste excluído.", "ok");
});
$("m3d-restaurar").addEventListener("click", () => {
  // A14: mesma ordem da abertura (receita, Padrão da empresa, variante padrão) e o seletor de variante volta junto
  const vp = (D.variantes || []).find((v) => v.padrao) || null;
  escreverValores({ ...D.padroes, ...(D.casa || {}), ...((vp && vp.valores) || {}) });
  $("f-preset").value = "";
  const sv = $("f-variante");
  if (sv) sv.value = vp ? vp.id : "";
  D.variante_id = vp ? vp.id : null;
  mudou(true);
});

// ------------------------------------------------------------------ salvar projeto
async function salvar() {
  const corpo = { nome: $("f-projeto").value, valores: lerValores(), variante_id: ($("f-variante") || {}).value || null, modelo_id: D.modelo.id };
  for (const [k, v] of Object.entries(corpo.valores)) if (typeof v === "number" && !Number.isFinite(v)) { mostrarErros([{ chave: k, codigo: "valor_invalido", mensagem: "Valor inválido." }]); return; }
  const btn = $("m3d-salvar"); btn.disabled = true;
  let r;
  try { r = await postJson(projeto ? D.urls.projeto + encodeURIComponent(projeto.id) : D.urls.criar, corpo); } finally { btn.disabled = false; }
  if (!r.ok) { if (r.erros && r.erros.length) mostrarErros(r.erros); else status(r.mensagem || "Não deu para salvar.", "err"); return; }
  if (!projeto) { projeto = { id: r.id, estado: r.estado }; history.replaceState(history.state, "", r.url); }
  marcarSalvo(true, r.estado_rotulo || "Salvo");
  status("Projeto salvo às " + hora() + ".", "ok");
  enviarMiniatura(projeto.id);
}
// E4b: miniatura da última prévia, guardada no projeto ao salvar. Sem prévia (sem WebGL) ou se falhar, a lista mostra o
// ícone do modelo; nada disso trava o Salvar.
async function enviarMiniatura(id) {
  if (!visor || !visor.miniatura || !ultimo || !D.urls.projeto) return;
  try {
    const blob = await visor.miniatura();
    if (!blob || blob.size > 50 * 1024) return;
    await fetch(D.urls.projeto + encodeURIComponent(id) + "/miniatura", { method: "POST", body: blob, credentials: "same-origin",
      headers: { "Content-Type": blob.type } });
  } catch (_e) { /* a miniatura é opcional */ }
}
$("m3d-salvar").addEventListener("click", salvar);

// ------------------------------------------------------------------ Baixar (E4a)
// Liberado quando a última geração bate com os campos (D19). Salva o projeto (a exportação é registrada nele) e abre a
// tela de exportação, que gera de novo na qualidade final e monta o arquivo no navegador.
const btnBaixar = $("m3d-baixar");
function atualizarBaixar() {
  const ok = !!ultimo && !emAndamento && ultimosValoresGerados === JSON.stringify(lerValores());
  btnBaixar.disabled = !ok;
  btnBaixar.setAttribute("aria-disabled", ok ? "false" : "true");
  btnBaixar.title = ok ? "Baixar em 3MF, STL ou OBJ" : "Gere o modelo com os ajustes atuais para baixar";
}
btnBaixar.addEventListener("click", async () => {
  if (btnBaixar.disabled) return;
  if (!projeto || !salvo) { await salvar(); if (!projeto || !salvo) return; }
  salvo = true;
  location.href = D.urls.projeto + encodeURIComponent(projeto.id) + "/exportar";
});
const descartar = document.querySelector("[data-descartar]");
if (descartar) descartar.addEventListener("click", (ev) => { if (!salvo && !window.confirm("Sair sem salvar as mudanças?")) ev.preventDefault(); else salvo = true; });
window.addEventListener("beforeunload", (ev) => { if (!salvo && historico.length) { ev.preventDefault(); ev.returnValue = ""; } });

// ------------------------------------------------------------------ sem internet / sem WebGL
function conexao() { $("m3d-offline").hidden = navigator.onLine; }
window.addEventListener("online", conexao); window.addEventListener("offline", conexao); conexao();
function mostrarResumoSemWebgl(m, med) {
  const nomeCor = (hex) => { const r = form.querySelector('input[type=radio][value="' + String(hex).toUpperCase() + '"]'); return r ? r.dataset.nome : hex; };
  const partes = m.partes.map((p) => '<span class="m3d-sw" style="background:' + esc(p.cor) + '"></span>' + esc(p.nome) + ", " + esc((nomeCor(p.cor) || "").toLowerCase())).join(" · ");
  const textos = [...params.values()].filter((p) => p.tipo === "texto").map((p) => "“" + esc(m.valores[p.chave] || "") + "”").join(", ");
  sobreposicao('<div class="m3d-nowebgl-card" role="region" aria-label="Resumo do modelo"><h3>Sem prévia girável neste navegador</h3><p>Falta WebGL (aceleração gráfica desligada ou sem suporte). Dá para ajustar, gerar e salvar sem a prévia girável. Confira o resumo abaixo.</p>' +
    '<dl class="m3d-dl"><dt>Medidas</dt><dd>' + esc(med) + "</dd><dt>Partes</dt><dd>" + partes + "</dd>" + (textos ? "<dt>Texto</dt><dd>" + textos + "</dd>" : "") + "</dl>" +
    '<p class="m3d-note">Para ver a prévia: no Chrome, Configurações › Sistema › ligue “Usar aceleração gráfica” e reabra a página.</p></div>', "region");
  over.classList.add("m3d-nowebgl");
}

// ------------------------------------------------------------------ início
async function iniciar() {
  registrar();
  mudarModo(modo, null);
  btnGerar.hidden = modo === "auto";
  if (!suporta()) {
    sobreposicao('<span class="m3d-over-ico m3d-over-err"></span><b>Este navegador não consegue gerar o modelo</b><p>Use Chrome, Edge, Firefox ou Safari atualizados. O editor precisa de WebAssembly e Web Worker, que este navegador não tem.</p><p class="m3d-note">Seus ajustes podem ser salvos no projeto; abra em outro navegador para gerar.</p>', "alert");
    status("Navegador não suportado: falta WebAssembly ou Web Worker. Não é possível gerar aqui.", "err");
    btnGerar.disabled = true;
    return;
  }
  status("Carregando o motor 3D… Só demora assim na primeira vez.", "wait");
  marcar("m3d:inicio");
  // A8: o worker (wasm, esquema e fontes) e a prévia (three.js) carregam em paralelo; o resultado espera o visor
  criarWorker();
  visorPronto = import(D.estatico + "visor.js").then((mod) => mod.criarVisor(canvas, D.motor)).catch(() => null)
    .then((v) => { visor = v; semWebgl = !v; marcar("m3d:visor-pronto"); return v; });
}
iniciar();

// Celular: o rodapé (status e Baixar) fica fixo embaixo; a área do editor ganha folga igual à altura dele.
(function folgaDoRodape() {
  const rodape = document.querySelector(".m3d-stage-foot");
  const area = document.querySelector(".m3d-editor");
  if (!rodape || !area) return;
  const medir = () => {
    const fixo = getComputedStyle(rodape).position === "fixed";
    area.style.setProperty("--m3d-rodape-h", fixo ? Math.ceil(rodape.getBoundingClientRect().height) + "px" : "0px");
  };
  medir();
  if (typeof ResizeObserver === "function") new ResizeObserver(medir).observe(rodape);
  window.addEventListener("resize", medir);
})();
