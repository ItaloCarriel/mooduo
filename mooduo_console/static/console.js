/* Console Mooduo: gaveta (celular), troca de Visão sem recarregar e "Tentar de novo". Sem dependências. */
(function () {
  var b = document.body, bt = document.querySelector('.cd-menu-bt'), veu = document.querySelector('.cd-veu'), lat = document.getElementById('cd-lateral');
  function foco() { return lat ? [].slice.call(lat.querySelectorAll('a[href],button')) : []; }
  function abrir(sim) {
    b.classList.toggle('gaveta-aberta', sim);
    if (bt) bt.setAttribute('aria-expanded', sim ? 'true' : 'false');
    if (sim) { var f = foco(); if (f.length) f[0].focus(); } else if (bt) bt.focus();
  }
  if (bt) bt.addEventListener('click', function () { abrir(!b.classList.contains('gaveta-aberta')); });
  if (veu) veu.addEventListener('click', function () { abrir(false); });
  document.addEventListener('keydown', function (e) {
    if (!b.classList.contains('gaveta-aberta')) return;
    if (e.key === 'Escape') { abrir(false); return; }
    if (e.key === 'Tab') {
      var f = foco(); if (!f.length) return;
      var a = f[0], z = f[f.length - 1];
      if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); }
      else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
    }
  });
  function buscar(url, ok) {
    fetch(url, { credentials: 'same-origin' }).then(function (r) { if (!r.ok) throw 0; return r.text(); }).then(ok).catch(function () { location.href = url.replace(/[?&]parcial=1/, ''); });
  }
  document.addEventListener('click', function (e) {
    var t = e.target.closest && e.target.closest('[data-tentar]');
    if (t) {
      e.preventDefault();
      var sec = t.closest('section'), q = location.search || '?';
      buscar('/parte/' + t.getAttribute('data-tentar') + q, function (h) { var d = document.createElement('div'); d.innerHTML = h; sec.replaceWith(d.firstElementChild); });
      return;
    }
    var s = e.target.closest && e.target.closest('.cd-seg a');
    if (s && s.getAttribute('href') && s.getAttribute('href')[0] === '?') {
      e.preventDefault();
      var url = '/' + s.getAttribute('href');
      buscar(url + '&parcial=1', function (h) {
        var d = document.createElement('div'); d.innerHTML = h;
        document.getElementById('cd-conteudo').replaceWith(d.firstElementChild);
        history.pushState(null, '', url);
      });
    }
  });
  window.addEventListener('popstate', function () { location.reload(); });
})();
