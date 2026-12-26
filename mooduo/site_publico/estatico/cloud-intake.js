"use strict";
document.querySelectorAll("form.cloud-intake").forEach((form) => {
  const tipo = form.dataset.cloudTipo;
  if (!["leads", "tickets"].includes(tipo)) return;
  const botao = form.querySelector('button[type="submit"]');
  const status = form.querySelector(".cloud-intake-status");
  let sessao = null, atividade = false, terminou = false, enviada = null;
  function mensagem(texto, erro = false) {
    status.hidden = false; status.textContent = texto; status.dataset.error = erro ? "true" : "false";
  }
  async function requisitar(url, init = {}) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 12000);
    try { return await fetch(url, {...init, credentials: "same-origin", cache: "no-store", signal: ctrl.signal}); }
    finally { clearTimeout(timer); }
  }
  async function preparar() {
    try {
      const res = await requisitar("/contato/cloud/sessao/" + tipo);
      if (!res.ok) throw new Error("indisponível");
      const data = await res.json();
      if (data.consent_revision !== form.dataset.consentRevision || typeof data.csrf !== "string") {
        mensagem("A Política de privacidade mudou. Atualize esta página antes de enviar.", true); return;
      }
      sessao = data; botao.disabled = false; status.hidden = true;
    } catch (_) { mensagem("Canal de atendimento indisponível. Atualize a página e tente novamente.", true); }
  }
  form.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    if (atividade || terminou || !sessao || !form.reportValidity()) return;
    const dados = new FormData(form);
    if (dados.get("website")) { mensagem("Não foi possível validar o formulário.", true); return; }
    dados.delete("website");
    dados.set("csrf", sessao.csrf); dados.set("consent_revision", sessao.consent_revision);
    const corpo = new URLSearchParams(dados).toString();
    if (enviada !== null && enviada !== corpo) {
      mensagem("Houve um envio sem confirmação. Restaure os dados anteriores para tentar novamente ou atualize a página.", true); return;
    }
    atividade = true; botao.disabled = true; enviada = corpo; mensagem("Enviando sua solicitação…");
    try {
      const res = await requisitar(form.action, {method: "POST", headers: {"Content-Type": "application/x-www-form-urlencoded"}, body: corpo});
      const payload = await res.json();
      if (res.status === 202 && typeof payload.request_id === "string" &&
          /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(payload.request_id)) {
        terminou = true; mensagem("Solicitação recebida. Protocolo: " + payload.request_id);
      } else if (res.status === 409) {
        terminou = true; mensagem("Esta sessão já foi usada. Atualize a página para iniciar outro formulário.", true);
      } else if (res.status === 422) {
        enviada = null; mensagem("Confira os dados e o aceite. Se a sessão expirou, atualize a página.", true);
      } else if (res.status === 429) {
        mensagem("Muitas solicitações. Aguarde alguns minutos e tente novamente.", true);
      } else {
        mensagem("Não foi possível confirmar o recebimento. Tente novamente sem alterar os dados.", true);
      }
    } catch (_) { mensagem("Não foi possível confirmar o recebimento. Tente novamente sem alterar os dados.", true); }
    finally { atividade = false; if (!terminou) botao.disabled = false; }
  });
  preparar();
});
