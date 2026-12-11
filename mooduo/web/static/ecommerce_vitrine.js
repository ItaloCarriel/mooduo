// Mostra os produtos antes da lista longa de marcas no celular.
// Filtros aplicados continuam abertos, e o <details> funciona sem JavaScript.
if (window.matchMedia('(max-width: 760px)').matches) {
  const filtros = document.querySelector('.vitrine__lateral details:not([data-filtros-ativos])');
  if (filtros) filtros.open = false;
}
