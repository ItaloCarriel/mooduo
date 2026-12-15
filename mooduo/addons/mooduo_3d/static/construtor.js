// Personalizador 3D, E5a: construtor de modelos da empresa. Dados da tela: <script id="m3d-dados"> (m3d_web.construtor).
// O rascunho é uma receita do esquema v1 que pode estar incompleta. Regras: salva sozinho 2,5 s depois da última mudança
// e ao sair (revisão do Arquiteto §7); a prévia usa o mesmo worker do editor com os valores padrão; Validar roda o
// validador do servidor e depois a geração dos extremos (≤ 30 casos, tempo-limite do editor por caso); Publicar só
// depois de validar sem mudança no meio. Sem faixas: tudo na linha de situação e junto do campo.
const D = JSON.parse(document.getElementById("m3d-dados").textContent);
const $ = (id) => document.getElementById(id);
const E = D.esquema;
let R = clone(D.rascunho || {});
let variantes = D.variantes || [];
let sujo = false, salvando = null, timerSalvar = 0, timerPrevia = 0, validadoHash = null;
let worker = null, prontoMotor = false, seq = 0, esperando = new Map(), visor = null;

const ROT_FORMA = { caixa: "Caixa", cilindro: "Cilindro", esfera: "Esfera", poligono_regular: "Polígono regular", placa_arredondada: "Placa arredondada",
  estrela: "Estrela", coracao: "Coração", texto: "Texto", contorno_de_imagem: "Contorno de imagem", modelo_base: "Malha pronta" };
const ROT_OP = { mover: "Mover", girar: "Girar", escalar: "Escalar", espelhar: "Espelhar", unir: "Unir", subtrair: "Subtrair", intersectar: "Intersectar",
  furo: "Furo", argola: "Argola", relevo_texto: "Relevo de texto", relevo_imagem: "Relevo de imagem", borda: "Borda" };
const ROT_TIPO = { numero: "Número", inteiro: "Inteiro", texto: "Texto", cor: "Cor", escolha: "Escolha", booleano: "Sim ou não", fonte: "Fonte", imagem: "Imagem", forma: "Forma" };
const ROT_SECAO = { essencial: "Essencial", cores: "Cores", forma: "Forma", avancado: "Avançado" };
const ROT_ARG = (k) => ({ diametro: "Diâmetro", diametro_externo: "Diâmetro externo", diametro_interno: "Diâmetro interno", ajustar_largura: "Cabe na largura",
  posicao: "Posição", espessura: "Espessura", tamanho: "Tamanho", fonte: "Fonte", raio: "Raio", lados: "Lados", pontas: "Pontas", junta: "Junta" }[k] || (k.charAt(0).toUpperCase() + k.slice(1)).replace(/_/g, " "));
const fmt = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
// Erros que o editor já mostra ao cliente com texto próprio: na conferência dos extremos viram aviso, não seguram a publicação
// (o mesmo conjunto de motor/testes/construtor_extremos.mjs).
const AVISOS_EXTREMOS = new Set(["texto_nao_cabe", "letra_sem_desenho"]);
const ICO = { up: '<path d="M12 19V5m0 0-6 6m6-6 6 6"/>', down: '<path d="M12 5v14m0 0-6-6m6 6 6-6"/>', del: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>' };

function clone(x) { return JSON.parse(JSON.stringify(x)); }
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function hora() { return new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" }); }
function hash(o) { return JSON.stringify(o); }
function iconbtn(ico, rotulo, attrs = "") { return '<button type="button" class="m3d-iconbtn" aria-label="' + esc(rotulo) + '" title="' + esc(rotulo) + '" ' + attrs + '><svg class="m3d-ico" viewBox="0 0 24 24" aria-hidden="true">' + ICO[ico] + "</svg></button>"; }
function status(texto, tipo = "ok") { const el = $("c-status"); el.innerHTML = ""; const d = document.createElement("span"); d.className = "m3d-dot " + tipo; const s = document.createElement("span"); s.textContent = texto; el.append(d, s); }
function selo(texto, cls) { const b = $("c-salvo"); b.textContent = texto; b.className = "o-badge m3d-savestate " + cls; }

// valor digitado num campo de argumento: número, ou expressão/referência como texto ("$largura - 8")
function lerArg(v, t) {
  const s = String(v).trim();
  if (s === "") return undefined;
  if ((t === "num" || t === "int") && /^-?\d+([.,]\d+)?$/.test(s)) return Number(s.replace(",", "."));
  return s;
}
function mostrarArg(v) { return v === undefined || v === null ? "" : typeof v === "number" ? String(v) : String(v); }

// ------------------------------------------------------------------ mudanças e salvamento
function mudou(estrutura = false) {
  sujo = true; validadoHash = null;
  selo("Não salvo", "o-badge-wait");
  clearTimeout(timerSalvar); timerSalvar = setTimeout(salvar, 2500);
  clearTimeout(timerPrevia); timerPrevia = setTimeout(previa, 600);
  if (estrutura) renderTudo();
  $("c-json").value = JSON.stringify(R, null, 2);
  limites();
}
async function postJson(url, corpo, keepalive = false) {
  let r;
  try { r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(corpo || {}), credentials: "same-origin", keepalive }); }
  catch (_e) { return { ok: false, rede: true, mensagem: "Sem conexão com o servidor." }; }
  let d = {}; try { d = await r.json(); } catch (_e) { d = { ok: false, mensagem: "Resposta inesperada do servidor (" + r.status + ")." }; }
  if (!r.ok && d.ok === undefined) d.ok = false;
  return d;
}
async function salvar(keepalive = false) {
  clearTimeout(timerSalvar);
  if (!sujo) return true;
  if (salvando) { await salvando; if (!sujo) return true; }
  const corpo = { rascunho: R, base: D.modelo.base, nome: $("c-nome").value };
  const enviado = hash(R) + corpo.nome;
  selo("Salvando…", "o-badge-wait");
  salvando = postJson(D.urls.base + "/rascunho", corpo, keepalive);
  const r = await salvando; salvando = null;
  if (!r.ok) { selo("Não salvo", "o-badge-err"); status(r.rede ? "Sem conexão: o rascunho não foi salvo. Ele continua na tela; tente de novo." : r.mensagem || "Não deu para salvar o rascunho.", "err"); return false; }
  if (hash(R) + $("c-nome").value === enviado) sujo = false;
  selo(sujo ? "Não salvo" : "Rascunho salvo às " + hora(), sujo ? "o-badge-wait" : "o-badge-ok");
  return !sujo;
}
addEventListener("pagehide", () => { if (sujo) salvar(true); });
addEventListener("beforeunload", (e) => { if (sujo) { salvar(true); e.preventDefault(); e.returnValue = ""; } });

// ------------------------------------------------------------------ campos genéricos
function campo(rotulo, html, extra = "") { return '<div class="m3d-c-f ' + extra + '"><label>' + esc(rotulo) + "</label>" + html + "</div>"; }
function inputTexto(path, v, attrs = "") { return '<input type="text" data-path="' + path + '" value="' + esc(mostrarArg(v)) + '" ' + attrs + ">"; }
function select(path, v, opcoes, vazio = false) {
  return '<select data-path="' + path + '">' + (vazio ? '<option value=""></option>' : "") + opcoes.map(([val, rot]) => '<option value="' + esc(val) + '"' + (String(v) === String(val) ? " selected" : "") + ">" + esc(rot) + "</option>").join("") + "</select>";
}
function caminho(path) { return path.split(".").map((p) => (/^\d+$/.test(p) ? Number(p) : p)); }
function pegar(path) { return caminho(path).reduce((o, k) => (o == null ? undefined : o[k]), R); }
function por(path, v) {
  const ks = caminho(path); let o = R;
  for (let i = 0; i < ks.length - 1; i++) { if (o[ks[i]] == null) o[ks[i]] = typeof ks[i + 1] === "number" ? [] : {}; o = o[ks[i]]; }
  const k = ks[ks.length - 1];
  if (v === undefined) { if (Array.isArray(o)) o.splice(k, 1); else delete o[k]; } else o[k] = v;
}

// argumentos de forma ou operação, gerados do esquema
function camposArgs(base, obj, spec, partesAntes) {
  let h = "";
  for (const [k, s] of Object.entries(spec.args)) {
    const path = base + "." + k, v = obj[k], rot = ROT_ARG(k) + (s.obrig ? " *" : "");
    if (s.t === "enum") h += campo(rot, select(path + "|enum", v ?? s.padrao ?? "", s.valores.map((x) => [x, x]), !s.obrig));
    else if (s.t === "forma") h += '<div class="m3d-c-f wide"><span class="m3d-c-lbl">' + esc(ROT_ARG(k)) + "</span>" + editorForma(path, v || null, true) + "</div>";
    else if (s.t === "parte") h += campo(rot, select(path + "|parte", v ?? "", partesAntes.map((p) => [p, p]), true));
    else if (s.t === "fonte") h += campo(rot, inputTexto(path + "|" + s.t, v, 'list="c-fontes" placeholder="' + esc(s.padrao || E.fonte_padrao) + '"'));
    else h += campo(rot, inputTexto(path + "|" + s.t, v, s.padrao !== undefined ? 'placeholder="' + esc(s.padrao) + '"' : (s.min !== undefined ? 'placeholder="' + esc(s.min) + " a " + esc(s.max) + '"' : "")));
  }
  return h;
}
function editorForma(path, f, opcional = false) {
  const tipos = Object.keys(E.formas).map((t) => [t, ROT_FORMA[t] || t]);
  let h = '<div class="m3d-c-grid">' + campo("Forma" + (opcional ? "" : " *"), select(path + ".tipo|forma", f ? f.tipo : "", tipos, opcional));
  if (f && E.formas[f.tipo]) h += camposArgs(path, f, E.formas[f.tipo], []);
  return h + "</div>";
}

// ------------------------------------------------------------------ partes e operações
function renderPartes() {
  const partes = R.partes || [];
  let h = '<p class="m3d-c-intro">Cada parte vira uma cor no 3MF (até ' + E.limites.partes_exportaveis_max + " partes, " + E.limites.partes_max + " no total com as auxiliares). As operações rodam de cima para baixo. Valores com <code>$</code> vêm dos parâmetros do cliente.</p>";
  partes.forEach((p, i) => {
    const base = "partes." + i, ids = partes.slice(0, i).map((x) => x.id).filter(Boolean);
    const cor = typeof p.cor === "string" && /^#[0-9A-Fa-f]{6}$/.test(p.cor) ? p.cor : "#FFFFFF";
    h += '<section class="m3d-part" data-parte="' + esc(p.id || "") + '"><div class="m3d-part-head"><span class="m3d-sw" style="background:' + cor + '"></span><b>' + esc(p.nome || p.id || "Parte " + (i + 1)) + "</b>" +
      '<span class="m3d-push">' + iconbtn("up", "Subir a parte", 'data-acao="parte-subir" data-i="' + i + '"' + (i ? "" : " disabled")) + iconbtn("down", "Descer a parte", 'data-acao="parte-descer" data-i="' + i + '"' + (i < partes.length - 1 ? "" : " disabled")) + iconbtn("del", "Remover a parte " + (p.id || ""), 'data-acao="parte-remover" data-i="' + i + '"') + "</span></div>";
    h += '<div class="m3d-c-grid">' + campo("Identificador *", inputTexto(base + ".id|id", p.id, 'maxlength="30" pattern="[a-z][a-z0-9_]*"')) + campo("Nome", inputTexto(base + ".nome|texto", p.nome, 'maxlength="60"')) +
      campo("Cor", inputTexto(base + ".cor|cor", p.cor, 'placeholder="#RRGGBB ou $cor"')) + campo("Aparece se", inputTexto(base + ".se|num", p.se, 'placeholder="sempre"')) +
      '<div class="m3d-c-f"><span class="m3d-c-lbl">Auxiliar</span><label class="m3d-c-chk"><input type="checkbox" data-path="' + base + '.auxiliar|bool"' + (p.auxiliar ? " checked" : "") + "> Só ferramenta</label></div></div>";
    h += '<div class="m3d-c-sub">Forma</div>' + editorForma(base + ".forma", p.forma || null);
    const ops = p.operacoes || [];
    h += '<table class="m3d-ops"><tbody>';
    ops.forEach((o, j) => {
      const ob = base + ".operacoes." + j, spec = E.operacoes[o.op];
      h += '<tr data-op="' + j + '"><td class="n">' + (j + 1) + '</td><td class="op">' + esc(ROT_OP[o.op] || o.op) + '</td><td class="ac">' + iconbtn("up", "Subir " + (ROT_OP[o.op] || o.op), 'data-acao="op-subir" data-i="' + i + '" data-j="' + j + '"' + (j ? "" : " disabled")) +
        iconbtn("down", "Descer " + (ROT_OP[o.op] || o.op), 'data-acao="op-descer" data-i="' + i + '" data-j="' + j + '"' + (j < ops.length - 1 ? "" : " disabled")) + iconbtn("del", "Remover " + (ROT_OP[o.op] || o.op), 'data-acao="op-remover" data-i="' + i + '" data-j="' + j + '"') + "</td></tr>";
      h += '<tr class="m3d-c-opargs"><td colspan="3"><div class="m3d-c-grid">' + (spec ? camposArgs(ob, o, spec, ids) : "") + campo("Aparece se", inputTexto(ob + ".se|num", o.se, 'placeholder="sempre"')) + "</div></td></tr>";
    });
    h += '</tbody></table><div class="m3d-addrow"><label class="m3d-sr" for="c-addop-' + i + '">Operação</label><select id="c-addop-' + i + '">' + Object.keys(E.operacoes).map((k) => '<option value="' + k + '">' + esc(ROT_OP[k] || k) + "</option>").join("") +
      '</select><button type="button" class="m3d-link" data-acao="op-adicionar" data-i="' + i + '">+ Adicionar operação</button></div></section>';
  });
  $("c-partes").innerHTML = h + '<datalist id="c-fontes">' + D.fontes.map((f) => '<option value="' + esc(f) + '">').join("") + "</datalist>";
}

// ------------------------------------------------------------------ parâmetros do cliente
function renderParams() {
  const ps = R.parametros || [];
  let h = '<p class="m3d-c-intro">O que o cliente pode mudar no editor. Número precisa de unidade, mínimo e máximo; o padrão fica entre eles. Todo campo tem uma ajuda (o “?”). Use nas partes como <code>$chave</code>.</p>';
  ps.forEach((p, i) => {
    const b = "parametros." + i, t = p.tipo;
    h += '<section class="m3d-part" data-param="' + esc(p.chave || "") + '"><div class="m3d-part-head"><b>' + esc(p.rotulo || p.chave || "Parâmetro " + (i + 1)) + '</b><span class="o-badge o-badge-muted">' + esc(ROT_TIPO[t] || t || "") + "</span>" +
      '<span class="m3d-push">' + iconbtn("up", "Subir o parâmetro", 'data-acao="param-subir" data-i="' + i + '"' + (i ? "" : " disabled")) + iconbtn("down", "Descer o parâmetro", 'data-acao="param-descer" data-i="' + i + '"' + (i < ps.length - 1 ? "" : " disabled")) + iconbtn("del", "Remover o parâmetro " + (p.rotulo || ""), 'data-acao="param-remover" data-i="' + i + '"') + "</span></div><div class=\"m3d-c-grid\">";
    h += campo("Chave *", inputTexto(b + ".chave|id", p.chave, 'maxlength="30"')) + campo("Rótulo *", inputTexto(b + ".rotulo|texto", p.rotulo, 'maxlength="' + E.limites.rotulo_len_max + '"')) +
      campo("Tipo *", select(b + ".tipo|tipo", t, E.tipos_parametro.filter((x) => x !== "imagem" && x !== "forma").map((x) => [x, ROT_TIPO[x] || x]))) +
      campo("Seção", select(b + ".secao|texto", p.secao || "essencial", E.secoes.map((x) => [x, ROT_SECAO[x] || x])));
    if (t === "numero" || t === "inteiro") {
      h += campo("Unidade *", select(b + ".unidade|texto", p.unidade || "mm", E.unidades.map((x) => [x, x]))) + campo("Mínimo *", inputTexto(b + ".min|n", p.min)) + campo("Máximo *", inputTexto(b + ".max|n", p.max)) +
        campo("Passo", inputTexto(b + ".passo|n", p.passo)) + campo("Padrão *", inputTexto(b + ".padrao|n", p.padrao));
    } else if (t === "texto") {
      h += campo("Máximo de letras *", inputTexto(b + ".max_len|n", p.max_len)) + campo("Mínimo de letras", inputTexto(b + ".min_len|n", p.min_len)) + campo("Padrão", inputTexto(b + ".padrao|texto", p.padrao));
    } else if (t === "cor") {
      h += campo("Padrão *", '<input type="color" data-path="' + b + '.padrao|corpick" value="' + esc(/^#[0-9A-Fa-f]{6}$/.test(p.padrao || "") ? p.padrao : "#FFFFFF") + '">');
    } else if (t === "booleano") {
      h += '<div class="m3d-c-f"><span class="m3d-c-lbl">Padrão</span><label class="m3d-c-chk"><input type="checkbox" data-path="' + b + '.padrao|bool"' + (p.padrao ? " checked" : "") + "> Sim</label></div>";
    } else if (t === "escolha") {
      const txt = (p.opcoes || []).map((o) => (o.valor === o.rotulo || o.rotulo == null ? String(o.valor) : o.valor + " = " + o.rotulo)).join("\n");
      h += campo("Opções * (uma por linha: valor = rótulo)", '<textarea data-path="' + b + '.opcoes|opcoes" rows="4">' + esc(txt) + "</textarea>", "wide") + campo("Padrão *", inputTexto(b + ".padrao|escolha", p.padrao));
    } else if (t === "fonte") {
      h += campo("Padrão *", inputTexto(b + ".padrao|texto", p.padrao, 'list="c-fontes"'));
    }
    h += '<div class="m3d-c-f"><span class="m3d-c-lbl">Obrigatório</span><label class="m3d-c-chk"><input type="checkbox" data-path="' + b + '.obrigatorio|bool"' + (p.obrigatorio ? " checked" : "") + "> Sim</label></div>" +
      campo("Ajuda (o “?”) *", inputTexto(b + ".ajuda|texto", p.ajuda, 'maxlength="' + E.limites.ajuda_len_max + '"'), "wide") + "</div></section>";
  });
  $("c-params").innerHTML = h;
}
function novoParam(tipo = "numero") {
  const n = (R.parametros || []).length + 1;
  const base = { chave: "campo_" + n, rotulo: "Campo " + n, tipo, ajuda: "Explique ao cliente o que este campo muda.", secao: "essencial" };
  if (tipo === "numero") Object.assign(base, { min: 10, max: 100, padrao: 50, passo: 1, unidade: "mm" });
  return base;
}
function ajustarTipo(p) {
  for (const k of ["min", "max", "passo", "unidade", "max_len", "min_len", "opcoes", "paleta"]) if (!(E.chaves_parametro[p.tipo] || []).includes(k)) delete p[k];
  if (p.tipo === "numero" || p.tipo === "inteiro") { p.min ??= 0; p.max ??= 100; p.unidade ??= "mm"; p.padrao = typeof p.padrao === "number" ? p.padrao : p.min; }
  else if (p.tipo === "texto") { p.max_len ??= 12; p.padrao = typeof p.padrao === "string" ? p.padrao : ""; }
  else if (p.tipo === "cor") p.padrao = /^#[0-9A-Fa-f]{6}$/.test(p.padrao || "") ? p.padrao : "#FFFFFF";
  else if (p.tipo === "booleano") p.padrao = !!p.padrao;
  else if (p.tipo === "escolha") { p.opcoes ??= [{ valor: "a", rotulo: "Opção A" }, { valor: "b", rotulo: "Opção B" }]; p.padrao = p.opcoes[0].valor; }
  else if (p.tipo === "fonte") p.padrao = D.fontes.includes(p.padrao) ? p.padrao : E.fonte_padrao;
}

// ------------------------------------------------------------------ variantes (Q6)
function padroes() { const v = {}; for (const p of R.parametros || []) if (p && p.chave) v[p.chave] = p.padrao; return v; }
function renderVariantes() {
  let h = '<p class="m3d-c-intro">Variantes são combinações prontas dos parâmetros (ex.: Chaveiro 5 cm). O cliente escolhe uma no editor. Ao publicar, todas são conferidas contra a versão nova.</p><div class="m3d-part">';
  if (!variantes.length) h += '<div class="m3d-c-var"><span class="m3d-c-vval">Nenhuma variante ainda.</span></div>';
  for (const v of variantes) {
    h += '<div class="m3d-c-var"><span class="m3d-c-vnome">' + esc(v.nome) + "</span>" + (v.padrao ? '<span class="o-badge o-badge-ok">Padrão</span>' : "") + '<span class="m3d-c-vval">' + esc(Object.entries(v.valores || {}).map(([k, x]) => k + ": " + x).join(" · ")) + "</span>" +
      '<button type="button" class="m3d-link" data-acao="var-usar" data-id="' + v.id + '">Editar</button><button type="button" class="m3d-link" data-acao="var-desativar" data-id="' + v.id + '">Desativar</button></div>';
  }
  h += '</div><section class="m3d-part" id="c-var-form"><div class="m3d-part-head"><b id="c-var-titulo">Nova variante</b></div><div class="m3d-c-grid">' +
    '<div class="m3d-c-f"><label for="c-var-nome">Nome *</label><input type="text" id="c-var-nome" maxlength="80"></div><div class="m3d-c-f"><span class="m3d-c-lbl">Padrão</span><label class="m3d-c-chk"><input type="checkbox" id="c-var-padrao"> Abre primeiro</label></div>';
  for (const p of R.parametros || []) {
    if (!p || !p.chave) continue;
    h += '<div class="m3d-c-f"><label for="c-vv-' + esc(p.chave) + '">' + esc(p.rotulo || p.chave) + "</label>" + (p.tipo === "booleano" ? '<label class="m3d-c-chk"><input type="checkbox" id="c-vv-' + esc(p.chave) + '" data-vchave="' + esc(p.chave) + '" data-vtipo="bool"' + (p.padrao ? " checked" : "") + "> Sim</label>"
      : '<input type="text" id="c-vv-' + esc(p.chave) + '" data-vchave="' + esc(p.chave) + '" data-vtipo="' + esc(p.tipo) + '" value="' + esc(p.padrao) + '">') + "</div>";
  }
  h += '</div><p class="m3d-f-err" id="c-var-err" hidden></p><div class="m3d-addrow"><input type="hidden" id="c-var-id"><button type="button" class="o-btn o-btn-secondary" data-acao="var-salvar">Salvar variante</button><button type="button" class="m3d-link" data-acao="var-limpar">Limpar</button></div></section>';
  $("c-variantes").innerHTML = h;
}
function lerVariante() {
  const valores = {};
  for (const el of $("c-variantes").querySelectorAll("[data-vchave]")) {
    const t = el.dataset.vtipo;
    valores[el.dataset.vchave] = t === "bool" ? el.checked : (t === "numero" || t === "inteiro") ? Number(String(el.value).replace(",", ".")) : el.value;
  }
  return { id: $("c-var-id").value || undefined, nome: $("c-var-nome").value, padrao: $("c-var-padrao").checked, valores };
}
async function salvarVariante() {
  if (sujo && !(await salvar())) return;
  const r = await postJson(D.urls.base + "/variantes", lerVariante());
  const err = $("c-var-err");
  if (!r.ok) { err.hidden = false; err.textContent = r.erros && r.erros.length ? r.erros.map((e) => (e.chave ? e.chave + ": " : "") + e.mensagem).join(" · ") : r.mensagem; return; }
  variantes = r.variantes; validadoHash = null; renderVariantes(); status("Variante “" + r.variante.nome + "” salva às " + hora(), "ok");
}

// ------------------------------------------------------------------ eventos
function aplicarCampo(el, digitando = false) {
  const [path, t] = el.dataset.path.split("|");
  let v;
  if (t === "bool") v = el.checked || undefined;
  else if (t === "corpick") v = el.value.toUpperCase();
  else if (t === "n") { const s = el.value.trim().replace(",", "."); v = s === "" ? undefined : (isNaN(Number(s)) ? s : Number(s)); }
  else if (t === "opcoes") v = el.value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const [a, ...b] = l.split("="); const val = a.trim(), rot = b.join("=").trim(); return { valor: /^-?\d+(\.\d+)?$/.test(val) ? Number(val) : val, rotulo: rot || val }; });
  else if (t === "escolha") { const s = el.value.trim(); v = /^-?\d+(\.\d+)?$/.test(s) ? Number(s) : s; }
  else if (t === "texto" || t === "id" || t === "enum" || t === "parte" || t === "tipo" || t === "forma") v = el.value === "" ? undefined : el.value;
  else v = lerArg(el.value, t);
  if (path.endsWith(".padrao") && t === "bool") v = el.checked;
  if (t === "forma") {   // trocar a forma reinicia os argumentos
    const base = path.slice(0, -".tipo".length);
    por(base, v ? { tipo: v } : undefined);
    mudou(true); return;
  }
  por(path, v);
  if (t === "tipo") { ajustarTipo(pegar(path.slice(0, -".tipo".length))); mudou(true); return; }
  // digitando: só grava (sem redesenhar, para não tirar o foco); ao sair do campo, o id da parte redesenha os rótulos
  mudou(!digitando && t === "id");
}
document.addEventListener("change", (ev) => { const el = ev.target; if (el.dataset && el.dataset.path) aplicarCampo(el, false); });
document.addEventListener("input", (ev) => { const el = ev.target; if (el.dataset && el.dataset.path && el.type === "text") aplicarCampo(el, true); });
$("c-nome").addEventListener("input", () => { sujo = true; selo("Não salvo", "o-badge-wait"); clearTimeout(timerSalvar); timerSalvar = setTimeout(salvar, 2500); });
document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-acao]"); if (!b) return;
  const i = Number(b.dataset.i), j = Number(b.dataset.j), a = b.dataset.acao;
  const troca = (arr, x, y) => { if (y < 0 || y >= arr.length) return; [arr[x], arr[y]] = [arr[y], arr[x]]; };
  if (a === "parte-subir") troca(R.partes, i, i - 1); else if (a === "parte-descer") troca(R.partes, i, i + 1); else if (a === "parte-remover") R.partes.splice(i, 1);
  else if (a === "op-subir") troca(R.partes[i].operacoes, j, j - 1); else if (a === "op-descer") troca(R.partes[i].operacoes, j, j + 1); else if (a === "op-remover") R.partes[i].operacoes.splice(j, 1);
  else if (a === "op-adicionar") { const op = $("c-addop-" + i).value, o = { op }; for (const [k, s] of Object.entries(E.operacoes[op].args)) if (s.padrao !== undefined && s.t !== "enum") o[k] = s.padrao; (R.partes[i].operacoes ||= []).push(o); }
  else if (a === "param-subir") troca(R.parametros, i, i - 1); else if (a === "param-descer") troca(R.parametros, i, i + 1); else if (a === "param-remover") R.parametros.splice(i, 1);
  else if (a === "var-salvar") { salvarVariante(); return; }
  else if (a === "var-limpar") { renderVariantes(); return; }
  else if (a === "var-usar") { const v = variantes.find((x) => x.id === b.dataset.id); if (!v) return; $("c-var-id").value = v.id; $("c-var-nome").value = v.nome; $("c-var-padrao").checked = !!v.padrao; $("c-var-titulo").textContent = "Editar “" + v.nome + "”";
    for (const el of $("c-variantes").querySelectorAll("[data-vchave]")) { const x = (v.valores || {})[el.dataset.vchave]; if (x === undefined) continue; if (el.dataset.vtipo === "bool") el.checked = !!x; else el.value = x; } $("c-var-nome").focus(); return; }
  else if (a === "var-desativar") { const r = await postJson(D.urls.base + "/variantes/" + b.dataset.id + "/desativar", {}); if (r.ok) { variantes = r.variantes; renderVariantes(); } else status(r.mensagem || "Não deu para desativar.", "err"); return; }
  else return;
  mudou(true);
});
$("c-add-parte").addEventListener("click", () => { const n = (R.partes || []).length + 1; (R.partes ||= []).push({ id: "parte_" + n, cor: "#FFFFFF", forma: { tipo: "caixa", largura: 20, profundidade: 20, altura: 2 }, operacoes: [] }); mudou(true); });
$("c-add-param").addEventListener("click", () => { (R.parametros ||= []).push(novoParam()); mudou(true); });
for (const t of document.querySelectorAll("[data-aba]")) t.addEventListener("click", () => abrirAba(t.dataset.aba));
function abrirAba(nome) {
  for (const t of document.querySelectorAll("[data-aba]")) { const sim = t.dataset.aba === nome; t.classList.toggle("active", sim); t.setAttribute("aria-selected", String(sim)); $(t.getAttribute("aria-controls")).hidden = !sim; }
  if (nome === "json") $("c-json").value = JSON.stringify(R, null, 2);
}
$("c-json-aplicar").addEventListener("click", () => {
  const err = $("c-json-err");
  try { const novo = JSON.parse($("c-json").value); if (!novo || typeof novo !== "object" || Array.isArray(novo)) throw new Error("A receita precisa ser um objeto JSON."); R = novo; err.hidden = true; mudou(true); status("JSON aplicado às " + hora(), "ok"); }
  catch (e) { err.hidden = false; err.textContent = "JSON inválido: " + e.message; $("c-json").setAttribute("aria-invalid", "true"); }
});
const descartar = $("c-descartar");
if (descartar) descartar.addEventListener("click", async () => {
  if (!confirm("Descartar o rascunho? As mudanças que ainda não foram publicadas se perdem.")) return;
  const r = await postJson(D.urls.base + "/descartar", {}); if (r.ok) { sujo = false; location.reload(); } else status(r.mensagem || "Não deu para descartar.", "err");
});

// ------------------------------------------------------------------ erros (validador do servidor e do motor)
function mostrarErros(erros, titulo) {
  const ul = $("c-erros");
  for (const el of document.querySelectorAll(".is-err")) el.classList.remove("is-err");
  for (const el of document.querySelectorAll("[aria-invalid=true]")) el.removeAttribute("aria-invalid");
  if (!erros || !erros.length) { ul.hidden = true; ul.innerHTML = ""; return; }
  ul.hidden = false;
  ul.innerHTML = erros.slice(0, 30).map((e, k) => '<li><a href="#" data-erro="' + k + '"><b>' + esc(e.titulo || e.mensagem || e.codigo) + "</b></a>" + (e.dica ? " <span>" + esc(e.dica) + "</span>" : "") +
    '<small class="m3d-code">' + esc([e.chave, e.parte && "parte " + e.parte, e.operacao != null && "operação " + (Number(e.operacao) + 1), e.codigo, e.caso].filter(Boolean).join(" · ")) + "</small></li>").join("");
  for (const e of erros) {
    if (e.parte) { const s = document.querySelector('[data-parte="' + CSS.escape(e.parte) + '"]'); if (s) s.classList.add("is-err"); }
    if (e.chave) { const s = document.querySelector('[data-param="' + CSS.escape(e.chave) + '"]'); if (s) s.classList.add("is-err"); }
  }
  ul.onclick = (ev) => { const a = ev.target.closest("[data-erro]"); if (!a) return; ev.preventDefault(); const e = erros[Number(a.dataset.erro)];
    const alvo = (e.parte && document.querySelector('[data-parte="' + CSS.escape(e.parte) + '"]')) || (e.chave && document.querySelector('[data-param="' + CSS.escape(e.chave) + '"]'));
    if (alvo) { abrirAba(alvo.dataset.param !== undefined ? "params" : "partes"); alvo.scrollIntoView({ block: "center" }); const f = alvo.querySelector("input,select,textarea"); if (f) f.focus(); } };
  status(titulo || ("Corrija " + (erros.length === 1 ? "1 problema" : erros.length + " problemas") + " antes de publicar"), "err");
}

// ------------------------------------------------------------------ motor e prévia
function iniciarMotor() {
  if (typeof Worker !== "function" || typeof WebAssembly !== "object") { status("Este navegador não roda o motor 3D: a prévia e a conferência dos extremos ficam indisponíveis.", "err"); return; }
  worker = new Worker(D.motor + "worker.js", { type: "module" });
  worker.onmessage = (ev) => { const m = ev.data; if (m.tipo === "pronto") { prontoMotor = true; previa(); return; } const w = esperando.get(m.id); if (w) { esperando.delete(m.id); w(m); } };
  worker.onerror = (ev) => { ev.preventDefault && ev.preventDefault(); prontoMotor = false; status("O motor 3D parou com um erro.", "err"); };
  worker.postMessage({ tipo: "iniciar", fontes: D.fontes, receita: R, valores: padroes() });
}
function gerar(valores) {
  return new Promise((ok) => {
    if (!worker || !prontoMotor) { ok({ ok: false, erros: [{ codigo: "motor_indisponivel", mensagem: "Motor 3D indisponível." }] }); return; }
    const id = ++seq;
    const t = setTimeout(() => { esperando.delete(id); worker.terminate(); prontoMotor = false; iniciarMotor(); ok({ ok: false, tempo: true, erros: [{ codigo: "tempo_esgotado", mensagem: "A geração passou do tempo-limite (" + fmt.format(D.tempo_limite_ms / 1000) + " s)." }] }); }, D.tempo_limite_ms);
    esperando.set(id, (m) => { clearTimeout(t); ok(m); });
    worker.postMessage({ tipo: "gerar", id, receita: R, valores, bloqueados: [] });
  });
}
async function previa() {
  clearTimeout(timerPrevia);
  if (!prontoMotor) return;
  status("Gerando a prévia…", "wait");
  const m = await gerar(padroes());
  if (!m.ok) { mostrarErros(m.erros || [], "A prévia com os padrões não gera: veja os problemas"); return; }
  mostrarErros([]);
  $("c-dims").textContent = m.resumo.medidas_mm.map((x) => fmt.format(x)).join(" × ") + " mm · " + m.partes.length + (m.partes.length > 1 ? " partes" : " parte");
  if (!visor) { try { const mod = await import(D.estatico + "visor.js"); visor = await mod.criarVisor($("c-canvas"), D.motor); } catch (_e) { visor = null; } }
  if (visor) { $("c-canvas").hidden = false; $("c-over").hidden = true; visor.ajustarTamanho(); visor.mostrar(m.partes); }
  else $("c-over").textContent = "Prévia indisponível neste navegador · " + $("c-dims").textContent;
  status("Prévia com os padrões · atualizada às " + hora(), "ok");
}
$("c-gerar").addEventListener("click", previa);
function limites() {
  const ps = (R.partes || []), aux = ps.filter((p) => p && p.auxiliar).length;
  const cx = D.caixa_efetiva ? D.caixa_efetiva.map((x) => fmt.format(x)).join(" × ") + " mm" : "";
  $("c-limites").textContent = (ps.length - aux) + " de " + E.limites.partes_exportaveis_max + " partes exportáveis · " + ps.length + " de " + E.limites.partes_max + " no total · " + (R.parametros || []).length + " parâmetros" + (cx ? " · caixa máxima " + cx : "");
}

// ------------------------------------------------------------------ validar e publicar
async function validar() {
  if (sujo && !(await salvar())) return false;
  const btn = $("c-validar"); btn.disabled = true;
  status("Validando no servidor…", "wait");
  const r = await postJson(D.urls.base + "/validar", {});
  if (!r.ok) { btn.disabled = false; mostrarErros(r.erros && r.erros.length ? r.erros : [{ codigo: "erro", mensagem: r.mensagem || "Não deu para validar." }]); return false; }
  const falhas = [], avisos = [];
  if (prontoMotor) {
    for (let k = 0; k < r.casos.length; k++) {
      status("Gerando os extremos: " + (k + 1) + " de " + r.casos.length + " (" + r.casos[k].nome + ")…", "wait");
      const m = await gerar(r.casos[k].valores);
      if (!m.ok) for (const e of m.erros || []) (AVISOS_EXTREMOS.has(e.codigo) ? avisos : falhas).push({ ...e, caso: r.casos[k].nome });
    }
  }
  btn.disabled = false;
  if (falhas.length) { mostrarErros(falhas, "Com alguns valores do cliente o modelo não gera: veja os casos"); return false; }
  mostrarErros([]);
  validadoHash = hash(R);
  const aviso = avisos.length ? " · atenção: em " + avisos.length + (avisos.length > 1 ? " casos" : " caso") + " (" + [...new Set(avisos.map((a) => a.caso))].join(", ") + ") o texto não cabe ou tem letra sem desenho; o cliente verá esse aviso no editor" : "";
  status("Pronto para publicar · " + (prontoMotor ? r.casos.length + " casos gerados" : "validado no servidor (prévia indisponível)") + aviso + " · " + hora(), avisos.length ? "info" : "ok");
  return true;
}
$("c-validar").addEventListener("click", validar);
$("c-publicar").addEventListener("click", async () => {
  const btn = $("c-publicar");
  if (validadoHash !== hash(R) || sujo) { if (!(await validar())) return; }
  btn.disabled = true; status("Publicando…", "wait");
  const r = await postJson(D.urls.base + "/publicar", { base: D.modelo.base });
  if (!r.ok) { btn.disabled = false; mostrarErros(r.erros && r.erros.length ? r.erros : [{ codigo: "erro", mensagem: r.mensagem || "Não deu para publicar." }]); return; }
  status("Versão " + r.numero + " publicada às " + hora() + ". Guardando a miniatura…", "ok");
  try { if (visor) { const blob = await visor.miniatura(); if (blob) await fetch(D.urls.base + "/miniatura", { method: "POST", body: blob, headers: { "Content-Type": blob.type }, credentials: "same-origin" }); } } catch (_e) { /* a miniatura não segura a publicação */ }
  sujo = false; location.reload();
});

function renderTudo() { renderPartes(); renderParams(); renderVariantes(); }
renderTudo(); limites(); $("c-json").value = JSON.stringify(R, null, 2);
iniciarMotor();
