(function () {
  "use strict";
  if (window.mooduoEdicaoLote) return;
  window.mooduoEdicaoLote = true;

  function contexto() {
    return document.querySelector("[data-bulk-editor-data]");
  }
  function marcados() {
    return Array.from(document.querySelectorAll("#bulk-form input[name=ids]:checked")).map(b => b.value);
  }
  function erro(editor, msg) {
    const e = editor.querySelector("[data-bulk-error]");
    e.hidden = !msg;
    e.textContent = msg || "";
  }
  function preencher(editor, nome) {
    const data = contexto();
    const holder = editor.querySelector("[data-bulk-value]");
    holder.replaceChildren();
    const tpl = Array.from(data.querySelectorAll("template[data-bulk-field]")).find(t => t.dataset.bulkField === nome);
    if (tpl) {
      holder.append(tpl.content.cloneNode(true));
      const rel = holder.querySelector(".o-rel");
      if (rel) {
        delete rel.dataset.create;
        delete rel.dataset.novo;
      }
    }
    const botao = editor.querySelector("[data-bulk-clear-field]");
    botao.hidden = !tpl || tpl.dataset.bulkRequired === "1";
    editor.querySelector("[data-bulk-preview]").disabled = !tpl;
    erro(editor, "");
  }
  function abrir(alvo, campo) {
    const data = contexto();
    if (!data || !marcados().length) return;
    const anterior = document.querySelector("[data-bulk-editor]");
    if (anterior) anterior.remove();
    const fragmento = data.querySelector("[data-bulk-editor-template]").content.cloneNode(true);
    const editor = fragmento.querySelector("[data-bulk-editor]");
    const local = alvo.closest("td") || data.querySelector("[data-bulk-place]");
    local.append(fragmento);
    const all = editor.querySelector("[data-bulk-scope-all]");
    const total = Number(data.dataset.bulkTotal);
    all.hidden = !(total > marcados().length && total <= Number(data.dataset.bulkLimit));
    all.disabled = all.hidden;
    const select = editor.querySelector("[data-bulk-choose-field]");
    if (campo) select.value = campo;
    preencher(editor, select.value);
    (editor.querySelector(".o-rel-input, [data-bulk-option]") || select).focus();
  }
  async function enviar(body) {
    const data = contexto();
    if (!data) throw new Error("A lista mudou. Selecione novamente.");
    const url = new URL(data.dataset.bulkUrl, window.location.origin);
    url.search = window.location.search;
    const resp = await fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: {"Content-Type": "application/json", "Accept": "application/json"},
      body: JSON.stringify(body)
    });
    const result = await resp.json().catch(() => ({}));
    if (!resp.ok || !result.ok) throw new Error(result.error || "Não foi possível concluir. Atualize a lista.");
    return result;
  }
  async function revisar(editor, limpar) {
    if (editor.dataset.busy) return;
    const data = contexto();
    if (!data) return;
    const nome = editor.querySelector("[data-bulk-choose-field]").value;
    const scope = editor.querySelector("[data-bulk-scope]").value;
    const holder = editor.querySelector("[data-bulk-value]");
    const option = holder.querySelector("[data-bulk-option]");
    const ids = Array.from(holder.querySelectorAll('input[type="hidden"][name="bulk_val"]')).map(i => i.value).filter(Boolean);
    const isMany = !!holder.querySelector('[data-rel="many2many"]');
    const valor = limpar ? null : (option ? option.value : (isMany ? ids : ids[0]));
    if (!nome || (!limpar && (valor === undefined || !valor || (Array.isArray(valor) && !valor.length)))) {
      erro(editor, "Escolha um valor da lista ou use Limpar campo.");
      return;
    }
    editor.dataset.busy = "1";
    erro(editor, "");
    const selecao = marcados();
    try {
      const r = await enviar({action: "preview", field: nome, scope: scope, value: valor, clear: limpar,
        ids: selecao, count: Number(data.dataset.bulkTotal)});
      if (!editor.isConnected || JSON.stringify(selecao) !== JSON.stringify(marcados())) return;
      const modal = data.querySelector("[data-bulk-confirm]");
      modal.dataset.bulkToken = r.token;
      modal.querySelector("[data-bulk-confirm-summary]").textContent =
        "Alterar " + r.field + " para “" + r.value + "” em " + r.count + " registro(s)?";
      modal.querySelector("[data-bulk-confirm-scope]").textContent = r.scope === "all" ?
        "Todos os resultados desta busca, incluindo as outras páginas." : "Somente os registros que você marcou.";
      modal.querySelector("[data-bulk-confirm-tags]").hidden = !r.replace_tags;
      const alerta = modal.querySelector("[data-bulk-apply-error]");
      alerta.hidden = true;
      alerta.textContent = "";
      modal.querySelector("[data-bulk-apply]").disabled = false;
      modal.showModal();
      modal.querySelector("[data-bulk-cancel]").focus();
    } catch (e) {
      erro(editor, e.message);
    } finally {
      delete editor.dataset.busy;
    }
  }
  document.addEventListener("change", e => {
    const editor = e.target.closest && e.target.closest("[data-bulk-editor]");
    if (editor && e.target.matches("[data-bulk-choose-field]")) preencher(editor, e.target.value);
    if (e.target.closest && e.target.closest("#bulk-form input[name=ids], #bulk-form [data-select-all]")) {
      const aberto = document.querySelector("[data-bulk-editor]");
      if (aberto) aberto.remove();
    }
  });
  window.addEventListener("keydown", e => {
    const editor = e.target.closest && e.target.closest("[data-bulk-editor]");
    if (!editor || e.key !== "Enter" || e.isComposing || e.target.matches("button, [data-bulk-choose-field], [data-bulk-scope]")) return;
    if (e.target.matches(".o-rel-input[aria-expanded=true]")) return;  // o seletor nativo usa primeiro Enter para escolher
    e.preventDefault();
    revisar(editor, false);
  }, true);
  document.addEventListener("click", async e => {
    const data = contexto();
    if (!data || !e.target.closest) return;
    const btn = e.target.closest("button");
    if (!btn) return;
    if (btn.matches("[data-bulk-open], [data-bulk-cell]")) abrir(btn, btn.dataset.bulkCell || "");
    if (btn.matches("[data-selection-clear]")) {
      const editor = document.querySelector("[data-bulk-editor]");
      if (editor) editor.remove();
    }
    const editor = btn.closest("[data-bulk-editor]");
    if (editor && btn.matches("[data-bulk-preview], [data-bulk-clear-field]")) revisar(editor, btn.matches("[data-bulk-clear-field]"));
    if (editor && btn.matches("[data-bulk-close-editor]")) editor.remove();
    const modal = btn.closest("[data-bulk-confirm]");
    if (modal && btn.matches("[data-bulk-cancel]")) modal.close();
    if (modal && btn.matches("[data-bulk-apply]") && !btn.disabled) {
      btn.disabled = true;
      const alerta = modal.querySelector("[data-bulk-apply-error]");
      try {
        const r = await enviar({action: "apply", token: modal.dataset.bulkToken});
        const aviso = "Edição em massa concluída: " + r.changed + " de " + r.count + " registro(s) alterado(s).";
        try { sessionStorage.setItem("mooduoBulkFeedback", aviso); } catch (_) { /* sem armazenamento */ }
        modal.close();
        window.location.reload();
      } catch (err) {
        alerta.textContent = err.message;
        alerta.hidden = false;
      }
    }
  });
  try {
    const msg = sessionStorage.getItem("mooduoBulkFeedback"), data = contexto();
    const avisos = data && data.querySelector("[data-bulk-feedback]");
    if (msg && avisos) {
      sessionStorage.removeItem("mooduoBulkFeedback");
      avisos.textContent = msg;
      avisos.hidden = false;
    }
  } catch (_) { /* sem armazenamento */ }
}());
