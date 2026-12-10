(() => {
  const main = document.querySelector("main");
  const status = document.getElementById("assinatura-status");
  const documento = document.getElementById("assinatura-documento");
  const form = document.getElementById("assinatura-form");
  const recibo = document.getElementById("assinatura-prova");
  let token = window.location.hash.slice(1);
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
    status.textContent = "Use o link completo recebido do responsável pela locação.";
    return;
  }
  window.history.replaceState(null, "", window.location.pathname);
  const enviar = async (url, dados) => {
    const resposta = await fetch(url, {
      method: "POST", credentials: "omit", cache: "no-store",
      body: new URLSearchParams({token, ...dados}),
    });
    const resultado = await resposta.json();
    if (!resposta.ok) throw new Error(resultado.erro);
    return resultado;
  };
  (async () => {
    try {
      const {texto, hash} = await enviar(main.dataset.abrir, {});
      documento.textContent = texto;
      documento.hidden = false;
      form.hidden = false;
      status.textContent = "Confira o contrato abaixo antes de assinar.";
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const botao = form.querySelector("button");
        botao.disabled = true;
        status.textContent = "Registrando assinatura…";
        try {
          const {prova} = await enviar(main.dataset.aceitar, {...Object.fromEntries(new FormData(form)), hash});
          token = "";
          form.reset();
          form.hidden = true;
          status.textContent = "Contrato assinado.";
          recibo.textContent = "Comprovante: " + prova;
          recibo.hidden = false;
        } catch (e) {
          status.textContent = e instanceof TypeError ? "Não foi possível conectar. Tente novamente." : e.message;
        } finally {
          botao.disabled = false;
        }
      });
    } catch (e) {
      status.textContent = e instanceof TypeError ? "Não foi possível conectar. Reabra o link para tentar novamente." : e.message;
    }
  })();
})();
