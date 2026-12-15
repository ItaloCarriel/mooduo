/* Edição de mídia sem descartar descrição e publicação ainda não salvas. */
(function () {
  "use strict";
  function ajustar(campo) {
    campo.style.height = "auto";
    campo.style.height = Math.min(256, Math.max(54, campo.scrollHeight + 2)) + "px";
  }
  function visualizar(slot, valor) {
    const p = slot.querySelector("[data-produto-preview]");
    p.replaceChildren();
    slot.querySelector("[data-produto-remover]").hidden = !valor;
    if (!valor) {
      const mais = document.createElement("span");
      mais.className = "produto-loja__mais";
      mais.setAttribute("aria-hidden", "true");
      mais.textContent = "+";
      p.append(mais);
      return;
    }
    const video = valor.tipo === "video";
    const midia = document.createElement(video ? "video" : "img");
    midia.src = valor.url;
    if (video) {
      midia.muted = true;
      midia.playsInline = true;
      midia.preload = "metadata";
      const badge = document.createElement("span");
      badge.className = "produto-loja__video-badge";
      badge.setAttribute("aria-hidden", "true");
      badge.textContent = "▶";
      p.append(midia, badge);
    } else {
      midia.alt = "";
      midia.loading = "lazy";
      p.append(midia);
    }
  }
  function iniciar() {
    document.querySelectorAll("[data-produto-loja]").forEach(function (area) {
      if (area.classList.contains("produto-loja--js")) return;
      area.classList.add("produto-loja--js");
      const campo = area.querySelector("[data-produto-loja-descricao]");
      if (campo) {
        campo.addEventListener("input", function () { ajustar(campo); });
        campo.addEventListener("focus", function () { ajustar(campo); });
        if ("ResizeObserver" in window) {
          let anterior = 0;
          new ResizeObserver(function () {
            const largura = campo.clientWidth;
            if (largura && largura !== anterior) { anterior = largura; ajustar(campo); }
          }).observe(campo);
        }
      }
      const aviso = area.querySelector("[data-produto-aviso]");
      area.querySelectorAll("[data-produto-slot]").forEach(function (slot) {
        const inp = slot.querySelector("[data-produto-arquivo]");
        const rem = slot.querySelector("[data-produto-remover]");
        let ocupado = false;
        async function enviar(form, remover) {
          if (ocupado || (!remover && !inp.files.length)) return;
          ocupado = true;
          const dados = new FormData(form);
          inp.disabled = rem.disabled = true;
          slot.setAttribute("aria-busy", "true");
          aviso.removeAttribute("data-erro");
          aviso.textContent = remover ? "Removendo mídia…" : "Enviando mídia…";
          try {
            const r = await fetch(form.action, {method: "POST", body: dados, headers: {"Accept": "application/json"}});
            const resposta = await r.json();
            if (!r.ok) throw new Error(resposta.erro || "Não foi possível atualizar esta mídia.");
            visualizar(slot, resposta.slot);
            aviso.textContent = remover ? "Mídia removida." : "Mídia salva.";
          } catch (err) {
            aviso.setAttribute("data-erro", "");
            aviso.textContent = err instanceof SyntaxError ? "Não foi possível atualizar esta mídia." : err.message;
          } finally {
            inp.value = "";
            inp.disabled = rem.disabled = false;
            slot.removeAttribute("aria-busy");
            ocupado = false;
          }
        }
        inp.form.addEventListener("submit", function (e) { e.preventDefault(); enviar(inp.form, false); });
        inp.addEventListener("change", function () { if (inp.files.length) enviar(inp.form, false); });
        rem.form.addEventListener("submit", function (e) { e.preventDefault(); enviar(rem.form, true); });
      });
    });
  }
  document.addEventListener("DOMContentLoaded", iniciar);
  document.addEventListener("mooduo:tela", iniciar);
}());
