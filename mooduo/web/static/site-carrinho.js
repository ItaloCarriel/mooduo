(() => {
    const botao = document.querySelector(".site-carrinho-topo");
    const gaveta = document.getElementById("site-carrinho-gaveta");
    if (!botao || !gaveta || typeof gaveta.showModal !== "function") return;
    botao.setAttribute("aria-haspopup", "dialog");
    botao.setAttribute("aria-controls", gaveta.id);
    botao.addEventListener("click", (event) => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
        gaveta.showModal();
        event.preventDefault();
    });
    gaveta.addEventListener("close", () => botao.focus());
    if (gaveta.hasAttribute("data-abrir")) gaveta.showModal();
})();
