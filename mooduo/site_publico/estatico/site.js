(function () {
  document.documentElement.classList.add("mo-js");
  var topo = document.querySelector(".mo-topo");
  if (topo) {
    var rolou = function () { topo.classList.toggle("mo-topo-rolou", window.scrollY > 8); };
    rolou();
    window.addEventListener("scroll", rolou, { passive: true });
  }
  var alvos = document.querySelectorAll(".mo-revelar");
  alvos.forEach(function (el) {
    if (el.getBoundingClientRect().top < window.innerHeight) el.classList.add("mo-visto");
  });
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) {
    alvos.forEach(function (el) { el.classList.add("mo-visto"); });
    return;
  }
  var obs = new IntersectionObserver(function (lista) {
    lista.forEach(function (item) {
      if (item.isIntersecting) {
        item.target.classList.add("mo-visto");
        obs.unobserve(item.target);
      }
    });
  }, { threshold: 0.12 });
  alvos.forEach(function (el) { if (!el.classList.contains("mo-visto")) obs.observe(el); });
})();
