(() => {
  const compact = window.matchMedia("(max-width: 42rem)");
  const sections = document.querySelectorAll("[data-rodape-secao]");
  const fit = ({matches}) => sections.forEach((section) => { section.open = !matches; });
  fit(compact);
  compact.addEventListener("change", fit);
  // Transport-neutral, local only. No contact details, query string, ZIP, or external collector.
  const emit = (event, fields = {}) => {
    document.dispatchEvent(new CustomEvent("mooduo:commerce", {detail: {event, ...fields}}));
  };
  const product = document.querySelector("[data-shop-view-item]")?.dataset.shopViewItem;
  if (product) emit("view_item", {item_id: product});
  const page = document.querySelector("[data-shop-tela]")?.dataset.shopTela;
  if (page === "carrinho") emit("view_cart");
  document.addEventListener("submit", (event) => {
    if (event.defaultPrevented) return;
    const action = event.submitter?.value || event.target.querySelector('input[name="acao"]')?.value;
    if (event.target.id === "shop-compra" && ["guardar", "comprar"].includes(action)) {
      emit("add_to_cart_attempt", {item_id: product});
    } else if (page === "carrinho" && action === "fechar") {
      emit("checkout_submit_attempt");
    }
  });
  const forma = document.querySelector("[data-shop-forma-cotada]");
  const enviar = document.querySelector("[data-shop-enviar-pedido]");
  const aviso = document.querySelector("[data-shop-cotacao-aviso]");
  if (forma && enviar && aviso) {
    const rever = () => {
      const cotada = forma.dataset.shopFormaCotada;
      const atual = forma.selectedOptions[0];
      const precisa = (cotada || atual?.dataset.shopRequerCotacao === "1") && cotada !== forma.value;
      enviar.disabled = Boolean(precisa);
      aviso.textContent = precisa ? "Confira o preço para a forma escolhida." :
        (cotada ? "Valores calculados para a forma selecionada." : "");
    };
    rever();
    forma.addEventListener("change", rever);
  }
  const freight = document.querySelector("[data-shop-frete-valor]");
  const total = document.querySelector("[data-shop-total-valor]");
  if (!freight || !total) return;
  const refresh = () => {
    const choice = document.querySelector("input[data-shop-frete]:checked");
    if (!choice) return;
    freight.textContent = choice.dataset.shopFrete;
    total.textContent = choice.dataset.shopTotal;
  };
  refresh();
  document.querySelectorAll("input[data-shop-frete]").forEach((option) => option.addEventListener("change", refresh));
})();
