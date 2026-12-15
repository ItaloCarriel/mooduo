// Catálogo de modelos (E4b): no celular as famílias são um seletor; trocar a família aplica o filtro (sem botão).
for (const f of document.querySelectorAll("[data-m3d-famsel]")) {
  const s = f.querySelector("select");
  if (s) s.addEventListener("change", () => f.submit());
}
