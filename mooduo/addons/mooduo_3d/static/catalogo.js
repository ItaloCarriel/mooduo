// Catálogo de modelos (E4b): no celular as famílias são um seletor; trocar a família aplica o filtro (sem botão).
for (const f of document.querySelectorAll("[data-m3d-famsel]")) {
  const s = f.querySelector("select");
  if (s) s.addEventListener("change", () => f.submit());
}
// Projetos (E4b): no celular a barra de abas rola; a aba ativa abre visível (rev 1.4 §2).
function mostrarAbaAtiva() {
  const aba = document.querySelector(".m3d-tab.active");
  if (aba) { const barra = aba.parentElement; barra.scrollLeft += aba.getBoundingClientRect().left - barra.getBoundingClientRect().left - 12; }
}
mostrarAbaAtiva();
window.addEventListener("pageshow", mostrarAbaAtiva);
